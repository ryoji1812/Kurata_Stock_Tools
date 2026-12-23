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
from copy import copy
from datetime import date, datetime

import numpy as np
import openpyxl
import pandas as pd
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from analysis import AnalysisResult, _perf_stats, _sharpe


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


def frontier_png_names(result: AnalysisResult) -> list[str]:
    """File name of each fund's efficient frontier PNG."""
    if len(result.funds) == 1:
        return ["efficient_frontier.png"]
    stems = _safe_names([fr.fund_name for fr in result.funds], r'[\\/:*?"<>|\x00-\x1f]', 50)
    return [f"efficient_frontier_{s}.png" for s in stems]


def _no_formulas(ws, last_row: int | None = None) -> None:
    """The files hold no formula of their own, so a text that starts with "=" is a name that
    somebody typed: keep it as text (openpyxl would make a formula that Excel runs)."""
    for row in ws.iter_rows(max_row=last_row):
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
            if c.font.b:
                w *= 1.08
            widths[c.column_letter] = max(widths.get(c.column_letter, 0.0), w)
    for col, w in widths.items():
        ws.column_dimensions[col].width = min(255, max(8, round(w + 2.5, 1)))


def _same_style(cell, model) -> None:
    """Give a cell the look of another cell of the same file. Setting the border, font, ... of
    every cell one by one takes most of the time in a table of some thousand cells."""
    try:
        cell._style = copy(model._style)
    except AttributeError:   # openpyxl without this inner attribute: the slow way, same result
        for k in ("font", "fill", "border", "alignment", "number_format"):
            setattr(cell, k, copy(getattr(model, k)))


def _xl_table(ws, r0: int, head: list[str], rows: list[list], fmts: list,
              grey_from: int | None = None) -> int:
    """A bordered table from row r0 (header) on; returns the last row. The rows from number
    `grey_from` on (0 = the first below the header) are in grey letters."""
    first = None
    for j, h in enumerate(head, 1):
        c = ws.cell(r0, j, h)
        if first is None:
            c.font, c.fill, c.border = _XL_BOLD, _XL_HEAD, _XL_BOX
            c.alignment = Alignment(horizontal="center")
            first = c
        else:
            _same_style(c, first)
    models = {}   # (number format, grey or not) → the first cell that looks like this
    for i, row in enumerate(rows):
        grey = grey_from is not None and i >= grey_from
        for j, v in enumerate(row, 1):
            if isinstance(v, float) and not math.isfinite(v):
                v = None
            c = ws.cell(r0 + 1 + i, j, v)
            fmt = fmts[j - 1]
            if (fmt, grey) in models:
                _same_style(c, models[fmt, grey])
                continue
            models[fmt, grey] = c
            c.border = _XL_BOX
            if fmt:
                c.number_format = fmt
            if grey:
                c.font = Font(color=_XL_GREY)
    return r0 + len(rows)


def _xl_more_rows(ws, r: int, rows: list[list]) -> int:
    """Add rows below row r (the last one) that look like it; returns the new last row."""
    models = ws[r]
    for row in rows:
        cells = [Cell(ws, value=v) for v in row]
        for cell, model in zip(cells, models):
            _same_style(cell, model)
        ws.append(cells)
    return r + len(rows)


def _xl_months(L: dict, idx) -> str:
    """"2021/12〜2026/12（61か月）" for a monthly index ("" when empty)."""
    if idx is None or len(idx) == 0:
        return ""
    a, b = idx.min(), idx.max()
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


def _names_and_codes(result: AnalysisResult) -> tuple[list[dict], list]:
    """For each fund: {symbol: name}, and the function that gives a symbol's code to show
    (read once per result, for all the files)."""
    if not hasattr(result, "_names_codes"):
        names_of = [{k: ("" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v))
                     for k, v in zip(fr.confirmed_df["symbol"],
                                     fr.confirmed_df.get("name", fr.confirmed_df["symbol"]))}
                    for fr in result.funds]
        country_of = [dict(zip(fr.confirmed_df["symbol"], fr.confirmed_df["country"]))
                      if "country" in fr.confirmed_df else {} for fr in result.funds]
        result._names_codes = names_of, [lambda s, c=c: _xl_code(s, c.get(s, "")) for c in country_of]
    return result._names_codes


def _opt_label(fr, L: dict) -> str:
    if getattr(fr, "fixed_weights", False):
        return L["excel_opt_fixed"]
    return L[{"min_vol": "excel_opt_min_vol", "rfr_zero": "excel_opt_tangent_rfr0"}
             .get(getattr(fr, "opt_kind", "tangent"), "excel_opt_tangent")]


def _window(fr, L: dict) -> str:
    """first〜last month of the returns used for the weights, and how many months"""
    a, b = getattr(fr, "risk_window", ("", ""))
    if not a:
        return ""
    return L["xl_months"].format(start=a[:7].replace("-", "/"), end=b[:7].replace("-", "/"),
                                 n=fr.risk_months)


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
    names_of, codes_of = _names_and_codes(result)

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

    counts = [sum(1 for w in fr.weights.values() if w > 0) for fr in result.funds]
    r = _xl_table(ws, 4,
                  [L["xl_fund"], L["excel_opt_type"], L["xl_count"], L["xl_window"],
                   L["excel_exp_return"], L["excel_ann_risk"], L["excel_sharpe"]],
                  [[fr.fund_name, _opt_label(fr, L), L["xl_n_assets"].format(n=n), _window(fr, L),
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

    for ws in wb.worksheets:
        _no_formulas(ws)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


# ── Each stock's performance and the monthly values: for the second Excel file and the JSON ──
def _series_stats(r: pd.Series | np.ndarray, rfr: float) -> list:
    """[cumulative return, yearly return, yearly risk, Sharpe ratio] of monthly returns,
    calculated like the performance table on the page"""
    if len(r) == 0:
        return [None] * 4
    ret, vol, cum = _perf_stats(r if len(r) > 1 else pd.Series(r))   # one month has no risk (NaN)
    return [cum, ret, vol, _sharpe(ret, vol, rfr)]


def _details(result: AnalysisResult) -> tuple[list[dict], list, dict[str, list]]:
    """Calculated once per result, for both files:
    - for each fund {symbol: (its statistics, its months)}; the invested stocks first, then those with 0%
    - the months, and {name: value at the end of each of these months, None without data} of every
      fund, index and stock (each stock once). The month before the first return is 100."""
    if not hasattr(result, "_stock_details"):
        spans = {}   # the months with data; most stocks have the same ones, so they share one object

        def _data(x: np.ndarray, index: pd.Index) -> tuple[np.ndarray, pd.Index]:
            """Monthly returns without the empty months, and their months."""
            has = pd.notna(x)
            key = index.to_numpy()[has].tobytes()
            if key not in spans:
                spans[key] = index[has]
            return x[has], spans[key]

        table   = result.prices.pct_change()
        returns = {s: _data(x, table.index) for s, x in zip(table.columns, table.to_numpy().T)}
        names_of, codes_of = _names_and_codes(result)
        series = {fr.fund_name: _data(fr.portfolio_returns.to_numpy(), fr.portfolio_returns.index)
                  for fr in result.funds}
        series |= {result.benchmark_labels[s]: returns[s] for s in result.bench_tickers}
        stats, by_fund = {}, []
        for fr, names, code in zip(result.funds, names_of, codes_of):
            order = sorted(fr.fund_tickers, key=lambda s: s not in fr.weights_rounded)
            for s in order:
                series.setdefault(f"{code(s)} {names.get(s, '')}".strip(), returns[s])
                if s not in stats:
                    x, months = returns[s]
                    stats[s] = (_series_stats(x, result.risk_free_rate), months)
            by_fund.append({s: stats[s] for s in order})

        used  = {id(months): months for x, months in series.values() if len(x)}
        start = {k: months[0] - pd.DateOffset(months=1) for k, months in used.items()}
        axis  = sorted(set(start.values()).union(*used.values()))
        row   = {t: i for i, t in enumerate(axis)}
        rows  = {k: [row[start[k]]] + [row[t] for t in months] for k, months in used.items()}
        levels = {}
        for name, (x, months) in series.items():
            levels[name] = values = [None] * len(axis)
            if len(x):
                for i, v in zip(rows[id(months)], [100.0] + (100 * (1 + x).cumprod()).tolist()):
                    values[i] = v
        result._stock_details = (by_fund, axis, levels)
    return result._stock_details


def build_extra_xlsx(result: AnalysisResult, L: dict) -> bytes:
    """Build supplementary_data.xlsx and return bytes: the performance of each stock, and the
    monthly values of the funds, indices and stocks. The main results are in analysis_results.xlsx."""
    wb = openpyxl.Workbook()
    names_of, codes_of = _names_and_codes(result)
    stocks, months, levels = _details(result)
    heads = [L["col_cum_return"], L["col_ann_return"], L["col_ann_risk"], L["col_sharpe"], L["xl_window"]]
    fmts = [_XL_PCT, _XL_PCT, _XL_PCT, _XL_NUM, None]
    skip: set[str] = set()

    # ── 成績の内訳 ───────────────────────────────────────────────
    ws = wb.active
    ws.title = L["sup_sheet_stocks"]

    def _band(r: int, text: str) -> None:
        c = ws.cell(r, 1, text)
        c.fill, c.font = _XL_BAND, Font(bold=True, color="FFFFFF", size=12)
        for j in range(2, 9):
            _same_style(ws.cell(r, j), c)
        skip.add(c.coordinate)

    def _values(r: pd.Series) -> list:
        return _series_stats(r, result.risk_free_rate) + [_xl_months(L, r.index)]

    _band(1, L["sup_funds"])
    rows = [[fr.fund_name, None, None] + _values(fr.portfolio_returns) for fr in result.funds] + \
           [[result.benchmark_labels[s], None, None] + _values(result.bench_returns[s].dropna())
            for s in result.bench_tickers]
    for i in range(2, len(rows) + 3):   # the name takes the three columns that the stock tables need
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=3)   # (slow once there are borders)
        skip.add(f"A{i}")
    r = _xl_table(ws, 2, [L["col_portfolio"], None, None] + heads, rows, [None] * 3 + fmts)
    any_zero = False
    for fr, by_symbol, names, code in zip(result.funds, stocks, names_of, codes_of):
        wr = fr.weights_rounded
        r += 2
        _band(r, L["sup_fund_stocks"].format(fund=fr.fund_name))
        invested = sum(1 for s in by_symbol if s in wr)   # they come first
        any_zero = any_zero or invested < len(by_symbol)
        r = _xl_table(ws, r + 1, [L["col_code"], L["xl_name"], L["xl_weight"]] + heads,
                      [[code(s), names.get(s, ""), round(wr.get(s, 0.0) / 100, 6)]
                       + x + [_xl_months(L, idx)] for s, (x, idx) in by_symbol.items()],
                      [None, None, _XL_PCT] + fmts, grey_from=invested)
        r += 1
        c = ws.cell(r, 1, L["col_total"])
        c.font, c.fill, c.border = _XL_BOLD, _XL_TOTAL, _XL_BOX
        for j in range(2, 9):
            _same_style(ws.cell(r, j), c)
        c = ws.cell(r, 3, round(sum(wr.values()) / 100, 6))
        c.number_format = _XL_PCT
    r += 1
    for key in ("sup_note_actual", "sup_note_same") + (("sup_note_zero",) if any_zero else ()):
        r += 1
        c = ws.cell(r, 1, L[key])
        c.font = _XL_NOTE
        skip.add(c.coordinate)
    _xl_fit(ws, skip)
    _xl_print(ws)

    # ── 月ごとの推移 ───────────────────────────────────────────────
    ws = wb.create_sheet(L["sup_sheet_months"])
    n_main = len(result.funds) + len(result.bench_tickers)
    rows = [[t.date()] + [None if v is None else round(v, 2) for v in values]
            for t, *values in zip(months, *levels.values())]
    _xl_table(ws, 1, [L["sup_month"]] + list(levels), rows[:1], ["yyyy/mm"] + ["0.0"] * len(levels))
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for c in ws[1]:
        _same_style(c, ws["A1"])
        ws.column_dimensions[c.column_letter].width = 10 if c.column == 1 else 14
    ws.row_dimensions[1].height = 48
    ws.cell(2, 1).alignment = Alignment(horizontal="center")
    for j in range(2, n_main + 2):   # funds and indices stand out from the stocks
        ws.cell(2, j).font = _XL_BOLD
    r = _xl_more_rows(ws, 2, rows[1:])
    ws.freeze_panes = "B2"
    for k, key in enumerate(("sup_note_base", "sup_note_late", "sup_note_adjusted"), 2):
        ws.cell(r + k, 1, L[key]).font = _XL_NOTE
    _xl_print(ws)

    _no_formulas(wb.worksheets[0])
    _no_formulas(ws, last_row=1)   # below the names there are only dates and numbers
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_output_json(result: AnalysisResult, L: dict) -> bytes:
    """Build output.json and return bytes: what was entered, and everything on the page and in
    the two Excel files except the charts, under the names used there."""
    names_of, codes_of = _names_and_codes(result)
    stocks, months, levels = _details(result)
    month = [f"{t.year}/{t.month:02d}" for t in months]

    def _pc(name: str) -> str:
        return L["js_percent"].format(name=name)

    def _num(v, percent: bool):
        return None if v is None or not math.isfinite(v) else round(float(v) * 100, 2) if percent else round(float(v), 3)

    entered, weights, by_stock = [], [], []
    for fr, by_symbol, names, code in zip(result.funds, stocks, names_of, codes_of):
        given, wr = fr.input_weights, fr.weights_rounded
        rows = []
        for x in fr.confirmed_df.to_dict("records"):
            s = x["symbol"]
            row = {L["col_code"]: code(s), L["xl_name"]: names.get(s, ""),
                   L["col_exchange"]: x.get("exchange", ""), L["col_country"]: x.get("country", "")}
            if given:
                row[_pc(L["xl_input_weight"])] = _num(given.get(s), True)
            rows.append(row)
        entered.append({L["xl_fund"]: fr.fund_name,
                        L["js_mode"]: L["js_mode_given" if given else "js_mode_auto"],
                        L["js_stocks"]: rows})
        weights.append({
            L["xl_fund"]: fr.fund_name, L["excel_opt_type"]: _opt_label(fr, L),
            L["xl_count"]: len(wr), L["xl_window"]: _window(fr, L),
            L["xl_weight"]: [{L["col_code"]: code(s), L["xl_name"]: names.get(s, ""), _pc(L["xl_weight"]): p}
                             for s, p in wr.items()],
            L["js_estimate"]: {_pc(L["js_exp_return"]): _num(fr.expected_return, True),
                               _pc(L["col_ann_risk"]): _num(fr.volatility, True),
                               L["col_sharpe"]: _num(fr.sharpe, False)},
            L["xl_notes"]: [f"{f'{c} {n}'.strip()}{L['js_colon']}{t}" if c else t
                            for c, n, t in _xl_fund_notes(result, fr, L, names, code)]})
        rows = []
        for s, ((cum, ret, vol, sharpe), idx) in by_symbol.items():
            rows.append({L["col_code"]: code(s), L["xl_name"]: names.get(s, ""),
                         _pc(L["xl_weight"]): wr.get(s, 0.0),
                         _pc(L["col_cum_return"]): _num(cum, True), _pc(L["col_ann_return"]): _num(ret, True),
                         _pc(L["col_ann_risk"]): _num(vol, True), L["col_sharpe"]: _num(sharpe, False),
                         L["xl_window"]: _xl_months(L, idx)})
        by_stock.append({L["xl_fund"]: fr.fund_name, L["js_stocks"]: rows})

    # the table on the page; its rows are the funds, then the indices
    percent = {L[k] for k in ("col_ann_return", "col_ann_risk", "col_cum_return", "col_var", "col_cvar")}
    series = [fr.portfolio_returns for fr in result.funds] + \
             [result.bench_returns[s].dropna() for s in result.bench_tickers]
    table = [{(_pc(k) if k in percent else k): (v if isinstance(v, str) else _num(v, k in percent))
              for k, v in row.items()} | {L["xl_window"]: _xl_months(L, r.index)}
             for (_, row), r in zip(result.comparison_df.iterrows(), series)]

    output = {L["excel_calc_date"]: result.timestamp, L["xl_weight"]: weights,
              L["js_performance"]: table, L["js_by_stock"]: by_stock,
              L["js_months"]: {name: {t: round(v, 1) for t, v in zip(month, x) if v is not None}
                               for name, x in levels.items()}}
    if result.dropped_funds:
        output[L["js_dropped"]] = list(result.dropped_funds)
    payload = {
        L["js_input"]: {L["label_portfolio_name"]: result.portfolio_name,
                        L["label_start_date"]: result.start_date[:10], L["label_end_date"]: result.end_date[:10],
                        _pc(L["label_risk_free_rate"]): round(result.risk_free_rate * 100, 4),
                        _pc(L["label_min_weight"]): round(result.min_weight * 100, 4),
                        L["label_user_country"]: result.user_country, L["js_funds"]: entered},
        L["js_output"]: output,
    }
    try:
        text = _json_lines(payload)
    except ValueError:   # a value that is not a number
        text = _json_lines(_no_nan(payload))
    return text.encode("utf-8")


def _json_lines(x, depth: int = 0) -> str:
    """JSON text with one line for each stock, table row and monthly series: easy to read,
    and much smaller than one line for each value."""
    values = x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()
    nested = any(isinstance(v, (dict, list)) for v in values)
    if not values or (depth > 1 and isinstance(x, dict) and not nested):
        return json.dumps(x, ensure_ascii=False, allow_nan=False)
    if isinstance(x, dict):
        items = [f"{json.dumps(k, ensure_ascii=False)}: {_json_lines(v, depth + 1)}" for k, v in x.items()]
    else:
        items = [_json_lines(v, depth + 1) for v in x]
    pad, (a, b) = "  " * depth, ("{}" if isinstance(x, dict) else "[]")
    return a + "\n" + ",\n".join(f"{pad}  {i}" for i in items) + f"\n{pad}{b}"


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
    extra_bytes:    bytes,
    json_bytes:     bytes,
    chart_bytes:    dict[str, bytes],   # filename → bytes
) -> bytes:
    """Pack all download files into a single ZIP and return bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:   # Excel and PNG files are compressed already
        zf.writestr("analysis_results.xlsx",   xlsx_bytes)
        zf.writestr("supplementary_data.xlsx", extra_bytes)
        zf.writestr("output.json",             json_bytes, zipfile.ZIP_DEFLATED)
        for fname, data in chart_bytes.items():
            zf.writestr(fname, data)
    buf.seek(0)
    return buf.read()
