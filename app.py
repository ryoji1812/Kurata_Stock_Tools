"""
app.py — Max Sharpe Portfolio Analyzer
Run:  streamlit run app.py
"""
from __future__ import annotations
import gc
import json
import re
import threading
import uuid
from datetime import date, datetime
from functools import partial
from pathlib import Path
import pandas as pd
import streamlit as st


from lang import get_text, _L
from symbol_input_component import render_symbol_table, handle_fund, take_rows
from analysis import JST, run_analysis, NoPriceDataError, PricesRefusedError
import charts_altair as ca
import charts_mpl    as cm
from downloads import (
    build_analysis_xlsx, build_extra_xlsx,
    build_output_json, build_zip, frontier_png_names,
)
from cloud_backup import upload_to_drive_async
from charts_altair import DEFAULT_COLORS as _ALT_DEFAULTS, DEFAULT_STYLES as _ALT_STYLE_DEFAULTS
from charts_altair import _FUND_COLORS
from analysis import _load_benchmarks
from edinet_codelist import jp_name_for

st.set_page_config(
    page_title="Kurata Stock Tools",
    page_icon="📈",
    layout="wide",
)

st.markdown("""<style>
/* Tab panel: no border, but the same inner space as when it had one,
   so the content reads as belonging to the tab */
[role="tabpanel"] {
    padding: 1rem !important;
}
.st-key-period_body {
    padding: 0 1rem;
}
/* Phones: the width matters more than the inner space */
@media (max-width: 640px) {
    [role="tabpanel"] { padding: 1rem 0 !important; }
    .st-key-period_body { padding: 0; }
}
/* While the new files are being made (the ZIP button is grey), parts of the previous results can
   still be on the page, but not their download buttons: they would give the old files */
body:has(.st-key-dl_zip_wait[data-stale="false"]) [data-stale="true"] [data-testid="stDownloadButton"] {
    display: none;
}
</style>""", unsafe_allow_html=True)

BENCHMARKS_PATH = "benchmarks.json5"
COUNTRY_OPTIONS = ["JP","US","GB","DE","FR","CN","HK","IN"]

_EXTRA = {
    "JP": {
        "hint_dblclick":          "クリックで編集",
        "hint_cancel_edit":       "編集をキャンセル",
        "hint_click_to_edit":     "クリックで再編集",
        "status_confirmed_short": "確定",
        "status_searching":       "検索中…",
        "status_duplicate":       "重複",
        "msg_duplicate":          "重複のため除外されました",
        "status_pick":            "候補から選んでください",
    },
    "EN": {
        "hint_dblclick":          "Click to edit",
        "hint_cancel_edit":       "Cancel edit",
        "hint_click_to_edit":     "Click to re-edit",
        "status_confirmed_short": "OK",
        "status_searching":       "Searching…",
        "status_duplicate":       "Duplicate",
        "msg_duplicate":          "Duplicate — skipped",
        "status_pick":            "Pick from the suggestions",
    },
}

def _T(k): return get_text(k, st.session_state.get("lang","JP"))
def _labels(lang): return {**_L.get(lang,_L["JP"]), **_EXTRA.get(lang,_EXTRA["JP"])}


def _clean_name(name: str) -> str:
    """A fund or company name without invisible control characters (Excel refuses them)."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\ufffe\uffff]", " ", name).strip()


# ── Fund helpers ──────────────────────────────────────────────────────────────

def _new_fund(idx: int = 1) -> dict:
    """Create a blank fund dict."""
    return {
        # Widget keys are built from this id (not the tab index), so deleting a
        # fund can't shift another fund's widgets. (id(object()) repeats values.)
        "id": uuid.uuid4().hex,
        "name": f"{_T('fund_default_name')} {idx}",
        "color": _FUND_COLORS[(idx - 1) % len(_FUND_COLORS)],   # by number, not tab position
        "ticker_rows": [],
        "_sym_last_seq": -9999,
        "_sym_search_results": None,
        "_dup_notice": [],
    }


def _next_fund_no(funds: list[dict]) -> int:
    """Number for a new fund's default name, skipping names already in use."""
    used = {st.session_state.get(f"fund_name_{f['id']}", f["name"]).strip() for f in funds}
    n = len(funds) + 1
    while f"{_T('fund_default_name')} {n}" in used:
        n += 1
    return n


def _fund_widget_keys(fid: str) -> list[str]:
    """Session-state keys of the widgets that belong to one fund."""
    return [f"fund_name_{fid}", f"_cp_fund_{fid}", f"_sel_fund_style_{fid}", f"sym_fund_{fid}",
            f"weight_fixed_{fid}"]


def _parse_weight(v) -> float | None:
    """'' → None (not entered); unparsable / negative → nan."""
    import unicodedata
    s = unicodedata.normalize("NFKC", str(v or "")).replace("%", "").strip()
    if not s:
        return None
    try:
        w = float(s)
    except ValueError:
        return float("nan")
    return w if w >= 0 else float("nan")


def _weight_issue(fund: dict) -> str | None:
    """Why a 'fixed weights' fund cannot be analysed yet (None if it can)."""
    conf = [r for r in fund.get("ticker_rows", []) if r.get("confirmed")]
    if not conf:
        return None   # already reported as "no confirmed symbols"
    ws = [_parse_weight(r.get("weight")) for r in conf]
    name = fund["name"] or _T("fund_default_name")
    if any(w is None for w in ws):
        return _T("warn_weight_blank").format(name=name)
    if any(w != w for w in ws):   # nan
        return _T("warn_weight_invalid").format(name=name)
    total = sum(ws)
    if abs(total - 100) > 0.01:
        return _T("warn_weight_sum").format(name=name, sum=f"{round(total, 2):g}")
    return None


def _name_issues(funds: list[dict]) -> list[str]:
    """Fund names the results could not tell apart (same name, or an index's name)."""
    names = [(f["name"] or f"Fund {i+1}").strip() for i, f in enumerate(funds)]
    bench = set(_bench_names())
    out = []
    for name in dict.fromkeys(names):
        if names.count(name) > 1:
            out.append(_T("warn_name_duplicate").format(name=name))
        if name in bench:
            out.append(_T("warn_name_benchmark").format(name=name))
    return out


def _ensure_fund_ids(funds: list[dict]) -> None:
    """Give every fund a unique id (sessions created before ids were unique)."""
    seen: set = set()
    for f in funds:
        if not isinstance(f.get("id"), str) or f["id"] in seen:
            f["id"] = uuid.uuid4().hex
        seen.add(f["id"])


def _init():
    today = datetime.now(JST).date()
    # exactly 5 years with both days counted, e.g. 2021/12/23 - 2026/12/22
    _sd_default = (pd.Timestamp(today) - pd.DateOffset(years=5) + pd.Timedelta(days=1)).date()
    for k, v in dict(
        lang="JP", portfolio_name="MyPortfolio",
        start_date=_sd_default, end_date=today,
        risk_free_rate=0.0, min_weight=0.0,
        user_country="JP", mdd_threshold=-50, min_req_months=36,
        analysis_result=None, chart_bytes={},
        # Multi-fund state
        funds=None,
        # Chart color state
        color_portfolio=_ALT_DEFAULTS["portfolio"],
        color_bench=list(_ALT_DEFAULTS["benchmarks"]),
        style_portfolio=_ALT_STYLE_DEFAULTS["portfolio"],
        style_bench=list(_ALT_STYLE_DEFAULTS["benchmarks"]),
    ).items():
        if k not in st.session_state:
            st.session_state[k] = v

    # Initialize funds list with one default fund
    if st.session_state.funds is None:
        st.session_state.funds = [_new_fund(1)]
    _ensure_fund_ids(st.session_state.funds)

    # 旧セッションで start_date が None のまま残っている場合の救済
    if st.session_state.start_date is None:
        st.session_state.start_date = _sd_default
    if st.session_state.end_date is None or st.session_state.end_date > today:
        st.session_state.end_date = today


_DATE_JS = """
<script>
(function () {
  var parentDoc = window.parent.document;

  // ── 既存値の右シフトを防ぐための DOM クリア用 setter ──────────────────
  var nativeSetter = Object.getOwnPropertyDescriptor(
    window.parent.HTMLInputElement.prototype, 'value'
  ).set;

  // ── 個別入力欄へのパッチ ──────────────────────────────────────────────
  function patch(input) {
    if (input._datePatchDone) return;
    input._datePatchDone = true;
    input._clearPending  = false;

    // 数値キーボード要求
    input.setAttribute("inputmode",      "numeric");

    // iOS 自動変換・補正を全面無効化
    input.setAttribute("autocomplete",   "off");
    input.setAttribute("autocorrect",    "off");
    input.setAttribute("autocapitalize", "none");
    input.setAttribute("spellcheck",     "false");

    // 日本語キーボードの IME 変換イベントを React に届かせない
    ["compositionstart", "compositionend", "compositionupdate"].forEach(function(ev) {
      input.addEventListener(ev, function(e) { e.stopPropagation(); }, true);
    });

    // フォーカス時に「最初の1打でクリア」フラグを立てる
    input.addEventListener("focus", function () {
      input._clearPending = true;
    }, false);
    input.addEventListener("blur", function () {
      input._clearPending = false;
    }, false);
  }

  // ── 親ページへの keydown capture リスナー（React より先に動く） ────────
  // 重複登録防止
  if (!parentDoc._dateKeydownPatched) {
    parentDoc._dateKeydownPatched = true;

    parentDoc.addEventListener("keydown", function (e) {
      var input = e.target;
      if (!input || !input._datePatchDone) return;
      if (!input._clearPending)            return;
      if (!/^[0-9]$/.test(e.key))          return;

      // 最初の数字キーが React に届く前に DOM 値だけ空にする。
      // React はこのキーを「空フィールドへの入力」として処理するため
      // 既存の年桁との右シフト混入（例: 2022→2202）が起きなくなる。
      input._clearPending = false;
      nativeSetter.call(input, "");
      // ※ input/change イベントは発火しない → Streamlit state は変わらず
      //    React が後続の keydown を処理して年セクションを "2___" から開始する
    }, true); // capture = React のデリゲートより前
  }

  // ── MutationObserver で動的に追加された入力欄もパッチ ─────────────────
  function findAndPatch() {
    parentDoc.querySelectorAll('[data-testid="stDateInputField"] input').forEach(patch);
  }

  findAndPatch();
  new MutationObserver(findAndPatch).observe(
    parentDoc.body,
    { subtree: true, childList: true }
  );
})();
</script>
"""


def _run_js(html: str) -> None:
    """Run a script in an invisible 1px frame (st.iframe allows no 0 height); no margin
    or scrollbar, so nothing shows."""
    st.iframe("<style>html, body { margin: 0; overflow: hidden; }</style>" + html, height=1)


def _inject_date_js():
    _run_js(_DATE_JS)


# ── Fund tab "×" buttons ──────────────────────────────────────────────────────
# st.tabs() has no close button, so a "×" is inserted into each fund tab of the
# parent page. Clicking it clicks that fund's hidden st.button
# (key fund_close_<id>), which opens the confirm dialog on the Python side.
# The installer runs in the parent page's realm (window.parent.Function) and a
# MutationObserver re-inserts the "×" whenever Streamlit re-renders the tabs;
# each rerun only refreshes the fund-id list (window.__kstTabClose.fids).
_TAB_CLOSE_INSTALL = r"""
(function () {
  // A page opened before this version may still run the old installer: silence it
  const OLD = window.__kstTabClose;
  if (OLD && OLD.v !== 2) { OLD.apply = () => {}; OLD.fids = []; }
  if (window.__kstTabClose && window.__kstTabClose.v === 2) return;
  const S = window.__kstTabClose = { v: 2, fids: [], names: [], closable: false, hint: '' };
  // Streamlit's own label of a tab (kept as is: changing it would reset the selected tab)
  const label = t => t.querySelector(':scope > [data-testid="stMarkdownContainer"]');
  // role="tablist" is the ARIA role, stable across Streamlit's tab implementations
  const fundList = () => [...document.querySelectorAll('[role="tablist"]')]
    .find(l => { const t = l.querySelector('[role="tab"]'), m = t && label(t);
                 return m && /^(ファンド|Fund) 1$/.test(m.textContent.trim()); });
  S.apply = () => {
    const list = fundList();
    if (!list) return;
    const tabs = [...list.querySelectorAll('[role="tab"]')];
    tabs.forEach((tab, i) => {
      const fid = i < S.fids.length ? S.fids[i] : null;
      // fund name shown instead of the fixed label ("ファンド 1"); blank → fixed label
      const m = label(tab), name = fid ? (S.names[i] || '').trim() : '';
      let n = tab.querySelector(':scope > .kst-name');
      if (name && m && name !== m.textContent.trim()) {
        if (!n) {
          n = document.createElement('span'); n.className = 'kst-name';
          tab.insertBefore(n, m.nextSibling);
        }
        if (n.textContent !== name) n.textContent = name;
        if (n.title !== name) n.title = name;
        if (!tab.classList.contains('kst-named')) tab.classList.add('kst-named');
      } else {
        if (n) n.remove();
        if (tab.classList.contains('kst-named')) tab.classList.remove('kst-named');
      }
      // "×" (no "×" when only one fund is left)
      let x = tab.querySelector(':scope > .kst-x');
      if (!fid || !S.closable) { if (x) x.remove(); return; }
      if (!x) {
        x = document.createElement('span');
        x.className = 'kst-x'; x.textContent = '×'; x.setAttribute('role', 'button');
        const stop = e => { e.preventDefault(); e.stopPropagation(); };
        ['pointerdown', 'mousedown', 'mouseup'].forEach(t => x.addEventListener(t, stop));
        x.addEventListener('click', e => {
          stop(e);
          const b = document.querySelector('.st-key-fund_close_' + x.dataset.fid + ' button');
          if (b) b.click();
        });
        tab.appendChild(x);
      }
      if (x.dataset.fid !== fid) x.dataset.fid = fid;
      if (x.title !== S.hint) x.title = S.hint;
    });
  };
  // only the newest installer acts (an older one left in the page must not fight it)
  new MutationObserver(() => { if (window.__kstTabClose === S) S.apply(); })
    .observe(document.body, { subtree: true, childList: true, characterData: true });
})();
"""


def _inject_tab_close_js(fund_ids: list[str], names: list[str], closable: bool, hint: str) -> None:
    _run_js(f"""<script>
    (function () {{
      const P = window.parent;
      P.Function({json.dumps(_TAB_CLOSE_INSTALL)})();
      const S = P.__kstTabClose;
      S.fids = {json.dumps(fund_ids)};
      S.names = {json.dumps(names, ensure_ascii=False)};
      S.closable = {json.dumps(closable)};
      S.hint = {json.dumps(hint)};
      S.apply();
    }})();
    </script>""")


def _delete_fund(fid: str) -> None:
    funds = st.session_state.funds
    st.session_state.funds = [f for f in funds if f["id"] != fid]
    for k in _fund_widget_keys(fid):
        st.session_state.pop(k, None)


def _open_delete_dialog(fid: str) -> None:
    st.session_state["_del_dialog"] = fid


def _close_delete_dialog() -> None:
    st.session_state.pop("_del_dialog", None)


def _confirm_delete_fund(fid: str) -> None:
    fund = next((f for f in st.session_state.funds if f["id"] == fid), None)
    if fund is None:
        _close_delete_dialog()
        return
    n_confirmed = sum(1 for r in fund.get("ticker_rows", []) if r.get("confirmed"))

    # on_dismiss: a search put on hold by this dialog resumes when it is closed with "×"
    @st.dialog(_T("dlg_del_fund_title"), on_dismiss=_close_delete_dialog)
    def _dialog():
        st.write(_T("msg_del_fund_confirm").format(name=fund["name"], n=n_confirmed))
        c_ok, c_cancel = st.columns(2)
        if c_ok.button(_T("btn_del_fund"), type="primary", key="dlg_del_fund_ok",
                       width="stretch"):
            _close_delete_dialog()
            _delete_fund(fid)
            st.session_state["_hold_search"] = True   # let the tab disappear first
            st.rerun()
        if c_cancel.button(_T("btn_cancel"), key="dlg_del_fund_cancel",
                           width="stretch"):
            _close_delete_dialog()
            st.rerun()

    _dialog()


def _header():
    """Title + language: drawn on every page, above the page tabs."""
    c1, c2 = st.columns([6, 1])
    c1.markdown("## 📈 Kurata Stock Tools")
    with c2:
        _opts   = ["JP", "EN"]
        _labels = {"JP": "日本語", "EN": "English"}
        sel = st.selectbox(
            "言語 / Language",   # hidden below; Streamlit may reject an empty label one day
            options=_opts,
            index=_opts.index(st.session_state.lang),
            format_func=lambda x: _labels[x],
            label_visibility="collapsed",
            key="lang_sel",
        )
        if sel != st.session_state.lang:
            st.session_state.lang = sel
            st.rerun()



# Without min_value the date inputs only accept ±10 years around their first value
_MIN_DATE = date(2000, 1, 1)


def _period():
    st.markdown(
        f"<h3>{_T('section_period_settings')}</h3>",
        unsafe_allow_html=True,
    )
    # same inner space as the fund tabs, so the input fields line up
    with st.container(key="period_body"):
        today = datetime.now(JST).date()
        c1, c2 = st.columns(2)
        with c1:
            sd = st.date_input(
                _T("label_start_date"),
                value=st.session_state.start_date,
                min_value=_MIN_DATE,
                max_value=today,
                key="sd_cal",
            )
            st.session_state.start_date = sd
        with c2:
            ed = st.date_input(
                _T("label_end_date"),
                value=min(st.session_state.end_date, today),
                min_value=_MIN_DATE,
                max_value=today,
                key="ed_cal",
            )
            st.session_state.end_date = ed
        _inject_date_js()
        _advanced()


def _advanced():
    with st.expander(_T("section_advanced"),expanded=False):
        c1,c2,c3=st.columns(3)
        with c1:
            st.session_state.risk_free_rate=st.number_input(
                _T("label_risk_free_rate"),value=float(st.session_state.risk_free_rate),
                min_value=0.0,step=0.1,format="%.2f",key="rfr")
            st.caption(_T("desc_risk_free_rate"))
        with c2:
            _mw=st.number_input(
                _T("label_min_weight"),value=float(st.session_state.min_weight),
                min_value=0.0,max_value=100.0,step=1.0,format="%.1f",key="mw")
            if _mw != st.session_state.min_weight and _mw != 0.0:
                st.toast(_T("warn_min_weight"), icon="⚠️")
            st.session_state.min_weight=_mw
            st.caption(_T("desc_min_weight"))
        with c3:
            idx=COUNTRY_OPTIONS.index(st.session_state.user_country) \
                if st.session_state.user_country in COUNTRY_OPTIONS else 0
            nc=st.selectbox(_T("label_user_country"),COUNTRY_OPTIONS,index=idx,key="ctry")
            if nc!=st.session_state.user_country:
                st.session_state.user_country=nc
            st.caption(_T("desc_user_country"))
        c4,c5=st.columns(2)
        with c4:
            st.session_state.mdd_threshold=st.slider(
                _T("label_mdd_threshold"),-100,0,step=5,
                value=int(st.session_state.mdd_threshold),format="%d%%",key="mdd")
            st.caption(_T("desc_mdd_threshold"))
        with c5:
            st.session_state.min_req_months=st.number_input(
                _T("label_min_months"),value=int(st.session_state.min_req_months),
                min_value=1,max_value=120,step=1,key="mon")
            st.caption(_T("desc_min_months"))


# ── Multi-fund vertical tabs ────────────────────────────────────────────────


def _fund_tabs():
    """Render the multi-fund tab interface using st.tabs().

    Returns the symbol searches still to run: [(component value, fund)]."""
    funds = st.session_state.funds

    st.subheader(_T("section_funds"))

    if not funds:
        # No tabs yet — show the add button on its own (right-aligned).
        _, col_add_empty = st.columns([10, 1])
        with col_add_empty:
            if st.button(
                "＋",
                key="add_fund",
                help=_T("btn_add_fund"),
                width="stretch",
            ):
                funds.append(_new_fund(_next_fund_no(funds)))
                st.rerun()
        st.info(_T("fund_tab_empty"))
        return []

    # Tab labels must be 100% STABLE across reruns — st.tabs() resets
    # to the first tab whenever ANY label string changes.
    # Use fixed index-based labels; the fund names are shown in the browser over
    # them (_TAB_CLOSE_INSTALL), which leaves the labels and the selected tab alone.
    tab_labels = [f"{_T('fund_default_name')} {i+1}" for i in range(len(funds))]

    # Append fixed benchmark tabs
    bench_names = _bench_names()
    bench_colors = st.session_state.color_bench
    bench_styles = st.session_state.style_bench
    n_funds = len(funds)
    for bn in bench_names:
        tab_labels.append(f"📊 {bn}")

    # CSS overlay: right-align the "+" button on the tab bar.
    # Approach:
    #   1. Hide style-only stMarkdown containers — they would otherwise add a
    #      phantom 1rem flex gap between h3 and the button.
    #   2. Use align-self/margin-left auto to right-align the button container
    #      within the flex column (`float` doesn't work on flex items).
    #   3. Negative margin-bottom pulls the tab bar up to overlay the button.
    st.markdown(
        """
        <style>
        /* Hidden per-fund delete buttons — clicked by the tab "×" (see
           _TAB_CLOSE_INSTALL); kept in the DOM but never shown. */
        [class*="st-key-fund_close_"] { display: none !important; }
        [data-testid="stLayoutWrapper"]:has(> .st-key-fund_close_btns) { display: none !important; }

        /* "×" inside each fund tab */
        .kst-x {
            margin-left: 0.45rem;
            padding: 0 0.3rem;
            border-radius: 4px;
            font-size: 0.95em;
            line-height: 1.2;
            opacity: 0.5;
            cursor: pointer;
        }
        .kst-x:hover { opacity: 1; background: rgba(128, 128, 128, 0.22); }

        /* Fund name shown on the tab instead of "ファンド 1" (long names end in "…") */
        .kst-named > [data-testid="stMarkdownContainer"] { display: none; }
        .kst-name {
            display: inline-block;
            min-width: 2em;   /* a 1-letter name: keep the tab wide enough to click beside the "×" */
            text-align: center;
            max-width: min(12em, 40vw);
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            vertical-align: bottom;
        }

        /* "比率を指定" checkbox: centered in its column next to the fund name */
        [data-testid="stColumn"]:has([class*="st-key-weight_fixed_"]) [data-testid="stVerticalBlock"] {
            align-items: center;
        }
        /* wide enough for its whole label, also in a narrow window: the name field gives way */
        @media (min-width: 641px) {
            [data-testid="stColumn"]:has([class*="st-key-weight_fixed_"]) { min-width: max-content; }
            [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-weight_fixed_"]) {
                flex-wrap: nowrap;
            }
        }
        /* phones: columns stack, so keep it left-aligned like everything else */
        @media (max-width: 640px) {
            [data-testid="stColumn"]:has([class*="st-key-weight_fixed_"]) [data-testid="stVerticalBlock"] {
                align-items: flex-start;
            }
        }

        /* Eliminate the flex gap contribution of style-only markdown blocks.
           Note: ":only-child" can't be used because indentation whitespace in
           the Python string creates text nodes around the <style> tag — the
           style is not the sole child. Use descendant selector instead. */
        [data-testid="stElementContainer"]:has([data-testid="stMarkdown"] style) {
            display: none !important;
        }

        /* Right-align "+" button overlaid on tab bar */
        .st-key-add_fund {
            align-self: flex-end !important;
            margin-left: auto !important;
            margin-right: 0.5rem !important;
            margin-top: 0 !important;
            margin-bottom: -3rem !important;
            width: fit-content !important;
            max-width: fit-content !important;
            padding: 0 !important;
            position: relative;
            z-index: 10;
        }
        .st-key-add_fund button {
            min-height: 38px;
            padding: 0 0.75rem;
            font-weight: 600;
            white-space: nowrap;
        }

        /* Reserve right space so tabs don't slip under "+"
           (newer Streamlit versions have role="tablist" instead of data-baseweb) */
        [data-baseweb="tab-list"], [role="tablist"] {
            padding-right: 4rem;
        }
        /* Streamlit's line under the tabs scrolls away with them: draw it on the tab bar instead
           (same height and colours as Streamlit 1.68.0's own tablist::after rule;
           update them if a later Streamlit changes its colours) */
        [role="tablist"]::after { display: none !important; }
        [role="tablist"] { box-shadow: inset 0 -0.125rem 0 light-dark(rgba(220, 216, 212, 0.45), rgba(74, 71, 66, 0.45)); }
        </style>
        """,
        unsafe_allow_html=True,
    )
    if st.button("＋", key="add_fund", help=_T("btn_add_fund")):
        funds.append(_new_fund(_next_fund_no(funds)))
        st.rerun()

    # Hidden delete triggers for the tab "×" (no "×" when only one fund)
    # (always in one container: otherwise adding a fund shifts the tabs below,
    # which rebuilds the symbol tables and drops rows still being searched)
    dialog_open = False
    with st.container(key="fund_close_btns"):
        if n_funds > 1:
            for f in funds:
                st.button("×", key=f"fund_close_{f['id']}",
                          on_click=_open_delete_dialog, args=(f["id"],))
    # Kept open until it is answered: a rerun caused by the symbol table would
    # otherwise close it (or swallow the click on its buttons)
    if "_del_dialog" in st.session_state:
        _confirm_delete_fund(st.session_state["_del_dialog"])
        dialog_open = "_del_dialog" in st.session_state

    tabs = st.tabs(tab_labels)
    pending = []

    # ── Fund tabs ─────────────────────────────────────────────────────────
    for i in range(n_funds):
        with tabs[i]:
            fund = funds[i]
            fid  = fund["id"]  # widget keys follow the fund, not the tab position

            # Fund name — widget key is the source of truth.
            # Sync to fund dict only via the key read, never triggering a
            # label-changing rerun.
            _fname_key = f"fund_name_{fid}"
            nc1, nc2 = st.columns([85, 15], vertical_alignment="bottom")
            with nc1:
                st.text_input(
                    _T("fund_name_label"),
                    value=fund["name"],
                    placeholder=_T("fund_name_placeholder"),
                    key=_fname_key,
                )
            # Always keep fund dict in sync (labels don't use this value)
            fund["name"] = _clean_name(st.session_state.get(_fname_key, fund["name"]))

            # How the weights are decided (per fund): checked = specified, else optimized
            w_key = f"weight_fixed_{fid}"
            if w_key not in st.session_state:
                st.session_state[w_key] = fund.get("weight_mode") == "fixed"
            with nc2:
                st.checkbox(_T("weight_mode_fixed"), key=w_key, help=_T("help_weight_fixed"))
            fund["weight_mode"] = "fixed" if st.session_state[w_key] else "optimize"

            # Chart style (color + line style) in expander
            c_key = f"_cp_fund_{fid}"
            s_key = f"_sel_fund_style_{fid}"
            c_default = fund.get("color", _FUND_COLORS[i % len(_FUND_COLORS)])
            c_val = st.session_state.get(c_key, c_default)
            s_val = st.session_state.get(s_key, "solid")

            with st.expander(_T("section_chart_colors"), expanded=False):
                sc1, sc2 = st.columns(2)
                with sc1:
                    st.color_picker(_T("fund_chart_style_label"),
                                    value=c_val, key=c_key)
                with sc2:
                    st.selectbox(_T("fund_line_style_label"), _STYLE_KEYS,
                                 key=s_key,
                                 index=_STYLE_KEYS.index(s_val) if s_val in _STYLE_KEYS else 0,
                                 format_func=lambda k: _T(f"style_{k}"))

            # Symbol table
            st.caption(_T("sym_table_hint"))
            lang    = st.session_state.lang
            country = st.session_state.user_country

            cv = render_symbol_table(
                rows           = fund.get("ticker_rows", []),
                lang           = lang,
                country        = country,
                labels         = _labels(lang),
                search_results = fund.get("_sym_search_results"),
                key            = f"sym_fund_{fid}",
                weight_mode    = fund["weight_mode"] == "fixed",
            )

            # searches are slow: run them after the whole page is drawn (see main)
            if (cv or {}).get("action") in ("search", "search_now", "bulk_paste"):
                take_rows(cv, fund)   # typed rows block the run button during the search
                pending.append((cv, fund))
                action = "none"
            else:
                action = handle_fund(cv, fund)
            if action == "rows_update":
                fund["_sym_search_results"] = None

            dupes = fund.pop("_dup_notice", []) if isinstance(fund.get("_dup_notice"), list) else []
            if dupes:
                st.toast(f"⚠️ {', '.join(dupes)} — {_T('msg_duplicate')}", icon="⚠️")

    # ── Benchmark tabs (fixed, style-only) ────────────────────────────────
    _BENCH_STYLE_DEFAULTS = ["dashed", "dotted", "dashdot", "solid", "dashed"]
    for bi, bn in enumerate(bench_names):
        with tabs[n_funds + bi]:
            c_key = f"_cp_bench_{bi}"
            s_key = f"_sel_bench_style_{bi}"
            c_val = bench_colors[bi] if bi < len(bench_colors) else "#9CA3AF"
            s_val = bench_styles[bi] if bi < len(bench_styles) else _BENCH_STYLE_DEFAULTS[bi % len(_BENCH_STYLE_DEFAULTS)]

            with st.expander(_T("section_chart_colors"), expanded=True):
                sc1, sc2 = st.columns(2)
                with sc1:
                    new_c = st.color_picker(_T("fund_chart_style_label"),
                                            value=c_val, key=c_key)
                with sc2:
                    new_s = st.selectbox(_T("fund_line_style_label"), _STYLE_KEYS,
                                         key=s_key,
                                         index=_STYLE_KEYS.index(s_val) if s_val in _STYLE_KEYS else 0,
                                         format_func=lambda k: _T(f"style_{k}"))

            # Sync back to session state lists
            if bi < len(bench_colors):
                bench_colors[bi] = new_c
            if bi < len(bench_styles):
                bench_styles[bi] = new_s
            else:
                bench_styles.append(new_s)

    st.session_state.color_bench = bench_colors
    st.session_state.style_bench = bench_styles

    # Fund names and "×" on the fund tabs (after the tabs so the 0-height iframe
    # can't shift the "+" overlay); no "×" when only one fund is left
    _inject_tab_close_js([f["id"] for f in funds],
                         [st.session_state.get(f"fund_name_{f['id']}", f["name"]) for f in funds],
                         n_funds > 1, _T("hint_close_fund"))
    # While the delete dialog is open no search runs (its buttons would be ignored)
    return [] if dialog_open else pending


def _bench_names() -> list[str]:
    """Return display names for index benchmarks."""
    try:
        _, defs, _ = _load_benchmarks(BENCHMARKS_PATH, st.session_state.user_country)
        names = [b["name"] for b in defs]
    except Exception:
        names = []
    return names


_STYLE_KEYS = ["solid", "dashed", "dotted", "dashdot"]




def _get_custom_colors(res) -> dict:
    """Colors and line styles for the charts, in the order of the result's funds (not of the fund
    tabs: a fund may have been deleted or added since). A deleted fund keeps its last ones."""
    for i, fund in enumerate(st.session_state.funds):
        fid = fund["id"]
        res._fund_looks[fid] = (
            st.session_state.get(f"_cp_fund_{fid}", fund.get("color", _FUND_COLORS[i % len(_FUND_COLORS)])),
            st.session_state.get(f"_sel_fund_style_{fid}", "solid"))
    fund_colors, fund_styles = map(list, zip(*(res._fund_looks[fid] for fid in res._fund_ids)))
    return {
        "fund_colors": fund_colors,
        "fund_styles": fund_styles,
        "benchmarks": list(st.session_state.color_bench),
        "bench_styles": list(st.session_state.style_bench),
        # Legacy single-fund compat
        "portfolio": fund_colors[0] if fund_colors else "#2563EB",
        "portfolio_style": fund_styles[0] if fund_styles else "solid",
    }


def _run_button():
    funds = st.session_state.funds
    all_ok = []
    bad_funds = []
    has_bad_rows = False

    for i, fund in enumerate(funds):
        rows = fund.get("ticker_rows", [])
        ok   = [r for r in rows if r.get("confirmed")]
        bad  = [r for r in rows if not r.get("confirmed")
                and not r.get("duplicate") and r.get("symbol", "").strip()]
        if ok:
            all_ok.extend(ok)
        else:
            bad_funds.append(fund["name"] or f"{_T('fund_default_name')} {i+1}")
        if bad:
            has_bad_rows = True

    bad_order = (
        st.session_state.start_date is not None
        and st.session_state.start_date >= st.session_state.end_date
    )
    st.write("")
    if not funds:
        st.info(_T("warn_no_funds"))
    elif not all_ok:
        st.info(_T("warn_no_confirmed"))
    elif bad_funds:
        st.warning(_T("warn_fund_no_confirmed").format(names=", ".join(bad_funds)))
    if has_bad_rows:
        st.warning(_T("warn_has_unconfirmed"))
    if bad_order:
        st.warning(_T("warn_date_order"))
    weight_issues = [m for f in funds if f.get("weight_mode") == "fixed"
                     for m in [_weight_issue(f)] if m]
    for m in weight_issues:
        st.warning(m)
    name_issues = _name_issues(funds)
    for m in name_issues:
        st.warning(m)

    blocked = (not all_ok or has_bad_rows or bad_order or bool(bad_funds)
               or bool(weight_issues) or bool(name_issues))
    return st.button(_T("btn_run"), type="primary", disabled=blocked, key="run")


def _result_name(res) -> str:
    """<name>_<timestamp>: the folder and the ZIP file of a result."""
    ts = res.timestamp.replace("-", ".").replace(" ", "_").replace(":", ".")
    return f"{res.portfolio_name}_{ts}"


def _autosave(res, files: dict) -> Path:
    """分析結果のファイルを ./portfolios/<name>_<timestamp>/ に自動保存する（zip 以外）。"""
    out_dir = Path("portfolios") / _result_name(res)
    out_dir.mkdir(parents=True, exist_ok=True)
    for fname, data in files.items():
        (out_dir / fname).write_bytes(data)
    return out_dir


# ── PNG files, supplementary data and ZIP ─────────────────────────────────────
# Nobody waits for them to see the results: they are made after the results are on the page, at
# the end of the same page run (_finish_files). Until then their download buttons are grey.
# They are in st.session_state.chart_bytes; the options the PNG files are drawn with are in "_png_opts".

_CUM_PNGS = ("cumulative_return_summary.png", "cumulative_return_timeseries.png")
_SUP_XLSX = "supplementary_data.xlsx"
_ZIP      = "zip"
_XLSX     = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_waiting  = {}   # file still to be made → place of its button (this page run only)


def _png_jobs(res) -> dict:
    """The PNG files of a result in the order of the ZIP, each with the function that makes it."""
    L, opts   = _L[st.session_state["_chart_lang"]], st.session_state["_png_opts"]
    cum       = dict(custom=opts["custom"], show_bench=opts["show_bench"])
    bar, line = _CUM_PNGS
    jobs = {bar:  partial(cm.mpl_cum_bar,  res, L, **cum),
            line: partial(cm.mpl_cum_line, res, L, **cum)}
    for fi, (fr, png) in enumerate(zip(res.funds, frontier_png_names(res))):
        # not for optimized funds under a min-weight constraint: the curve is unconstrained, so it
        # would not match the ★
        if _frontier_shown(res, fr):
            jobs[png] = partial(cm.mpl_efficient_frontier, res, L, fund_idx=fi,
                                show_assets=opts["show_assets"])
    return jobs


def _redo_pngs(names, **opts) -> None:
    """Have these PNG files (and the ZIP) made again with other options. New dicts instead of
    changes in the old ones: a run that was cut off may still be drawing, and what it writes
    into the old dict is not used any more."""
    st.session_state["_png_opts"] = {**st.session_state["_png_opts"], **opts}
    st.session_state.chart_bytes  = {f: d for f, d in st.session_state.chart_bytes.items()
                                     if f not in names and f != _ZIP}


def _dl(f, place=st):
    """Download button of a file that is made after the results, grey while it is still to be made."""
    label = _T({_ZIP: "btn_download_all", _SUP_XLSX: "download_extra"}.get(f, "btn_download_png"))
    data  = st.session_state.chart_bytes.get(f)
    if data is None:
        _waiting[f] = st.empty()
        _waiting[f].button(label, key=f"dl_{f}_wait", disabled=True)
    elif f == _ZIP:
        place.download_button(label, data, f"{_result_name(st.session_state.analysis_result)}.zip",
                              "application/zip", key="zip", on_click="ignore")
    else:
        place.download_button(label, data, f, _XLSX if f == _SUP_XLSX else "image/png",
                              key=f"dl_{f}", on_click="ignore")


def _finish_files() -> None:
    """At the end of the page: make the files whose buttons are still grey, in the order of the
    buttons (the ZIP last), and switch them on. If this run is cut off (another click), the next
    one goes on."""
    if not _waiting:
        return
    res, files = st.session_state.analysis_result, st.session_state.chart_bytes
    pngs = _png_jobs(res)
    jobs = {**pngs, _SUP_XLSX: partial(build_extra_xlsx, res, _L[st.session_state["_chart_lang"]])}
    for f, place in _waiting.items():
        if f != _ZIP:
            files[f] = jobs[f]()
        else:   # all the other files are there
            files[f] = build_zip(xlsx_bytes=res._files["analysis_results.xlsx"],
                                 extra_bytes=files[_SUP_XLSX], json_bytes=res._files["output.json"],
                                 chart_bytes={png: files[png] for png in pngs})
            if not res._all_saved.is_set():
                _autosave(res, {name: files[name] for name in jobs})
                res._all_saved.set()
        _dl(f, place)


def _analyse():
    L     = _L[st.session_state.lang]
    funds = st.session_state.funds

    # Build multi_funds input for analysis
    multi_funds = []
    for fund in funds:
        confirmed = [r for r in fund.get("ticker_rows", []) if r.get("confirmed")]
        if not confirmed:
            continue
        cdf = pd.DataFrame([
            # same name as the fund table shows: the Japanese name when there is one
            dict(input=r["symbol"], symbol=r["symbol"], name=_clean_name(r.get("name_ja") or r.get("name") or ""),
                 exchange=r.get("exchange", ""), country=r.get("country", ""))
            for r in confirmed
        ])
        multi_funds.append({
            "id": fund["id"],
            "name": fund["name"] or f"Fund {len(multi_funds)+1}",
            "confirmed_df": cdf,
            # user-specified weights (fractions); None = optimize
            "weights": ({r["symbol"]: _parse_weight(r.get("weight")) / 100 for r in confirmed}
                        if fund.get("weight_mode") == "fixed" else None),
        })

    st.session_state.pop("_run_error", None)
    msgs = []; ph = st.empty()
    def _p(m): msgs.append(m); ph.info("  \n".join(msgs))
    try:
        res = run_analysis(
            confirmed_df    = multi_funds[0]["confirmed_df"],  # legacy param
            portfolio_name  = st.session_state.portfolio_name,
            start_date      = str(st.session_state.start_date),
            end_date        = str(st.session_state.end_date),
            risk_free_rate  = float(st.session_state.risk_free_rate) / 100,
            min_weight      = float(st.session_state.min_weight) / 100,
            user_country    = st.session_state.user_country,
            mdd_threshold   = float(st.session_state.mdd_threshold) / 100,
            min_req_months  = int(st.session_state.min_req_months),
            benchmarks_path = BENCHMARKS_PATH,
            lang_dict       = L,
            progress_cb     = _p,
            multi_funds     = multi_funds,
        )
        _p(_T("step_done"))
        # Files made once here, not on every page run. They belong to the result, and the result
        # is stored only when all are ready: a run that is cut off cannot mix old and new.
        # The other files follow when the results are on the page (_finish_files).
        res._files = {"analysis_results.xlsx": build_analysis_xlsx(res, L),
                      "output.json": build_output_json(res, L)}
        res._uid       = uuid.uuid4().hex    # tells its kept charts from those of other results
        res._all_saved = threading.Event()   # set when all its files are in ./portfolios
        ids = {f["name"]: f["id"] for f in multi_funds}
        res._fund_ids   = [ids[fr.fund_name] for fr in res.funds]   # without the funds left out
        res._fund_looks = {}                 # fund id → (color, line style), see _get_custom_colors
        st.session_state.chart_bytes = {}
        st.session_state["_png_opts"] = dict(
            custom=_get_custom_colors(res),
            show_bench=st.session_state.get("show_bench", True),
            show_assets=st.session_state.get("ef_show_assets", True))
        st.session_state.analysis_result = res
        st.session_state["_chart_lang"] = st.session_state.lang
        upload_to_drive_async(_autosave(res, res._files), res._all_saved)
    except NoPriceDataError:
        st.session_state["_run_error"] = _T("err_no_price_data")
    except PricesRefusedError:
        st.session_state["_run_error"] = _T("err_prices_refused")
    except Exception as e:
        ph.error(f"{_T('analysis_error')}: {e}"); raise
    finally:
        ph.empty()


def _sec(t, d): st.subheader(_T(t)); st.markdown(_T(d))


@st.cache_data(scope="session", max_entries=64, show_spinner=False)
def _keep_chart(name, uid, _res, _lang, **opts) -> None:
    st.altair_chart(getattr(ca, name)(_res, _lang, **opts), width="stretch")


def _chart(name, res, L, **opts) -> None:
    """A chart of the results (charts_altair). Built once for each result and options: when it is
    needed again (another setting was changed, ...), Streamlit sends the kept one."""
    try: _keep_chart(name, res._uid, res, L, **opts)
    except Exception as e: st.warning(str(e))


_NOTE_MIN_GAP = 3   # months: a shorter common window than this is just data noise


def _period_months(res) -> int:
    """Months in the analysis period: 60 for 5 years."""
    first = getattr(res, "first_month", "") or pd.Timestamp(res.start_date).replace(day=1)
    return int((res.prices.index >= pd.Timestamp(first)).sum())


_JA_BENCH = {"Nikkei 225": "日経225"}   # index names as the Japanese notes write them


def _bench_text(res, symbols) -> str:
    """The names of the indices as one text: "日経225・TOPIX"."""
    names = [res.benchmark_labels[s] for s in symbols]
    if st.session_state.lang == "JP":
        names = [_JA_BENCH.get(n, n) for n in names]
    return _T("data_note_sep").join(names)


def _bench_toggle(res) -> bool:
    """One switch for the indices in both cumulative return charts (screen and PNG)."""
    if not res.bench_tickers:
        return True   # no index in the results: nothing to switch
    st.session_state.setdefault("show_bench", True)
    names = _bench_text(res, res.bench_tickers)
    with st.container(horizontal_alignment="right"):
        show = st.toggle(_T("label_show_bench").format(names=names), key="show_bench",
                         help=_T("help_show_bench").format(names=names))
    st.space(12)   # room for the buttons that Streamlit shows over a chart under the mouse
    if st.session_state["_png_opts"]["show_bench"] != show:
        _redo_pngs(_CUM_PNGS, show_bench=show, custom=_get_custom_colors(res))
    return show


def _late_note(res, fr) -> str | None:
    """The note for a fund whose results start later than the indices (its weighted
    stocks were all listed after the start date): what uses which period, grouped
    by period. None when the fund starts with the indices."""
    benches = [(s, res.bench_returns[s].dropna()) for s in res.bench_tickers]
    benches = [(s, b) for s, b in benches if not b.empty]
    pr = fr.portfolio_returns
    if not benches or pr.empty:
        return None
    p0 = min(b.index[0] for _, b in benches).to_period("M")
    f0 = pr.index[0].to_period("M")
    if (f0 - p0).n < _NOTE_MIN_GAP:
        return None
    jp  = st.session_state.lang == "JP"
    day = lambda p: f"{p.year}/{p.month:02d}/01"
    period = _period_months(res)
    months = getattr(fr, "data_months", None) or {}
    shown  = sorted((t for t, n in months.items() if n <= period - _NOTE_MIN_GAP),
                    key=lambda t: months[t])[:5]
    names  = dict(zip(fr.confirmed_df["symbol"], fr.confirmed_df.get("name", fr.confirmed_df["symbol"])))
    bench_names = _bench_text(res, [s for s, _ in benches])
    zero = getattr(fr, "risk_zero_filled", False)
    # the weights' own line only when they were optimized on the months all stocks share
    w_start = getattr(fr, "risk_start", "")
    w_line  = (not getattr(fr, "fixed_weights", False) and not zero and w_start)
    lines = []
    if w_line and pd.Period(w_start, "M") == f0:
        lines.append((f0, len(pr), _T("data_note_late_both")))
    else:
        if w_line:
            lines.append((pd.Period(w_start, "M"), getattr(fr, "risk_months", 0), _T("data_note_late_weights")))
        lines.append((f0, len(pr), _T("data_note_late_results")))
    lines.append((p0, max(len(b) for _, b in benches), bench_names))
    lines.sort(key=lambda x: x[0], reverse=True)   # the shortest period first
    parts = [_T("data_note_late_title").format(fund=fr.fund_name)]
    if shown:
        parts.append(_T("data_note_late_cause").format(period=period, tickers=_T("data_note_sep").join(
            _T("data_note_ticker").format(sym=t, name=(jp and jp_name_for(t)) or names.get(t) or "",
                                          n=months.get(t, 0)) for t in shown)))
    if zero and not getattr(fr, "fixed_weights", False):
        parts.append(_T("data_note_late_zero"))
    parts.append(_T("data_note_late_lead") + "\n\n" + "\n".join(
        _T("data_note_late_item").format(start=day(p), n=n, what=what) for p, n, what in lines))
    parts.append(_T("data_note_late_end").format(benches=bench_names, fund=fr.fund_name, start=day(f0)))
    return "\n\n".join(parts)


def _data_period_notes(res):
    """[(fund_name, "warning"|"error", markdown)] for funds whose risk estimate
    could not use the whole analysis period."""
    jp = st.session_state.lang == "JP"
    notes = []
    for fr in res.funds:
        late = _late_note(res, fr)
        if late:   # the indices use a longer period: one visible note for this fund
            notes.append((fr.fund_name, "late", late))
            continue
        months  = getattr(fr, "data_months", None) or {}
        period  = getattr(fr, "period_months", 0)
        risk    = getattr(fr, "risk_months", 0)
        # the note is about how weights are computed; specified weights are not
        if not months or not period or getattr(fr, "fixed_weights", False):
            continue
        missing = sorted((t for t, n in months.items() if n < period), key=lambda t: months[t])
        if getattr(fr, "risk_zero_filled", False):
            level, key, shown = "error", "data_note_zero", missing
        elif period - risk >= _NOTE_MIN_GAP:
            # the assets that really shorten the common window (shortest first);
            # a month or two less is just where a listing falls in the first month
            shown = [t for t in missing if months[t] <= period - _NOTE_MIN_GAP][:5]
            level, key = "warning", "data_note_short"
        else:
            continue
        if not shown:
            continue
        names = dict(zip(fr.confirmed_df["symbol"], fr.confirmed_df.get("name", fr.confirmed_df["symbol"])))
        tickers = _T("data_note_sep").join(
            _T("data_note_ticker").format(
                sym=t, name=(jp and jp_name_for(t)) or names.get(t) or "", n=months.get(t, 0))
            for t in shown)
        start = getattr(fr, "risk_start", "")
        notes.append((fr.fund_name, level,
                      _T(key).format(fund=fr.fund_name, tickers=tickers, period=period, risk=risk,
                                     start=start.replace("-", "/"))))
    return notes


def _asset_label(res, sym: str) -> str:
    """"7203（トヨタ自動車）": securities code for Japanese stocks, symbol for the others."""
    name, country = "", ""
    for fr in res.funds:
        hit = fr.confirmed_df[fr.confirmed_df["symbol"] == sym]
        if len(hit):
            name, country = hit.iloc[0].get("name", ""), hit.iloc[0].get("country", "")
            break
    if st.session_state.lang == "JP":
        name = jp_name_for(sym) or name
    code = sym.rsplit(".", 1)[0] if country == "JP" else sym
    return _T("asset_label").format(code=code, name=name) if name else code


def _month_label(d) -> str:
    return f"{d.year}年{d.month}月" if st.session_state.lang == "JP" else d.strftime("%b %Y")


_JUMP_UP, _JUMP_DOWN, _JUMP_MAX_SHOWN = 9.0, -0.9, 8   # 10x or -90% within one month


def _price_jumps(res) -> list[str]:
    """"code（name） month" where the price series looks broken (delisted and relisted
    company, reorganization not reflected, ...)."""
    events = []
    for sym in dict.fromkeys(t for fr in res.funds for t in fr.fund_tickers):
        r = res.prices[sym].pct_change(fill_method=None)
        events += [(sym, d) for d in r.index[(r > _JUMP_UP) | (r < _JUMP_DOWN)]]
    shown = [f"{_asset_label(res, s)} {_month_label(d)}" for s, d in events[:_JUMP_MAX_SHOWN]]
    if len(events) > len(shown):
        shown.append(_T("note_more").format(n=len(events) - len(shown)))
    return shown


def _result_notes(res):
    """Analysed period and what the reader should know about the data."""
    st.caption(_T("note_period").format(start=res.start_date.replace("-", "/"),
                                        end=res.end_date.replace("-", "/")))
    for fr in res.funds:
        if getattr(fr, "missing_symbols", None):
            msg = _T("note_missing").format(fund=fr.fund_name)
            if fr.reweighted:
                msg += _T("note_reweighted")
            st.warning(msg + "\n\n" + "\n".join(f"- {_asset_label(res, s)}" for s in fr.missing_symbols))
    for name in getattr(res, "dropped_funds", []):
        st.warning(_T("note_dropped_fund").format(fund=name))
    # too few months for meaningful results
    n_months = _period_months(res)
    if n_months < 12:
        st.warning(_T("note_short_period").format(n=n_months))
    # a minimum weight above 100 / number of assets leaves only equal weights
    for fr in res.funds:
        n = len(fr.fund_tickers)
        if n and not getattr(fr, "fixed_weights", False) and res.min_weight > 1 / n + 1e-9:
            st.warning(_T("note_equal_weight").format(
                fund=fr.fund_name, mw=f"{res.min_weight * 100:g}", n=n, eq=f"{100 / n:.4g}"))
    for fr in res.funds:
        kind = getattr(fr, "opt_kind", "tangent")
        if kind != "tangent" and not getattr(fr, "fixed_weights", False):
            st.warning(_T(f"note_opt_{kind}").format(fund=fr.fund_name,
                                                     rfr=f"{res.risk_free_rate * 100:g}"))
    jumps = _price_jumps(res)
    if jumps:
        st.info(_T("note_jumps") + "\n\n" + "\n".join(f"- {j}" for j in jumps))
    first = min(res.prices[t].first_valid_index() for fr in res.funds for t in fr.fund_tickers)
    for b in _load_benchmarks(BENCHMARKS_PATH, res.user_country)[1]:
        if b["symbol"] not in res.bench_tickers:
            st.info(_T("note_bench_none").format(name=b["name"]))
            continue
        b0 = res.prices[b["symbol"]].first_valid_index()
        if b0 > first:
            st.info(_T("note_bench_start").format(name=b["name"],
                                                  month=_month_label(b0)))


def _frontier_shown(res, fr) -> bool:
    """Min weight only constrains optimized funds; specified weights are drawn as is."""
    return getattr(fr, "fixed_weights", False) or res.min_weight <= 0


def _invest_count(fr) -> None:
    """Stocks with a weight above 0% (the table's rows). Red outside 10-20, the
    contest's rule for a report to be judged."""
    n = sum(1 for w in fr.weights.values() if w > 0)
    text = _T("invest_count").format(n=n)
    st.caption(f":red[{text}]" if n < 10 or n > 20 else text)


def _results():
    res = st.session_state.analysis_result
    if not hasattr(res, "_uid"): return   # nothing analysed yet (or before an update of the app)
    if st.session_state.get("_chart_lang", st.session_state.lang) != st.session_state.lang:
        # tables and charts use the column names of the analysis language
        st.divider()
        st.info(_T("note_lang_changed"))
        return
    L = _L[st.session_state.lang]
    st.divider()
    _result_notes(res)

    # ── Per-fund weights ─────────────────────────────────────────────────
    any_fixed = any(getattr(fr, "fixed_weights", False) for fr in res.funds)
    if any_fixed:
        _sec("section_weights_mixed", "desc_weights_mixed")
    else:
        _sec("section_weights", "desc_weights")
    if len(res.funds) == 1:
        # Single fund: same layout as before
        c1, c2 = st.columns([1.2, 1])
        with c1:
            st.dataframe(res.funds[0].weights_df, width="stretch", hide_index=True)
            _invest_count(res.funds[0])
        with c2:
            _chart("chart_weights", res, L, fund_idx=0)
    else:
        # Multiple funds: tabbed view ((最適化)/(指定) only when the modes differ in use)
        fund_tabs = st.tabs([fr.fund_name + (_T("tag_fixed" if getattr(fr, "fixed_weights", False)
                                                else "tag_optimize") if any_fixed else "")
                             for fr in res.funds])
        for fi, tab in enumerate(fund_tabs):
            with tab:
                c1, c2 = st.columns([1.2, 1])
                with c1:
                    st.dataframe(res.funds[fi].weights_df, width="stretch", hide_index=True)
                    _invest_count(res.funds[fi])
                with c2:
                    _chart("chart_weights", res, L, fund_idx=fi)

    st.divider(); _sec("section_performance", "desc_performance")
    _pct = st.column_config.NumberColumn(format="percent")
    _num = st.column_config.NumberColumn(format="%.3f")
    st.dataframe(
        res.comparison_df,
        width="stretch",
        hide_index=True,
        column_config={
            L["col_sharpe"]:     _num,
            L["col_ann_return"]: _pct,
            L["col_ann_risk"]:   _pct,
            L["col_cum_return"]: _pct,
            L["col_var"]:        _pct,
            L["col_cvar"]:       _pct,
            L["col_beta"]:       _num,
            L["col_ir"]:         _num,
        },
    )
    st.caption(_T("note_performance"))
    notes = _data_period_notes(res)
    for _, level, body in notes:
        if level == "late":
            st.warning(body, icon="⚠️")
    notes = [n for n in notes if n[1] != "late"]
    if notes:
        with st.expander(_T("data_note_title").format(
                funds=_T("data_note_sep").join(n[0] for n in notes)), expanded=False):
            for i, (_, _, body) in enumerate(notes):
                if i: st.divider()
                st.markdown(body)
    st.download_button(_T("download_xlsx"), res._files["analysis_results.xlsx"], "analysis_results.xlsx",
                       _XLSX, key="xl", on_click="ignore")

    cc = _get_custom_colors(res)

    st.divider(); _sec("section_cum_bar", "desc_cum_bar")
    show_bench = _bench_toggle(res)
    _chart("chart_cum_bar", res, L, custom_colors=cc, show_bench=show_bench)
    _dl(_CUM_PNGS[0])

    # ── Efficient frontier (per-fund) ─────────────────────────────────────
    st.divider()
    hidden_msg = _T("msg_frontier_hidden").format(pct=f"{res.min_weight * 100:g}")

    def _frontier(fi, png):
        if not _frontier_shown(res, res.funds[fi]):
            st.markdown(hidden_msg); return
        _chart("chart_efficient_frontier", res, L, fund_idx=fi, show_assets=show_assets)
        if getattr(res.funds[fi], "fixed_weights", False):
            st.caption(_T("desc_frontier_fixed"))
        _dl(png)

    st.session_state.setdefault("ef_show_assets", True)

    def _frontier_head():
        st.subheader(_T("section_frontier"))
        st.markdown(_T("desc_frontier" if st.session_state["ef_show_assets"]
                       else "desc_frontier_no_assets"))

    def _asset_toggle(over_tabs: bool) -> bool:
        """One switch for the stock points of every fund's chart (screen and PNG).
        Shown at the right end of the fund tabs' row (over_tabs) or above the chart."""
        st.markdown(f"""<style>
        .st-key-ef_show_assets {{
            align-self: flex-end !important; margin-left: auto !important;
            width: fit-content !important; max-width: fit-content !important;
            {"margin-bottom: -2.9rem !important; position: relative; z-index: 10;" if over_tabs else ""}
        }}
        @media (max-width: 640px) {{ .st-key-ef_show_assets {{ margin-bottom: 0 !important; }} }}
        </style>""", unsafe_allow_html=True)
        show = st.toggle(_T("label_show_assets"), key="ef_show_assets", help=_T("help_show_assets"))
        if st.session_state["_png_opts"]["show_assets"] != show:
            _redo_pngs(frontier_png_names(res), show_assets=show)
        return show

    if not any(_frontier_shown(res, fr) for fr in res.funds):
        st.subheader(_T("section_frontier"))
        st.markdown(hidden_msg)
    elif len(res.funds) == 1:
        _frontier_head()
        show_assets = _asset_toggle(over_tabs=False)
        _frontier(0, frontier_png_names(res)[0])
    else:
        _frontier_head()
        show_assets = _asset_toggle(over_tabs=True)
        ef_tabs = st.tabs([fr.fund_name for fr in res.funds])
        for fi, (tab, png) in enumerate(zip(ef_tabs, frontier_png_names(res))):
            with tab:
                _frontier(fi, png)

    st.divider(); _sec("section_cum_line", "desc_cum_line")
    _chart("chart_cum_line", res, L, custom_colors=cc, show_bench=show_bench)
    _dl(_CUM_PNGS[1])

    st.divider(); st.subheader(_T("btn_download_all"))
    cz, cj, ce = st.columns(3)
    with ce: _dl(_SUP_XLSX)
    with cz: _dl(_ZIP)   # after all the others: it holds them
    cj.download_button(_T("download_json"), res._files["output.json"], "output.json",
        "application/json", key="json_dl", on_click="ignore")


# During the analysis: disable what would interrupt it (any widget triggers a rerun).
# Tabs, expanders and scrolling stay usable. Gone with the rerun after the analysis.
_LOCK_CSS = """<style>
:is([data-testid="stButton"], [data-testid="stDownloadButton"], [data-testid="stCheckbox"],
    [data-testid="stTextInput"], [data-testid="stNumberInput"], [data-testid="stDateInput"],
    [data-testid="stSelectbox"], [data-testid="stColorPicker"],
    [data-testid="stCustomComponentV1"], .kst-x) {
    pointer-events: none !important;
    opacity: 0.5 !important;
}
</style>"""


@st.fragment(run_every=0.3)
def _resume_search():
    """After a fund was deleted: this run ends (so its tab disappears), then the
    held search starts in the next one."""
    st.session_state["_resume_tick"] += 1
    if st.session_state["_resume_tick"] >= 2:
        st.rerun()


def main():
    _init()   # title and language are drawn by _header() on every page
    st.caption(_T("app_description"))
    st.write(""); st.write(""); st.write("")   # a little more room before the first section
    _period()
    pending = _fund_tabs()
    st.write("")
    if _run_button():
        st.markdown(_LOCK_CSS, unsafe_allow_html=True)
        with st.spinner(""): _analyse()
        st.rerun()
    if st.session_state.get("_run_error"):
        st.error(st.session_state["_run_error"])
    _results()
    st.divider()
    # what the app is for, at the bottom with the data credit (no blue box at the top)
    st.caption(_T("app_notice") + "  \n" + _T("edinet_attribution"))
    pending = [(cv, f) for cv, f in pending if int(cv.get("seq", -1)) != f.get("_sym_last_seq")]
    if st.session_state.pop("_hold_search", False) and pending:
        st.session_state["_resume_tick"] = 0
        _resume_search()
    elif any([handle_fund(cv, f) == "new_results" for cv, f in pending]):
        st.rerun()

# ── Pages ─────────────────────────────────────
APP_VERSION = "v3.42"
# at the bottom of every page, as in the v2.1 manual; the app is built on the friend's MaysakJet
COPYRIGHT = ("Copyright © 2025–2027 Ryoji Okoshi. All Rights Reserved. "
             "Based on [MaysakJet](https://maysak-mayjet-stocksharpekit.streamlit.app/).")

# Widgets on the analysis page. Streamlit deletes their values as soon as another
# page is opened, so a copy is kept under "_kept" and written back on return.
_KEEP_PREFIX = ("lang_sel", "sd_cal", "ed_cal", "rfr", "mw", "ctry", "mdd", "mon",
                "fund_name_", "weight_fixed_", "_cp_fund_", "_sel_fund_style_",
                "_cp_bench_", "_sel_bench_style_", "ef_show_assets", "show_bench")
_SWITCHES = ("ef_show_assets", "show_bench")   # in the results: not drawn in every run


def _save_widget_state():
    st.session_state["_kept"] = {k: st.session_state[k] for k in st.session_state.keys()
                                 if isinstance(k, str) and k.startswith(_KEEP_PREFIX)}


def _restore_widget_state() -> bool:
    """Write back the values deleted while another page was open. Returns True when
    something was restored: the caller reruns once, so the widgets are drawn from
    plain values (no "set via Session State API" warning).
    While this page stays open only the switches can go (nothing to switch in the
    results). They are written back without a rerun: it would lose the press of a
    button that started this run."""
    came_back = "sd_cal" not in st.session_state   # the start date is drawn in every run
    restored = False
    fids = {f["id"] for f in (st.session_state.get("funds") or [])}
    for k, v in st.session_state.get("_kept", {}).items():
        fid = k.rsplit("_", 1)[-1]
        if k.startswith(("fund_name_", "weight_fixed_", "_cp_fund_", "_sel_fund_style_")) and fid not in fids:
            continue   # a deleted fund
        if k not in st.session_state and (came_back or k in _SWITCHES):
            st.session_state[k] = v
            restored = came_back
    return restored


def _analysis_page():
    if _restore_widget_state():
        st.rerun()
    _save_widget_state()
    main()
    _save_widget_state()   # after deletions etc. in this run
    st.caption(f"{APP_VERSION}　{COPYRIGHT}")
    _finish_files()   # last: everything else is on the page already


def _page_title(text):
    """Page name of the other pages, as large as 分析期間・設定 on the analysis page
    and with the same space above it as that heading has below the description."""
    st.space(_TITLE_GAP)
    st.markdown(f"### {text}")


_TITLE_GAP = 32   # px: as far as the analysis page has from its description to 分析期間・設定


_GUIDE_DIR = Path(__file__).parent / "guide"
_GUIDE_WIDTH = 1066   # px: the text width with the sidebar open on a 1536px-wide laptop
                      # screen; also used by the changelog page
# Easier reading, like a blog: more space between lines and paragraphs, more
# space above a heading than below it, and one colour for the headings.
# Colours with light-dark(): the portfolio blue of the analysis charts on the
# light theme, a lighter blue on the dark theme (the chart blue is too dark
# there). The figures have a white background, so on the dark theme a 20% dark
# layer lies over them to glare less (the caption under them is kept clear).
# Pure CSS, so it follows a theme change at once.
_GUIDE_CSS = """<style>
.st-key-guide [data-testid="stMarkdownContainer"] p,
.st-key-guide [data-testid="stMarkdownContainer"] li { line-height: 1.85; }
.st-key-guide [data-testid="stMarkdown"] { margin-bottom: 0.75rem; }
.st-key-guide h3[id^="guide-"] { margin-top: 3rem; padding-bottom: 0.4rem; margin-bottom: 1rem;
                   border-bottom: 2px solid light-dark(#2563EB, #60A5FA); }
.st-key-guide h3#guide-0 { margin-top: 0; }   /* the first chapter: right under the description */
.st-key-guide h4 { margin-top: 1.75rem; color: light-dark(#2563EB, #60A5FA); }
.st-key-guide [data-testid="stImageContainer"] { position: relative; }
.st-key-guide [data-testid="stImageContainer"]::after { content: ""; position: absolute; inset: 0;
    pointer-events: none; background: light-dark(transparent, rgb(0 0 0 / 20%)); }
.st-key-guide [data-testid="stImageCaption"] { position: relative; z-index: 1;
    background: light-dark(transparent, #0E1117); }
/* tables: Streamlit keeps a cell's text within 400px; here it may use the whole cell */
.st-key-guide [data-testid="stTable"] td [data-testid="stMarkdownContainer"] { max-width: none; }
/* a note with a figure: the colours of st.info, also over the figure's white background */
.st-key-guide_note { padding: 1rem; border-radius: 0.5rem;
    background: light-dark(rgb(28 131 255 / 10%), rgb(61 157 243 / 20%)); }
.st-key-guide_note p { color: light-dark(rgb(0 84 163), rgb(61 157 243)); }
.st-key-guide_note [data-testid="stImageContainer"]::after {
    border-radius: 0.5rem; background: light-dark(rgb(28 131 255 / 10%), rgb(0 0 0 / 20%)); }
/* contents list in the sidebar: plain text, the chapter being read in the heading blue */
/* as quiet as the page menu above it: its size and its slightly faded text colour */
.st-key-guide_toc p, .st-key-guide_toc li { font-size: 14px; }
.st-key-guide_toc a { color: light-dark(rgb(49 51 63 / 80%), rgb(245 246 247 / 80%)) !important;
                      text-decoration: none !important; }
.st-key-guide_toc a.kst-here { color: light-dark(#2563EB, #60A5FA) !important; font-weight: 700; }
</style>"""

# Marks the chapter being read in the sidebar contents list (class kst-here):
# the last chapter heading above the upper part of the window. Installed once
# in the app's own window (with P.Function, like _TAB_CLOSE_INSTALL, so it keeps
# working after this page's iframe is gone); runs on every scroll and does
# nothing on the other pages.
_TOC_INSTALL = """
const D = document;
window.__kstToc = function () {
  const links = D.querySelectorAll('.st-key-guide_toc a');
  const heads = [...D.querySelectorAll('[id^="guide-"]')];
  if (!links.length || !heads.length) return;
  const main = D.querySelector('[data-testid="stMain"]');
  let here = heads[0].id;
  for (const h of heads) if (h.getBoundingClientRect().top <= 150) here = h.id;
  if (main && main.scrollTop + main.clientHeight >= main.scrollHeight - 4)
    here = heads[heads.length - 1].id;            // at the very end: the last chapter
  links.forEach(a => a.classList.toggle('kst-here', a.getAttribute('href') === '#' + here));
};
D.addEventListener('scroll', () => window.__kstToc(), { capture: true, passive: true });
"""
_TOC_JS = f"""<script>
(function () {{
  const P = window.parent;
  if (!P.__kstToc) P.Function({json.dumps(_TOC_INSTALL)})();
  [300, 1000, 2500].forEach(t => P.setTimeout(() => P.__kstToc(), t));
}})();
</script>"""


def _guide_page():
    """The explainer as a page. guide/content.py is the explainer's own source
    (written with the helpers below for the Word file), so both say the same.
    Laid out like a blog: a contents list linking to each chapter, and a narrow
    figure set beside the text that explains it."""
    img = _GUIDE_DIR / "img"
    src = (_GUIDE_DIR / "content.py").read_text(encoding="utf-8")
    names = {"FIG": img, "SHOT": img, "basic": img / "basic.png", "search": img / "search.png",
             "hidden": img / "hidden.png", "NOTE": ("F9FAFB", "D1D5DB", None),
             "WARN": ("FEF2F2", "FCA5A5", None), "GRAYT": None, "DARK": None}

    # 1st pass: only collect the chapter headings, for the contents list
    toc = []
    def _h(lvl, text):
        if lvl == 1:
            toc.append(text)
    _skip = lambda *a, **k: None
    exec(src, {**names, "H": _h, "P": _skip, "B": _skip, "BOX": _skip, "TABLE": _skip, "IMGP": _skip, "DL": _skip})

    # contents list in the sidebar, under the page menu: always at hand while scrolling
    with st.sidebar.container(key="guide_toc"):
        st.markdown("**目次**  \n" + "\n".join(f"- [{ch}](#guide-{i})" for i, ch in enumerate(toc)))
        _run_js(_TOC_JS)   # in the sidebar: no extra space above the page name

    st.markdown(_GUIDE_CSS, unsafe_allow_html=True)
    # a column of at most _GUIDE_WIDTH in the middle (narrower windows: the window's
    # width); key: the CSS above touches only this page
    with st.container(horizontal_alignment="center"), st.container(width=_GUIDE_WIDTH, key="guide"):
        _page_title("理論と使い方")
        st.caption("ポートフォリオ理論の考え方と、このツールの使い方を説明します。  \n"
                   "このページの解説は、万全を期していますが、作成者の理解をもとにまとめたもので、正確さを保証するものではありません。")

        # 2nd pass: the page. Text after a narrow figure goes in the column beside it.
        side = [None]
        def _out():
            return side[0] if side[0] is not None else st.container()

        chapter = [0]
        def H(lvl, text):
            side[0] = None
            if lvl == 1:
                st.write("")
                st.subheader(text, anchor=f"guide-{chapter[0]}")
                chapter[0] += 1
            else:
                st.markdown("#" * (lvl + 2) + " " + text)   # 2 → ####, 3 → #####

        def P(text, size=None, color=None, align=None, after=None):
            with _out():
                (st.caption if size and size < 10 else st.markdown)(text)   # small grey notes

        def B(*items, style="List Bullet"):
            num = style == "Num"
            with _out():
                st.markdown("\n".join(f"{i}. {t}" if num else f"- {t}" for i, t in enumerate(items, 1)))

        def BOX(title, lines, fill="EFF6FF", edge=None, title_color=None, img=None):
            side[0] = None
            if img:                         # a note with a figure: like st.info (_GUIDE_CSS)
                with st.container(key="guide_note"):
                    st.markdown(f"**{title}**")
                    with st.container(horizontal_alignment="center"), st.container(width=550):
                        st.image(str(img), width="stretch", output_format="PNG")   # 125 mm in the document
                    st.markdown("\n\n".join(lines))
                return
            body = "\n\n".join(([f"**{title}**"] if title else []) + list(lines))
            if fill == "FEF2F2":            # red box in the document: a caution
                st.error(body)
            elif fill == "FFFBEB":          # yellow box: a formula
                st.warning(body)
            elif fill == "F9FAFB":          # grey box: an example to copy
                with st.container(border=True):
                    st.markdown(body)
            else:
                st.info(body)

        def TABLE(rows, widths=None, header=True, size=None):
            side[0] = None
            head, *rest = rows
            # the standard table part, without the row numbers. Very short cells
            # (第1章, リターン, …) are kept on one line: a word joiner (U+2060) between
            # their characters, as Japanese text may otherwise break between any two.
            # Only very short ones, so that on a phone the other columns keep room.
            # A cell given as a list of [label, count] rows: one line for each row.
            def keep(t):
                if isinstance(t, list):
                    return "  \n".join(f"{a}：{b}" for a, b in t)
                return "\u2060".join(t) if len(t) <= 4 else t
            st.table(pd.DataFrame([[keep(c) for c in r] for r in rest], columns=[keep(h) for h in head])
                     .style.hide(axis="index"))

        def IMGP(path, width_mm=160, caption=None):
            if width_mm <= 110:             # a chart: figure on the left, its text on the right
                left, right = st.columns(2, gap="large", vertical_alignment="center")
                left.image(str(path), caption=caption, width="stretch", output_format="PNG")
                side[0] = right
            else:                           # a wide figure: its own size, in the middle
                side[0] = None              # (a box of that width: narrower on a phone)
                with st.container(horizontal_alignment="center"), st.container(width=round(width_mm * 4.4)):
                    st.image(str(path), caption=caption, width="stretch", output_format="PNG")

        def DL(label, file, name):          # a file of the guide folder to download
            side[0] = None
            st.download_button(label, (_GUIDE_DIR / file).read_bytes(), name, on_click="ignore")

        exec(src, {**names, "H": H, "P": P, "B": B, "BOX": BOX, "TABLE": TABLE, "IMGP": IMGP, "DL": DL})
        side[0] = None
        st.divider()
        st.caption(COPYRIGHT)


# Version = v3.<GitHub PR number>; newest first. Written for the app's users.
# Dates only for v2.0-v2.2, v3.0 and the official release (v3.16) on;
# the others have none on purpose.
_CHANGELOG = [
    ("v3.42", ["狭い画面やダークモードで、文字や記号の一部が切れたり見えにくかったりするところを修正"]),
    ("v3.41", ["日本株の候補が出るまでの時間を短くした（日本の会社と同じ番号の外国株は、2330.TW のように記号を付けて入力）",
               "読み取れない行や、すでに表にある銘柄を入力したとき、表の中で知らせるようにした"]),
    ("v3.40", ["「理論と使い方」の第4章から、算出式の画像と Word をダウンロードできるようにした"]),
    ("v3.39", ["「理論と使い方」に、レポートに載せる算出式を追加（リターンとリスクは第4章、シャープレシオは第5章）",
               "分析の後にファンドを削除したときなどに、グラフで別のファンドと同じ色になることがある不具合を修正（計算結果は変わらない）"]),
    ("v3.38", ["ダウンロードに「補足データ」を追加（銘柄ごとの成績と、月ごとの推移をまとめた Excel）",
               "JSON の内容を整理し、入力した内容、銘柄ごとの成績、月ごとの推移も入れた",
               "「銘柄解決ログ」は、ほかのファイルと内容が重なるため廃止"]),
    ("v3.37", ["分析の結果と、その後の設定変更の表示を速くした（計算結果は変わらない）",
               "PNG と ZIP のダウンロードボタンは、結果が表示された少し後に押せるようになる",
               "何人かが同時に使うと、ダウンロードした PNG の大きさや文字が乱れることがある不具合を修正（v3.33 の修正で残っていた分）"]),
    ("v3.36", ["分析期間の月数の数え方を調整（結果が少し変わることがあります）",
               "累積リターン推移のグラフ（PNG）の横軸の日付を、分析期間に合わせて見やすく調整",
               "累積リターン推移と効率的フロンティアのグラフ（PNG）の余白を調整"]),
    ("v3.35", ["入力欄と投資比率の表の下に、銘柄数を表示（結果では、10〜20銘柄から外れると赤字）",
               "ダウンロードする Excel を見やすく作り直した",
               "Excel に、無リスク金利と最小投資比率、計算に使った期間、投資する銘柄数、計算から除いた銘柄などの注意を追加"]),
    ("v3.34", ["「日経225・TOPIX を表示」の切り替えを追加（オフにすると、累積リターンの2つのグラフから消える）",
               "最小投資比率や言語などを変えた後に、ボタンを1回押しても反応しないことがある不具合を修正",
               "全角で入力した証券コード（７２０３）も読み取れるようにした",
               "Yahoo Finance の検索が一時的に失敗すると、その後5分間「見つかりません」と表示される不具合を修正",
               "ファンド名に記号を使っても、Excel に入力どおり表示されるようにした"]),
    ("v3.33", ["前回の更新（v3.32）が原因で、上場廃止になった銘柄が警告なしで計算に入ることがある不具合を、緊急で修正",
               "分析、銘柄の貼り付け、ページの切り替えなどにかかる時間を短くした（計算結果は変わらない）",
               "何人かが同時に使うと、ダウンロードした PNG の余白や大きさが変わることがある不具合を修正"]),
    ("v3.32", ["英語表示でダウンロードした Excel ファイルが開けない不具合を修正",
               "Yahoo Finance が混み合って株価がそろわないとき、英語のエラーや誤った計算結果を出さず、お知らせを表示するようにした",
               "分析終了日や Excel の「最終計算日時」などの日付と時刻を、日本時間に統一",
               "Yahoo Finance にない銘柄の株価を、少ない問い合わせ回数で取得するようにした",
               "使っている部品（Streamlit・yfinance・pandas・日本語フォント）の今後の更新で動かなくなるおそれのある部分を、先に直した（見た目と計算結果は変わらない）"]),
    ("v3.31", ["スマホなど幅の狭い画面で、タブを横に送ると、タブの下の線が途中で切れる不具合を修正",
               "Streamlit が将来削除すると予告しているプログラムの書き方を、新しい書き方に置き換えた（見た目と動作は変わらない）"]),
    ("v3.30", ["1番目のファンドのデータが短いと、日経225・TOPIX もその短い期間で計算され、2番目以降のファンドと違う期間で比べていた不具合を修正。日経225・TOPIX は設定した分析期間で計算し、それより期間が短いファンドには注意を表示",
               "ファンドを削除してから新しいファンドを作ると、ほかのファンドと同じ色になることがある不具合を修正",
               "分析期間が12か月未満のときと、最小投資比率のために均等配分になったときに、注意を表示",
               "分析のあとで言語を切り替えると、結果の表と図が壊れる不具合を修正（再実行を案内）",
               "「2330.TW」のように取引所の記号まで入力したときは、対象国の設定に関係なく、その銘柄を確定するようにした",
               "Excel の期待リターン・リスク・シャープレシオを、文字ではなく数値で出力するようにした",
               "投資比率の表で、各銘柄の比率の合計が「合計」行と合わないことがある不具合を修正",
               "スマホなど幅の狭い画面で、右端のタブ（TOPIX など）が「＋」の下に隠れて押せない不具合を修正"]),
    ("v3.29", ["見つからない銘柄や、候補を選んでいない銘柄が残っているときは、分析を実行できないようにした"]),
    ("v3.28", ["「理論と使い方」のページを追加（ポートフォリオ理論の解説と、レポートの書き方）",
                             "「更新履歴」のページを追加し、左のメニューでページを切り替えられるようにした",
                             "ダウンロードしたoutput.jsonが、ほかのツールで読み込めないことがある不具合を修正"]),
    ("v3.27", ["無リスク金利が高すぎるときなど、シャープレシオが最大の比率を求められなかったときに注意を表示",
                             "最適投資比率の説明文と、パフォーマンス比較の注記を修正"]),
    ("v3.26", ["画面上部の青い注意書きをやめ、アプリの説明を画面の下にまとめた",
                             "ファンド管理の中身を囲んでいた枠線をなくし、見た目を整理",
                             "銘柄の入力中にライト・ダークを切り替えると、銘柄表の色が変わらない不具合を修正"]),
    ("v3.25", ["国を中国（CN）にすると分析が止まる不具合を修正",
                             "1文字のファンド名のタブを押すと、削除の確認が出る不具合を修正"]),
    ("v3.24", ["最適投資比率などの結果で、日本株の銘柄名を日本語で表示"]),
    ("v3.23", ["結果に福岡・札幌の取引所の記号を表示",
                             "投資比率の表の見出しの順番を修正"]),
    ("v3.22", ["福岡・札幌だけに上場している会社も分析できるようにした"]),
    ("v3.21", ["効率的フロンティアの図で、銘柄の点の表示・非表示を切り替えられるようにした"]),
    ("v3.20", ["ファンドのタブに、入力したファンド名を表示"]),
    ("v3.19", ["ファンドの初期の色を、日経平均・TOPIX と重ならない色に変更"]),
    ("v3.18", ["分析期間の全体を使って計算するようにした",
                             "データについての注意を結果に表示"]),
    ("v3.17", ["検索中・分析中にほかの操作をしても、処理が止まらないようにした",
                             "ファンド名の不具合を修正"]),
    ("v3.16", ["正式版を公開",
                             "ファンドごとに投資比率を指定して分析できるようにした",
                             "図の推定値を表の値とそろえた"]),
    ("v3.15", ["英語表示で「最低投資比率」の名前が出ていなかった不具合を修正"]),
    ("v3.14", ["スマホの画面に銘柄表が収まるようにした"]),
    ("v3.13", ["最低投資比率を設定したときは、効率的フロンティアの図を表示しないようにした"]),
    ("v3.12", ["TOPIX のデータと、累積リターンの棒グラフのラベルを修正"]),
    ("v3.11", ["リスクの推定に分析期間の一部しか使えないとき、その注意を表示"]),
    ("v3.10", ["分析期間の初期値を3年から5年に変更"]),
    ("v3.9", ["「分析期間・設定」の見出しにアイコンを追加"]),
    ("v3.8", ["ローリング・シャープレシオとドローダウンの図を削除"]),
    ("v3.7", ["ファンドを削除すると別のファンドが消える不具合を修正",
                            "ファンドのタブに削除ボタン（×）を追加"]),
    ("v3.6", ["日本株を会社名で検索できるようにした"]),
    ("v3.4", ["ファンドのタブを追加しやすくした"]),
    ("v3.3", ["分析期間・設定をファンドのタブの上に移動"]),
    ("v3.2", ["複数のファンドをタブで切り替えて比較できるようにした"]),
    ("v3.1", ["日経平均・TOPIX と比較できるようにした",
              "グラフの色を変え、色を選ぶ部分を修正"]),
    ("v3.0", ["MaysakJet 版をもとに、倉田ゼミ向けの Kurata Stock Tools として開発を始めた"]),
    ("MaysakJet 版（Web アプリ β 版）",
             ["v2.2 をもとに、友人が Streamlit の Web アプリとして作り直した",
              "Google Colab や Google Sheets を使わず、ブラウザだけで使えるようになった",
              "MaysakJet 版は現在も友人が別に開発している（番号は付けていない）"]),
    ("v2.2", ["新しく上場した銘柄があると計算できない不具合を修正",
              "シャープレシオの列を追加",
              "グラフの題名に分析期間を表示",
              "ファンド名を自由に付けられるようにした",
              "投資比率に上限・下限を付けるチェックボックスを追加（下限は均等配分の10分の1、上限は15%）"]),
    ("v2.1", ["友人2人の協力で、大越の手元の Google Colab と Google Sheets を複製して、誰でも自分用のものを自動で作れるようにした",
              "リンクを開いて Colab の実行ボタンを押し、権限の許可を押していくだけで準備が終わる",
              "取扱説明書とあわせて、2025/12/24 にゼミで発表した"]),
    ("v2.0", ["友人2人の協力で、設計を見直して作り直した"]),
    ("v1.0", ["大越が作った最初の版。Google Colab と Google Sheets で動く"]),
]


_CHANGELOG_DATES = {
    "v3.42": "2027/01/01",
    "v3.41": "2026/12/30",
    "v3.40": "2026/12/26",
    "v3.39": "2026/12/26",
    "v3.38": "2026/12/24",
    "v3.37": "2026/12/23",
    "v3.36": "2026/12/22",
    "v3.35": "2026/12/22",
    "v3.34": "2026/12/21",
    "v3.33": "2026/12/21",
    "v3.32": "2026/12/20",
    "v3.31": "2026/12/18", "v3.30": "2026/12/18", "v3.29": "2026/12/16", "v3.28": "2026/12/14",
    "v3.27": "2026/12/11", "v3.26": "2026/12/10", "v3.25": "2026/12/10", "v3.24": "2026/12/10",
    "v3.23": "2026/12/09", "v3.22": "2026/12/09", "v3.21": "2026/12/09",
    "v3.20": "2026/12/08", "v3.19": "2026/12/01", "v3.18": "2026/12/01",
    "v3.17": "2026/11/30", "v3.16": "2026/11/27",
    "v3.0": "2026/05/14",
    "v2.2": "2026/01/02", "v2.1": "2025/12/21", "v2.0": "2025/12/21",
}

# shown in a box under the MaysakJet entry: links, and a word to the seminar about the friends
_MAYSAK_BOX = [
    "MaysakJet 版: [maysak-mayjet-stocksharpekit.streamlit.app](https://maysak-mayjet-stocksharpekit.streamlit.app/)",
    "公開時の投稿（X）: [x.com/maysakjet](https://x.com/maysakjet/status/2054859872894923259)",
    "MaysakJet 版は、友人が作ってくれたものです。"
    "投稿にいいね・リポストをしてもらえるとありがたいです！！",
]


def _changelog_page():
    # the same column as 理論と使い方: at most _GUIDE_WIDTH, in the middle
    with st.container(horizontal_alignment="center"), st.container(width=_GUIDE_WIDTH):
        _page_title("更新履歴")
        st.caption("v1.0〜v2.2 は Google Colab と Google Sheets で動く版です。"
                   "その後、友人が Web アプリとして作り直した MaysakJet 版をもとに、"
                   "v3.0 から Kurata Stock Tools として開発しています。"
                   "v3 の番号の後ろの数字は、GitHub での変更の番号です。"
                   "使い方が大きく変わる更新や、新しいツールを加える更新のときは、v4.0 のように前の数字を上げます。")
        for ver, items in _CHANGELOG:
            date_s = _CHANGELOG_DATES.get(ver)
            st.markdown(f"**{ver}**（{date_s}）" if date_s else f"**{ver}**")
            st.markdown("\n".join(f"- {it}" for it in items))
            if ver.startswith("MaysakJet"):
                st.info("  \n".join(_MAYSAK_BOX))   # a coloured box (standard part, no CSS)
        st.divider()
        st.caption(COPYRIGHT)


_NAV_CSS = """
<style>
/* style-only markdown blocks take no space */
[data-testid="stElementContainer"]:has([data-testid="stMarkdown"] style) {
    display: none !important;
}
/* Sidebar page menu: the open page in the same red as the run button */
[data-testid="stSidebarNavLink"][aria-current="page"] { background-color: #FF4B4B; }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color: #FFFFFF; }
/* The sidebar keeps its width: no drag handle, and a width the browser
   remembers from earlier is not used either */
[data-testid="stSidebar"] div:has(> [data-testid="stSidebarResizeHandle"]) { display: none; }
[data-testid="stSidebar"][data-collapsed="false"] { width: 300px !important; }
/* The sidebar's close button («) always shown, not only on hover */
[data-testid="stSidebarCollapseButton"] { visibility: visible !important; }
</style>
"""


@st.cache_resource(show_spinner=False)
def _settle_in():
    """Once per server start: what is loaded now stays for good, so the tidying that Streamlit
    does after every page run can skip it."""
    gc.collect()
    gc.freeze()


if __name__ == "__main__":
    # page menu in the sidebar (colours: .streamlit/config.toml);
    # only the open page runs its code
    _pg = st.navigation([st.Page(_analysis_page, title="分析", url_path="analysis", default=True),
                         st.Page(_guide_page, title="理論と使い方", url_path="guide"),
                         st.Page(_changelog_page, title="更新履歴", url_path="changelog")],
                        position="sidebar")
    _init()
    # The reading pages: the title in their column, so its edges line up with the text.
    # The analysis page uses the same containers at full width: with a different
    # nesting, the old language box stays on screen until the new page is complete.
    _w = _GUIDE_WIDTH if _pg.url_path in ("guide", "changelog") else "stretch"
    with st.container(horizontal_alignment="center"), st.container(width=_w):
        _header()
    st.markdown(_NAV_CSS, unsafe_allow_html=True)
    _pg.run()
    _settle_in()
