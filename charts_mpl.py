"""
charts_mpl.py — Matplotlib chart builders.
Each function returns PNG bytes (io.BytesIO content) for st.download_button.
Supports multiple funds via result.funds list.
"""

from __future__ import annotations

import io

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
from matplotlib.figure import Figure
from matplotlib.ticker import FixedLocator
import matplotlib_fontja  # noqa: F401 — enables Japanese fonts

import numpy as np
import pandas as pd

from analysis import AnalysisResult, frontier_points
from charts_altair import _FUND_COLORS

FIG_W, FIG_H  = 12, 6
DPI           = 120
GRID_ALPHA    = 0.35
BAR_ALPHA     = 0.85
_PF_COLOR     = "#2563EB"
_BENCH_COLOR  = "#9CA3AF"
_SHORT_COLOR  = "#F59E0B"
_MDD_COLOR    = "#EF4444"
_OPT_COLOR    = "#EAB308"
_OPT_EDGE     = "#A16207"   # darker edge of the optimal square
_FIXED_COLOR  = "#1F2937"   # charcoal — user-specified weights (◆, white edge)

# Per-benchmark defaults (cycling)
_BENCH_COLORS_M = ["#E67E22", "#16A085", "#8E44AD", "#E74C3C", "#2C3E50"]
_DEFAULT_BENCH_STYLES = ["dashed", "dotted", "dashdot", "solid", "dashed"]

STYLE_TO_LS = {
    "solid": "-", "dashed": "--", "dotted": ":", "dashdot": "-.",
}

def _resolve_multi(n_funds: int, n_bench: int, custom: dict | None = None):
    """Return (fund_colors, fund_ls, bench_colors, bench_ls)."""
    c = custom or {}
    fc_list = c.get("fund_colors", _FUND_COLORS)
    fs_list = c.get("fund_styles", ["solid"] * n_funds)
    fund_colors = [fc_list[i % len(fc_list)] for i in range(n_funds)]
    fund_ls = [STYLE_TO_LS.get(fs_list[i % len(fs_list)], "-") for i in range(n_funds)]
    bl = c.get("benchmarks", _BENCH_COLORS_M)
    bs = c.get("bench_styles", _DEFAULT_BENCH_STYLES)
    bench_colors = [bl[i % len(bl)] for i in range(n_bench)]
    bench_ls = [STYLE_TO_LS.get(bs[i % len(bs)], "--") for i in range(n_bench)]
    return fund_colors, fund_ls, bench_colors, bench_ls

def _resolve(n_bench: int, custom: dict | None = None):
    """Legacy: Return (pf_color, bench_colors, pf_ls, bench_ls)."""
    c = custom or {}
    pf_c = c.get("portfolio", _PF_COLOR)
    bl   = c.get("benchmarks", _BENCH_COLORS_M)
    pf_s = STYLE_TO_LS.get(c.get("portfolio_style", "solid"), "-")
    bs   = c.get("bench_styles", _DEFAULT_BENCH_STYLES)
    return (
        pf_c,
        [bl[i % len(bl)] for i in range(n_bench)],
        pf_s,
        [STYLE_TO_LS.get(bs[i % len(bs)], "--") for i in range(n_bench)],
    )


def _new_figure(width: float, height: float):
    """A figure of its own and its axes. Not made with pyplot: everybody on the server shares
    pyplot's figures, and Streamlit closes all of them whenever anybody's page run ends, even
    one that is being drawn at that moment (its size and labels come out wrong)."""
    fig = Figure(figsize=(width, height))
    return fig, fig.subplots()


def _keep_ticks(axis) -> None:
    """Work out the ticks once, not again at every step of the drawing. Only for an axis whose
    range and length do not change any more."""
    axis.set_major_locator(FixedLocator(axis.get_majorticklocs()))


def _to_bytes(fig: Figure) -> bytes:
    for ax in fig.axes:
        _keep_ticks(ax.xaxis)
        _keep_ticks(ax.yaxis)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=DPI)
    buf.seek(0)
    return buf.read()


# ── 1. Cumulative return bar ──────────────────────────────────────────────────

def mpl_cum_bar(result: AnalysisResult, L: dict, custom: dict | None = None,
                show_bench: bool = True) -> bytes:
    df = result.comparison_df[[L["col_portfolio"], L["col_cum_return"]]].copy()
    if not show_bench:
        df = df.head(len(result.funds))   # the table lists the funds first, then the indices
    df[L["col_cum_return"]] = (
        df[L["col_cum_return"]].astype(str)
        .str.replace("%", "", regex=False).astype(float)
        * 100   # stored as a fraction (1.12 = 112%)
    )
    df = df.sort_values(L["col_cum_return"], ascending=False)

    labels_list = df[L["col_portfolio"]].tolist()
    values = df[L["col_cum_return"]].tolist()

    n_funds = len(result.funds)
    n_bench = len(result.bench_tickers)
    fc, fls, bc, bls = _resolve_multi(n_funds, n_bench, custom)

    fund_names = [fr.fund_name for fr in result.funds]
    bench_names = [result.benchmark_labels[s] for s in result.bench_tickers]
    _cmap = {}
    for i, fn in enumerate(fund_names):
        _cmap[fn] = fc[i]
    for i, bn in enumerate(bench_names):
        _cmap[bn] = bc[i]
    colors = [_cmap.get(lb, _BENCH_COLOR) for lb in labels_list]

    fig, ax = _new_figure(FIG_W, FIG_H)
    bars = ax.bar(range(len(labels_list)), values, color=colors, alpha=BAR_ALPHA)
    ax.set_title(L["cum_bar_title" if show_bench else "section_cum_bar"], fontsize=14)
    ax.set_ylabel(L["cum_bar_ylabel"], fontsize=11)
    ax.set_xticks(range(len(labels_list)))
    ax.set_xticklabels(labels_list, rotation=30, ha="right", fontsize=10)
    ax.grid(axis="y", linestyle="--", alpha=GRID_ALPHA)
    for rect, val in zip(bars, values):
        ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height(),
                f"{val:.2f}%", ha="center", va="bottom", fontsize=9)
    fig.tight_layout()
    return _to_bytes(fig)


# ── 2. Efficient frontier ─────────────────────────────────────────────────────

_MARKER_S = 36   # one marker size for every point and legend symbol (matplotlib's default dot size)


def mpl_efficient_frontier(result: AnalysisResult, L: dict, fund_idx: int = 0,
                           show_assets: bool = True) -> bytes:
    fr = result.funds[fund_idx] if fund_idx < len(result.funds) else None
    if fr is None:
        fig, ax = _new_figure(10, 6)
        fig.tight_layout()
        return _to_bytes(fig)

    mu  = fr.mu
    S   = fr.S
    rfr = result.risk_free_rate

    fig, ax = _new_figure(10, 6)   # 縦横比 3:5

    # Frontier curve
    vols, rets = frontier_points(fr)
    if vols:
        ax.plot(vols, rets, linestyle="--", color="gray", label=L["chart_frontier_curve"])

    # Optimum: for a fund with user-specified weights, that of the same assets
    fixed = getattr(fr, "fixed_weights", False)
    o_vol, o_ret, o_sh = ((fr.opt_volatility, fr.opt_return, fr.opt_sharpe) if fixed
                          else (fr.volatility, fr.expected_return, fr.sharpe))

    # CML
    if vols:
        cml_x = np.linspace(0, max(vols) * 1.1, 50)
        cml_y = rfr * 100 + o_sh * cml_x
        ax.plot(cml_x, cml_y, label=L["chart_cml"], color=_PF_COLOR)

    # Long-term assets
    long_tickers = ([t for t in fr.fund_tickers if t not in fr.short_term_tickers]
                    if show_assets else [])
    if long_tickers:
        vv = [float(np.sqrt(S.loc[t, t])) * 100 for t in long_tickers]
        rr = [float(mu[t]) * 100 for t in long_tickers]
        # no per-asset name labels: with many assets they clutter the PNG
        ax.scatter(vv, rr, s=_MARKER_S, label=L["chart_asset"], zorder=5)

    # Shape = short-term (triangle) or not (circle); color = high MDD (red) or not.
    # A short-term asset that is also high-MDD is a red triangle, so neither hides the other.
    def _pts(tickers):
        tickers = [t for t in tickers if t in S.index and t in mu.index]
        return ([float(np.sqrt(S.loc[t, t])) * 100 for t in tickers],
                [float(mu[t]) * 100 for t in tickers])

    short_set = set(fr.short_term_tickers or [])
    mdd_set   = set(fr.knockout_tickers or [])
    if not show_assets:
        short_set = mdd_set = set()
    for tickers, kw, label, z in (
        ([t for t in fr.short_term_tickers if t not in mdd_set] if show_assets else [],
         dict(color=_SHORT_COLOR, marker="^"), L["chart_short_term"], 6),
        ([t for t in fr.knockout_tickers if t not in short_set] if show_assets else [],
         dict(color=_MDD_COLOR), L["chart_high_mdd"], 7),
        ([t for t in fr.short_term_tickers if t in mdd_set] if show_assets else [],
         dict(color=_MDD_COLOR, marker="^"), L["chart_short_high_mdd"], 7),
    ):
        vv, rr = _pts(tickers)
        if vv:
            ax.scatter(vv, rr, s=_MARKER_S, label=label, zorder=z, **kw)

    # Optimal point: yellow square (all markers share _MARKER_S, in the legend too)
    ax.scatter(o_vol * 100, o_ret * 100,
               marker="s", s=_MARKER_S, color=_OPT_COLOR, edgecolors=_OPT_EDGE, linewidths=1.0,
               zorder=8, label=L["chart_optimal"])
    if fixed:
        ax.scatter(fr.volatility * 100, fr.expected_return * 100,
                   marker="D", s=_MARKER_S, color=_FIXED_COLOR, edgecolors="white", linewidths=1.0,
                   zorder=9, label=L["chart_fixed_pf"])

    _title = L["ef_title"]
    if len(result.funds) > 1:
        _title += f" — {fr.fund_name}"
    ax.set_title(_title, fontsize=14)
    ax.set_xlabel(L["ef_xlabel"], fontsize=11)
    ax.set_ylabel(L["ef_ylabel"], fontsize=11)
    ax.legend(fontsize=9)
    ax.grid(True, alpha=GRID_ALPHA)
    ax.set_xlim(left=0)   # volatility is never negative; the web chart starts at 0 too
    fig.tight_layout()
    return _to_bytes(fig)


# ── 3. Cumulative return line ─────────────────────────────────────────────────

def _date_labels(ax: matplotlib.axes.Axes) -> None:
    """Year/month labels up to 6 years, years only beyond: at most 14 labels, so they never overlap."""
    start, end = ax.get_xlim()
    months = round((end - start) / 30.4375)   # 60 for 5 years
    for limit, step in ((13, 1), (37, 3), (73, 6)):
        if months <= limit:
            ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=range(1, 13, step)))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y/%m"))
            return
    ax.xaxis.set_major_locator(mdates.YearLocator(-(-(months - 1) // 144)))   # +1 year per 12 years
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))


def mpl_cum_line(result: AnalysisResult, L: dict, custom: dict | None = None,
                 show_bench: bool = True) -> bytes:
    n_funds = len(result.funds)
    bench_tickers = result.bench_tickers if show_bench else []
    n_bench = len(bench_tickers)
    fc, fls, bc, bls = _resolve_multi(n_funds, n_bench, custom)

    fig, ax = _new_figure(FIG_W, FIG_H)

    # All funds
    for fi, fr in enumerate(result.funds):
        pf_cum = (1 + fr.portfolio_returns).cumprod() - 1
        zero   = pd.Series([0.0], index=[pf_cum.index[0] - pd.DateOffset(months=1)])
        pf_cum = pd.concat([zero, pf_cum])
        ax.plot(pf_cum.index, pf_cum * 100,
                label=fr.fund_name, color=fc[fi], linewidth=2.5, linestyle=fls[fi])

    # Benchmarks
    for i, sym in enumerate(bench_tickers):
        label   = result.benchmark_labels[sym]
        bseries = result.bench_returns[sym].dropna()
        if bseries.empty:
            continue
        cum     = (1 + bseries).cumprod() - 1
        zero    = pd.Series([0.0], index=[cum.index[0] - pd.DateOffset(months=1)])
        cum     = pd.concat([zero, cum])
        ax.plot(cum.index, cum * 100,
                label=label, color=bc[i], linewidth=1.5, linestyle=bls[i])

    ax.margins(x=0)   # the lines touch the left and right edges, as in the web chart
    _date_labels(ax)
    _keep_ticks(ax.xaxis)
    ax.set_title(L["cum_line_title"], fontsize=14)
    ax.set_xlabel(L["chart_date"], fontsize=11)
    ax.set_ylabel(L["chart_cum_ret"], fontsize=11)
    ax.legend(fontsize=9)
    ax.grid(True, alpha=GRID_ALPHA)
    fig.tight_layout()
    return _to_bytes(fig)
