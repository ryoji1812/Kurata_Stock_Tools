"""
app.py — Max Sharpe Portfolio Analyzer
Run:  streamlit run app.py
"""
from __future__ import annotations
import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
import pandas as pd
import streamlit as st

import streamlit.components.v1 as components

from lang import get_text, _L
from symbol_input_component import render_symbol_table, handle_fund
from analysis import run_analysis, NoPriceDataError
import charts_altair as ca
import charts_mpl    as cm
from downloads import (
    build_analysis_xlsx, build_resolved_xlsx,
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


# ── Fund helpers ──────────────────────────────────────────────────────────────

def _new_fund(idx: int = 1) -> dict:
    """Create a blank fund dict."""
    return {
        # Widget keys are built from this id (not the tab index), so deleting a
        # fund can't shift another fund's widgets. (id(object()) repeats values.)
        "id": uuid.uuid4().hex,
        "name": f"{_T('fund_default_name')} {idx}",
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
    today = date.today()
    _sd_default = today - timedelta(days=5 * 365)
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


def _inject_date_js():
    components.html(_DATE_JS, height=0)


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
    components.html(f"""<script>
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
    </script>""", height=0)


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
                       use_container_width=True):
            _close_delete_dialog()
            _delete_fund(fid)
            st.session_state["_hold_search"] = True   # let the tab disappear first
            st.rerun()
        if c_cancel.button(_T("btn_cancel"), key="dlg_del_fund_cancel",
                           use_container_width=True):
            _close_delete_dialog()
            st.rerun()

    _dialog()


def _top_bar():
    c1, c2 = st.columns([6, 1])
    c1.markdown("## 📈 Kurata Stock Tools")
    with c2:
        _opts   = ["JP", "EN"]
        _labels = {"JP": "日本語", "EN": "English"}
        sel = st.selectbox(
            "",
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
        today = date.today()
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
                use_container_width=True,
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

        /* Reserve right space so tabs don't slip under "+" */
        [data-baseweb="tab-list"] {
            padding-right: 4rem;
        }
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
            fund["name"] = st.session_state.get(_fname_key, fund["name"])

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
            c_default = _FUND_COLORS[i % len(_FUND_COLORS)]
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




def _get_custom_colors() -> dict:
    funds = st.session_state.funds
    fund_colors = []
    fund_styles = []
    for i, fund in enumerate(funds):
        fid = fund["id"]
        fund_colors.append(st.session_state.get(
            f"_cp_fund_{fid}", _FUND_COLORS[i % len(_FUND_COLORS)]))
        fund_styles.append(st.session_state.get(f"_sel_fund_style_{fid}", "solid"))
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


def _autosave(res, L: dict, chart_bytes: dict) -> None:
    """分析結果を ./portfolios/<name>_<timestamp>/ に自動保存する（zip 以外）。"""
    ts      = res.timestamp.replace("-", ".").replace(" ", "_").replace(":", ".")
    out_dir = Path("portfolios") / f"{res.portfolio_name}_{ts}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "analysis_results.xlsx").write_bytes(build_analysis_xlsx(res, L))
    (out_dir / "resolved_symbols.xlsx").write_bytes(build_resolved_xlsx(res))
    (out_dir / "output.json").write_bytes(build_output_json(res, L))
    for fname, data in chart_bytes.items():
        if data:
            (out_dir / fname).write_bytes(data)
    upload_to_drive_async(out_dir)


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
            dict(input=r["symbol"], symbol=r["symbol"], name=r.get("name_ja") or r.get("name", ""),
                 exchange=r.get("exchange", ""), country=r.get("country", ""))
            for r in confirmed
        ])
        multi_funds.append({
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
        st.session_state.analysis_result = res
        cc = _get_custom_colors()
        chart_bytes = {
            "cumulative_return_summary.png":    cm.mpl_cum_bar(res, L, custom=cc),
            "cumulative_return_timeseries.png": cm.mpl_cum_line(res, L, custom=cc),
        }
        # Per-fund efficient frontier charts (not for optimized funds under a min-weight
        # constraint: the curve is unconstrained, so it would not match the ★)
        for fi, (fr, png) in enumerate(zip(res.funds, frontier_png_names(res))):
            if not _frontier_shown(res, fr):
                continue
            chart_bytes[png] = cm.mpl_efficient_frontier(
                res, L, fund_idx=fi, show_assets=st.session_state.get("ef_show_assets", True))
        st.session_state.chart_bytes = chart_bytes
        st.session_state["_chart_lang"] = st.session_state.lang
        st.session_state["_ef_png_assets"] = st.session_state.get("ef_show_assets", True)
        _autosave(res, L, chart_bytes)
    except NoPriceDataError:
        st.session_state["_run_error"] = _T("err_no_price_data")
    except Exception as e:
        ph.error(f"{_T('analysis_error')}: {e}"); raise
    finally:
        ph.empty()


def _sec(t, d): st.subheader(_T(t)); st.markdown(_T(d))
def _dl(f):
    d = st.session_state.chart_bytes.get(f, b"")
    if d: st.download_button(_T("btn_download_png"), d, f, "image/png", key=f"dl_{f}")

_NOTE_MIN_GAP = 3   # months: a shorter common window than this is just data noise


def _data_period_notes(res):
    """[(fund_name, "warning"|"error", markdown)] for funds whose risk estimate
    could not use the whole analysis period."""
    jp = st.session_state.lang == "JP"
    notes = []
    for fr in res.funds:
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


def _results():
    res = st.session_state.analysis_result
    if res is None: return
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
        with c1: st.dataframe(res.funds[0].weights_df, use_container_width=True, hide_index=True)
        with c2:
            try: st.altair_chart(ca.chart_weights(res, L, fund_idx=0), use_container_width=True)
            except Exception as e: st.warning(str(e))
    else:
        # Multiple funds: tabbed view ((最適化)/(指定) only when the modes differ in use)
        fund_tabs = st.tabs([fr.fund_name + (_T("tag_fixed" if getattr(fr, "fixed_weights", False)
                                                else "tag_optimize") if any_fixed else "")
                             for fr in res.funds])
        for fi, tab in enumerate(fund_tabs):
            with tab:
                c1, c2 = st.columns([1.2, 1])
                with c1: st.dataframe(res.funds[fi].weights_df, use_container_width=True, hide_index=True)
                with c2:
                    try: st.altair_chart(ca.chart_weights(res, L, fund_idx=fi), use_container_width=True)
                    except Exception as e: st.warning(str(e))

    st.divider(); _sec("section_performance", "desc_performance")
    _pct = st.column_config.NumberColumn(format="percent")
    _num = st.column_config.NumberColumn(format="%.3f")
    st.dataframe(
        res.comparison_df,
        use_container_width=True,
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
    if notes:
        with st.expander(_T("data_note_title").format(
                funds=_T("data_note_sep").join(n[0] for n in notes)), expanded=False):
            for i, (_, _, body) in enumerate(notes):
                if i: st.divider()
                st.markdown(body)
    xlsx_b = build_analysis_xlsx(res, L)
    res_b  = build_resolved_xlsx(res)
    st.download_button(_T("download_xlsx"), xlsx_b, "analysis_results.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="xl")

    cc = _get_custom_colors()

    st.divider(); _sec("section_cum_bar", "desc_cum_bar")
    try: st.altair_chart(ca.chart_cum_bar(res, L, custom_colors=cc), use_container_width=True)
    except Exception as e: st.warning(str(e))
    _dl("cumulative_return_summary.png")

    # ── Efficient frontier (per-fund) ─────────────────────────────────────
    st.divider()
    hidden_msg = _T("msg_frontier_hidden").format(pct=f"{res.min_weight * 100:g}")

    def _frontier(fi, png):
        if not _frontier_shown(res, res.funds[fi]):
            st.markdown(hidden_msg); return
        try: st.altair_chart(ca.chart_efficient_frontier(res, L, fund_idx=fi, show_assets=show_assets),
                             use_container_width=True)
        except Exception as e: st.warning(str(e))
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
        if st.session_state.get("_ef_png_assets", True) != show:
            # redraw the PNGs (in the language of the analysis, like the other PNGs)
            Lc = _L[st.session_state.get("_chart_lang", st.session_state.lang)]
            for fi, (fr, png) in enumerate(zip(res.funds, frontier_png_names(res))):
                if png in st.session_state.chart_bytes:
                    st.session_state.chart_bytes[png] = cm.mpl_efficient_frontier(
                        res, Lc, fund_idx=fi, show_assets=show)
            st.session_state["_ef_png_assets"] = show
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
    try: st.altair_chart(ca.chart_cum_line(res, L, custom_colors=cc), use_container_width=True)
    except Exception as e: st.warning(str(e))
    _dl("cumulative_return_timeseries.png")

    st.divider(); st.subheader(_T("btn_download_all"))
    json_b = build_output_json(res, L)
    zip_b  = build_zip(xlsx_bytes=xlsx_b, resolved_bytes=res_b,
                       json_bytes=json_b, chart_bytes=st.session_state.chart_bytes)
    _ts = res.timestamp.replace("-", ".").replace(" ", "_").replace(":", ".")
    _zip_name = f"{res.portfolio_name}_{_ts}.zip"
    cz, cj, cr = st.columns(3)
    cz.download_button(_T("btn_download_all"), zip_b,
        _zip_name, "application/zip", key="zip")
    cj.download_button(_T("download_json"), json_b, "output.json",
        "application/json", key="json_dl")
    cr.download_button(_T("download_resolved"), res_b, "resolved_symbols.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="res_dl")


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
    _init(); _top_bar()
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

if __name__ == "__main__":
    main()
