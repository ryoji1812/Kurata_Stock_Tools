"""
downloads.py — Generate downloadable files (Excel, JSON, ZIP) as bytes.
Supports multiple funds via result.funds list.
"""

from __future__ import annotations

import io
import json
import math
import re
import unicodedata
import zipfile
from datetime import date, datetime

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from analysis import AnalysisResult


def _safe_names(names: list[str], bad: str, limit: int, reserved: tuple[str, ...] = ()) -> list[str]:
    """names with the characters in `bad` (regex class) replaced by "_", cut to
    `limit` characters and numbered so that no two are equal (ignoring case)."""
    used, out = {r.casefold() for r in reserved}, []
    for name in names:
        base = re.sub(bad, "_", name)[:limit] or "_"
        safe, k = base, 2
        while safe.casefold() in used:
            tail = f" ({k})"
            safe, k = base[:limit - len(tail)] + tail, k + 1
        used.add(safe.casefold())
        out.append(safe)
    return out


def _sheet_names(result: AnalysisResult, reserved: tuple[str, ...] = ()) -> list[str]:
    """Excel sheet title of each fund (Excel: 31 characters, no []:*?/\\, no outer ')."""
    return _safe_names([fr.fund_name for fr in result.funds],
                       r"[\[\]:*?/\\\x00-\x1f]|^'|'$", 31, reserved)


def frontier_png_names(result: AnalysisResult) -> list[str]:
    """File name of each fund's efficient frontier PNG."""
    if len(result.funds) == 1:
        return ["efficient_frontier.png"]
    stems = _safe_names([fr.fund_name for fr in result.funds], r'[\\/:*?"<>|\x00-\x1f]', 50)
    return [f"efficient_frontier_{s}.png" for s in stems]


def _no_formulas(wb: openpyxl.Workbook) -> None:
    """The files hold no formula of their own, so a text that starts with "=" is a name that
    somebody typed: keep it as text (openpyxl would make a formula that Excel runs)."""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type, cell.quotePrefix = "s", True


# ── Excel layout helpers ────────────────────────────────────────────────
_XL_LINE  = Side(style="thin", color="BFC5CE")
_XL_BOX   = Border(left=_XL_LINE, right=_XL_LINE, top=_XL_LINE, bottom=_XL_LINE)
_XL_HEAD  = PatternFill("solid", fgColor="DCE3EC")
_XL_SOFT  = PatternFill("solid", fgColor="EEF0F3")    # header of the estimate columns
_XL_BAND  = PatternFill("solid", fgColor="2F4A6D")    # fund name above its weights
_XL_TOTAL = PatternFill("solid", fgColor="F2F4F7")
_XL_BOLD  = Font(bold=True)
_XL_GREY  = "8A919C"
_XL_NOTE  = Font(color="6B7280", size=10)
_XL_PCT, _XL_NUM = "0.00%", "0.000"


def _xl_shown(cell) -> str:
    """The text Excel shows for a cell (enough to size the column)."""
    v, f = cell.value, cell.number_format
    if v is None:
        return ""
    if isinstance(v, datetime):
        return "0000/00/00 00:00"
    if isinstance(v, date):
        return "0000/00/00"
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            return ""
        if "%" in f:
            return f"{v * 100:.2f}%"
        if f == _XL_NUM:
            return f"{v:.3f}"
        return str(v)
    return str(v)


def _xl_fit(ws, skip: set) -> None:
    """Column widths from the longest text in each column (full-width characters count
    about two), so nobody has to widen them. Cells in `skip` spill over empty cells."""
    widths: dict[str, float] = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is None or c.coordinate in skip:
                continue
            w = sum(2.1 if unicodedata.east_asian_width(ch) in "WFA" else 1.1
                    for ch in _xl_shown(c))
            if c.font is not None and c.font.b:
                w *= 1.08
            widths[c.column_letter] = max(widths.get(c.column_letter, 0.0), w)
    for col, w in widths.items():
        ws.column_dimensions[col].width = min(255, max(8, round(w + 2.5, 1)))


def _xl_table(ws, r0: int, head: list[str], rows: list[list], fmts: list) -> int:
    """A bordered table from row r0 (header) on; returns the last row."""
    for j, h in enumerate(head, 1):
        c = ws.cell(r0, j, h)
        c.font, c.fill, c.border = _XL_BOLD, _XL_HEAD, _XL_BOX
        c.alignment = Alignment(horizontal="center")
    for i, row in enumerate(rows, 1):
        for j, v in enumerate(row, 1):
            if isinstance(v, float) and not math.isfinite(v):
                v = None
            c = ws.cell(r0 + i, j, v)
            c.border = _XL_BOX
            if fmts[j - 1]:
                c.number_format = fmts[j - 1]
    return r0 + len(rows)


def _xl_months(L: dict, idx) -> str:
    """"2021/12〜2026/12（61か月）" for a monthly index ("" when empty)."""
    if idx is None or len(idx) == 0:
        return ""
    a, b = pd.Timestamp(min(idx)), pd.Timestamp(max(idx))
    return L["xl_months"].format(start=f"{a.year}/{a.month:02d}", end=f"{b.year}/{b.month:02d}",
                                 n=len(idx))


def _xl_fund_notes(result: AnalysisResult, fr, L: dict, names: dict,
                   code=lambda s: s) -> list[tuple[str, str, str]]:
    """(code, name, text) rows for the 注意 list under a fund's weights: what the page
    says in its notes, so that the file alone tells the whole story."""
    out = [(code(s), names.get(s, ""), L["xl_note_missing"]) for s in fr.missing_symbols]
    out += [(code(s), names.get(s, ""), L["xl_note_zero"])
            for s in fr.fund_tickers if fr.weights.get(s, 0.0) <= 0]
    fixed = getattr(fr, "fixed_weights", False)
    months, period = fr.data_months or {}, fr.period_months
    if not fixed and months and period:   # same rule as the data-period note on the page
        short = sorted((t for t, n in months.items() if n < period), key=lambda t: months[t])
        if not fr.risk_zero_filled:
            short = ([t for t in short if months[t] <= period - 3]
                     if period - fr.risk_months >= 3 else [])
        out += [(code(t), names.get(t, ""), L["xl_note_short"].format(n=months[t], p=period))
                for t in short]
    if fr.reweighted:
        out.append(("", "", L["xl_note_reweighted"]))
    if not fixed and fr.risk_zero_filled:
        out.append(("", "", L["xl_note_zero_filled"]))
    n = len(fr.fund_tickers)
    if not fixed and n and result.min_weight > 1 / n + 1e-9:
        out.append(("", "", L["xl_note_equal"]))
    return out


def _xl_code(sym: str, country: str) -> str:
    """"6504" for a Japanese stock on any Japanese exchange (6504.T, 9942.F), like the
    report form; other stocks keep their symbol (AAPL, 0700.HK), whose suffix tells the market."""
    return sym.rsplit(".", 1)[0] if country == "JP" else sym


def _xl_print(ws) -> None:
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def build_analysis_xlsx(result: AnalysisResult, L: dict) -> bytes:
    """Build analysis_results.xlsx and return bytes: 入力シート (settings and stocks),
    結果シート (one line per fund, then each fund's weights and notes) and
    パフォーマンス比較サマリー (the results table)."""
    wb = openpyxl.Workbook()
    names_of = [dict(zip(fr.confirmed_df["symbol"], fr.confirmed_df.get("name", fr.confirmed_df["symbol"])))
                for fr in result.funds]
    names_of = [{k: ("" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v))
                 for k, v in d.items()} for d in names_of]
    country_of = [dict(zip(fr.confirmed_df["symbol"], fr.confirmed_df["country"]))
                  if "country" in fr.confirmed_df else {} for fr in result.funds]
    codes_of = [lambda s, c=c: _xl_code(s, c.get(s, "")) for c in country_of]

    # ── 入力シート ────────────────────────────────────────────────────
    ws = wb.active
    ws.title = L["sheet_input"]
    start, end = date.fromisoformat(result.start_date[:10]), date.fromisoformat(result.end_date[:10])
    for i, (k, v, f) in enumerate(((L["label_start_date"], start, "yyyy/mm/dd"),
                                   (L["label_end_date"], end, "yyyy/mm/dd"),
                                   (L["label_risk_free_rate"], float(result.risk_free_rate), _XL_PCT),
                                   (L["label_min_weight"], float(result.min_weight), _XL_PCT)), 1):
        a = ws.cell(i, 1, k)
        a.font, a.fill, a.border = _XL_BOLD, _XL_HEAD, _XL_BOX
        b = ws.cell(i, 2, v)
        b.number_format, b.border, b.alignment = f, _XL_BOX, Alignment(horizontal="right")
    any_fixed = any(fr.input_weights for fr in result.funds)
    head = [L["xl_fund"], L["col_code"], L["xl_name"]] + ([L["xl_input_weight"]] if any_fixed else [])
    rows, firsts = [], []
    for fr, names, code in zip(result.funds, names_of, codes_of):
        firsts.append(len(rows))
        for sym in fr.confirmed_df["symbol"].dropna().unique():
            row = [fr.fund_name, code(sym), names.get(sym, "")]
            if any_fixed:
                row.append(float(fr.input_weights[sym]) if sym in fr.input_weights else None)
            rows.append(row)
    r0 = 6
    _xl_table(ws, r0, head, rows, [None, None, None, _XL_PCT])
    for k in firsts[1:]:   # a darker line where the next fund starts
        for j in range(1, len(head) + 1):
            ws.cell(r0 + 1 + k, j).border = Border(left=_XL_LINE, right=_XL_LINE, bottom=_XL_LINE,
                                                   top=Side(style="medium", color="2F4A6D"))
    ws.freeze_panes = ws.cell(r0 + 1, 1)
    _xl_fit(ws, set())
    _xl_print(ws)

    # ── 結果シート ────────────────────────────────────────────────────
    ws = wb.create_sheet(L["sheet_result"])
    skip: set[str] = set()
    ws.cell(1, 1, L["xl_period"]).font = _XL_BOLD
    ws.cell(1, 2, f"{start:%Y/%m/%d}〜{end:%Y/%m/%d}")
    ws.cell(2, 1, L["excel_calc_date"]).font = _XL_BOLD
    c = ws.cell(2, 2, datetime.strptime(result.timestamp[:19], "%Y-%m-%d %H:%M:%S"))
    c.number_format, c.alignment = "yyyy/mm/dd hh:mm", Alignment(horizontal="left")

    def _opt_label(fr) -> str:
        if getattr(fr, "fixed_weights", False):
            return L["excel_opt_fixed"]
        return L[{"min_vol": "excel_opt_min_vol", "rfr_zero": "excel_opt_tangent_rfr0"}
                 .get(getattr(fr, "opt_kind", "tangent"), "excel_opt_tangent")]

    def _window(fr) -> str:
        """first〜last month of the returns used for the weights, and how many months"""
        a, b = getattr(fr, "risk_window", ("", ""))
        if not a:
            return ""
        return L["xl_months"].format(start=a[:7].replace("-", "/"), end=b[:7].replace("-", "/"),
                                     n=fr.risk_months)

    counts = [sum(1 for w in fr.weights.values() if w > 0) for fr in result.funds]
    r = _xl_table(ws, 4,
                  [L["xl_fund"], L["excel_opt_type"], L["xl_count"], L["xl_window"],
                   L["excel_exp_return"], L["excel_ann_risk"], L["excel_sharpe"]],
                  [[fr.fund_name, _opt_label(fr), L["xl_n_assets"].format(n=n), _window(fr),
                    float(fr.expected_return), float(fr.volatility), float(fr.sharpe)]
                   for fr, n in zip(result.funds, counts)],
                  [None, None, None, None, _XL_PCT, _XL_PCT, _XL_NUM])
    for j in (5, 6, 7):   # estimates: kept, but greyed out so that nobody takes them for results
        h = ws.cell(4, j)
        h.font, h.fill = Font(bold=True, color=_XL_GREY), _XL_SOFT
        for i in range(len(result.funds)):
            ws.cell(5 + i, j).font = Font(color=_XL_GREY)
    for i, n in enumerate(counts):
        c = ws.cell(5 + i, 3)
        c.alignment = Alignment(horizontal="right")
        if not 10 <= n <= 20:
            c.font = Font(bold=True, color="C00000")
    r += 1
    ws.cell(r, 1, L["xl_note_estimate"]).font = _XL_NOTE
    skip.add(ws.cell(r, 1).coordinate)

    for fr, names, code, n in zip(result.funds, names_of, codes_of, counts):
        r += 2
        for j in (1, 2, 3):
            ws.cell(r, j).fill = _XL_BAND
        c = ws.cell(r, 1, fr.fund_name)
        c.font = Font(bold=True, color="FFFFFF", size=12)
        skip.add(c.coordinate)
        wr = getattr(fr, "weights_rounded", None) or {}
        r = _xl_table(ws, r + 1, [L["col_code"], L["xl_name"], L["xl_weight"]],
                      [[code(sym), names.get(sym, ""), round(p / 100, 6)] for sym, p in wr.items()],
                      [None, None, _XL_PCT])
        r += 1
        total = float(fr.weights_df.iloc[-1, 1]) / 100 if len(fr.weights_df) else 0.0
        for j, v in enumerate((L["col_total"], L["xl_n_assets"].format(n=n), round(total, 6)), 1):
            c = ws.cell(r, j, v)
            c.font, c.fill, c.border = _XL_BOLD, _XL_TOTAL, _XL_BOX
        ws.cell(r, 2).alignment = Alignment(horizontal="right")
        ws.cell(r, 3).number_format = _XL_PCT
        if not 10 <= n <= 20:
            ws.cell(r, 2).font = Font(bold=True, color="C00000")
        notes = _xl_fund_notes(result, fr, L, names, code)
        if notes:
            r += 2
            ws.cell(r, 1, L["xl_notes"]).font = Font(bold=True, color="6B7280", size=10)
            for code, name, text in notes:
                r += 1
                for j, v in enumerate((code or None, name or None, text), 1):
                    ws.cell(r, j, v).font = _XL_NOTE
                skip.add(ws.cell(r, 3).coordinate)
    _xl_fit(ws, skip)
    _xl_print(ws)

    # ── パフォーマンス比較サマリー ────────────────────────────────────────
    ws = wb.create_sheet(L["excel_perf_title"])
    comp = result.comparison_df
    # rows: the funds first, then the indices (the order the table is built in)
    series = [fr.portfolio_returns for fr in result.funds] + \
             [result.bench_returns[s].dropna() for s in result.bench_tickers]
    pct = {L.get(k) for k in ("col_ann_return", "col_ann_risk", "col_cum_return", "col_var", "col_cvar")}
    num = {L.get(k) for k in ("col_sharpe", "col_beta", "col_ir")}
    cols = comp.columns.tolist()
    fmts = [_XL_PCT if col in pct else _XL_NUM if col in num else None for col in cols] + [None]
    rows = []
    for i, (_, row) in enumerate(comp.iterrows()):
        vals = [None if (isinstance(v, float) and not math.isfinite(v)) else
                (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                for v in row.tolist()]
        s = series[i] if i < len(series) else None
        rows.append(vals + [_xl_months(L, s.index) if s is not None else ""])
    r = _xl_table(ws, 1, cols + [L["xl_window"]], rows, fmts)
    for k, key in enumerate(("xl_note_perf1", "xl_note_perf2"), 2):
        c = ws.cell(r + k, 1, L[key])
        c.font = _XL_NOTE
    ws.freeze_panes = "B2"
    _xl_fit(ws, {ws.cell(r + 2, 1).coordinate, ws.cell(r + 3, 1).coordinate})
    _xl_print(ws)

    _no_formulas(wb)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


def build_resolved_xlsx(result: AnalysisResult) -> bytes:
    """Build resolved_symbols.xlsx and return bytes.
    Accepts AnalysisResult (multi-fund) or a plain DataFrame (legacy).
    """
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        if hasattr(result, "funds"):
            sheets = _sheet_names(result) if len(result.funds) > 1 else ["resolved_symbols"]
            for fr, sheet in zip(result.funds, sheets):
                fr.confirmed_df.to_excel(writer, sheet_name=sheet, index=False)
        else:
            # Legacy: result is a DataFrame
            result.to_excel(writer, sheet_name="resolved_symbols", index=False)
        _no_formulas(writer.book)
    buf.seek(0)
    return buf.read()


def build_output_json(result: AnalysisResult, L: dict) -> bytes:
    """Build output.json and return bytes."""
    funds_data = []
    for fr in result.funds:
        funds_data.append({
            "fund_name":       fr.fund_name,
            "expected_return": round(fr.expected_return * 100, 4),
            "volatility":      round(fr.volatility * 100, 4),
            "sharpe":          round(fr.sharpe, 4),
            "weights": {
                sym: round(w, 6)
                for sym, w in fr.weights.items() if w > 0
            },
            "weights_table": {
                "header": fr.weights_df.columns.tolist(),
                "data":   fr.weights_df.values.tolist(),
            },
        })

    payload = {
        "timestamp":        result.timestamp,
        "portfolio_name":   result.portfolio_name,
        "start_date":       result.start_date,
        "end_date":         result.end_date,
        "funds":            funds_data,
        # Legacy single-fund fields (first fund)
        "expected_return":  funds_data[0]["expected_return"] if funds_data else 0,
        "volatility":       funds_data[0]["volatility"] if funds_data else 0,
        "sharpe":           funds_data[0]["sharpe"] if funds_data else 0,
        "weights":          funds_data[0]["weights"] if funds_data else {},
        "results_table":    funds_data[0]["weights_table"] if funds_data else {},
        "comparison_summary": {
            "header": result.comparison_df.columns.tolist(),
            "data":   result.comparison_df.values.tolist(),
        },
    }
    return json.dumps(_no_nan(payload), ensure_ascii=False, indent=4,
                      allow_nan=False).encode("utf-8")


def _no_nan(x):
    """NaN / inf → None (null): standard JSON has no NaN, and other readers
    (JavaScript, AI tools) reject it."""
    if isinstance(x, dict):
        return {k: _no_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_no_nan(v) for v in x]
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def build_zip(
    xlsx_bytes:     bytes,
    resolved_bytes: bytes,
    json_bytes:     bytes,
    chart_bytes:    dict[str, bytes],   # filename → bytes
) -> bytes:
    """Pack all download files into a single ZIP and return bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("analysis_results.xlsx",  xlsx_bytes)
        zf.writestr("resolved_symbols.xlsx",  resolved_bytes)
        zf.writestr("output.json",            json_bytes)
        for fname, data in chart_bytes.items():
            zf.writestr(fname, data)
    buf.seek(0)
    return buf.read()
