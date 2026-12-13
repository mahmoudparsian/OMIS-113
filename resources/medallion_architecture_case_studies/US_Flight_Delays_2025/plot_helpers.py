"""
plot_helpers.py: charts for the OLAP queries of medallion_star_schema_olap-v3.py.

Every OLAP cell does the SQL work in DuckDB (on the Gold star schema) and passes
the small result DataFrame to ONE function from this file. The notebook stays
about SQL; the matplotlib details live here.

Usage (inside a notebook cell):
    import plot_helpers as ph
    ph.bar(df, "day_name", "arr_del15_pct", title="Late Arrivals by Weekday")

Every function returns a matplotlib Figure. Put it last in a cell (or inside
mo.hstack / mo.vstack) and marimo draws it. Figures are built with
matplotlib.figure.Figure, not pyplot, so no figure is left open between runs.

One fixed, colorblind-checked color order for all charts (SERIES below).
"""

import decimal

import matplotlib
import matplotlib.colors
import matplotlib.lines
import matplotlib.patches
import matplotlib.ticker
from matplotlib.figure import Figure
import pandas as pd

# Show "$" as a plain dollar sign (no math formulas in labels).
matplotlib.rcParams["text.parse_math"] = False

# One fixed color order for categories (series 1, 2, 3, ...), never cycled.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100",
          "#e87ba4", "#008300", "#4a3aa7", "#e34948"]
GOOD = "#2a78d6"     # better than the benchmark (blue)
BAD = "#eb6834"      # worse than the benchmark (orange)
MUTED = "#8a8985"    # neutral marks (reference lines, connectors)
SEQUENTIAL = "Blues"  # one hue, light -> dark, for magnitudes (heatmaps)


# ─────────────────────────────────────────────
# Shared styling
# ─────────────────────────────────────────────
def _pandas(df):
    """Accept a pandas or polars DataFrame (mo.sql returns polars when polars is
    installed) and return pandas, with DECIMAL columns as floats: DuckDB's
    SUM() of integers is a DECIMAL in polars, which matplotlib can't plot."""
    if not isinstance(df, pd.DataFrame):
        df = pd.DataFrame(df.to_dict(as_series=False))   # polars, no pyarrow needed
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object and df[col].map(
                lambda v: v is None or isinstance(v, decimal.Decimal)).all():
            df[col] = df[col].astype(float)
    return df


def _new(figsize):
    fig = Figure(figsize=figsize, layout="constrained")
    return fig, fig.subplots()


def _lbl(given, fallback):
    """Use the given axis label; None means "use the column name", "" means no label."""
    return fallback if given is None else given


def _finish(ax, title, xlabel, ylabel, grid_axis="y"):
    ax.set_title(title, fontsize=12, fontweight="bold", loc="left")
    ax.set_xlabel(xlabel or "")
    ax.set_ylabel(ylabel or "")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    if grid_axis:
        ax.grid(axis=grid_axis, alpha=0.25)
        ax.set_axisbelow(True)


def _number(v, _=None):
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:g}"


def _thousands(ax, axis="y"):
    """1,250,000 instead of 1.25e6; small values (e.g. 0.35%) keep their decimals."""
    fmt = matplotlib.ticker.FuncFormatter(_number)
    (ax.yaxis if axis == "y" else ax.xaxis).set_major_formatter(fmt)


def _group_colors(groups):
    """Fixed color per group, in order of first appearance (never by rank)."""
    order = list(dict.fromkeys(groups))
    return {g: SERIES[i % len(SERIES)] for i, g in enumerate(order)}


# ─────────────────────────────────────────────
# Bars
# ─────────────────────────────────────────────
def bar(df, x, y, title="", xlabel=None, ylabel=None, color=SERIES[0],
        rotation=0, figsize=(7, 3.6)):
    """Vertical bars in the DataFrame's row order (sort in SQL)."""
    df = _pandas(df)
    fig, ax = _new(figsize)
    ax.bar(df[x].astype(str), df[y], color=color, width=0.7)
    ax.tick_params(axis="x", rotation=rotation)
    _thousands(ax)
    _finish(ax, title, _lbl(xlabel, x), _lbl(ylabel, y))
    return fig


def hbar(df, label, value, title="", xlabel=None, ylabel=None, color=SERIES[0],
         figsize=(7, 4.2)):
    """Horizontal bars; the first row of df is drawn at the top."""
    df = _pandas(df)
    fig, ax = _new(figsize)
    ax.barh(df[label].astype(str), df[value], color=color, height=0.7)
    ax.invert_yaxis()
    _thousands(ax, "x")
    _finish(ax, title, _lbl(xlabel, value), _lbl(ylabel, label), grid_axis="x")
    return fig


def hbar_by_group(df, label, value, group, title="", xlabel=None, ylabel=None,
                  figsize=(8.5, 4.6)):
    """Horizontal bars colored by a group column (e.g. region), with a legend.

    The first row of df is drawn at the top; sort in SQL.
    """
    df = _pandas(df)
    fig, ax = _new(figsize)
    colors = _group_colors(df[group])
    names = df[label].astype(str)
    ax.barh(range(len(df)), df[value], color=[colors[g] for g in df[group]],
            height=0.7)
    ax.set_yticks(range(len(df)), names)
    ax.invert_yaxis()
    handles = [matplotlib.patches.Patch(color=c, label=str(g)) for g, c in colors.items()]
    ax.legend(handles=handles, frameon=False, fontsize=8, loc="upper left",
              bbox_to_anchor=(1, 1))
    _thousands(ax, "x")
    _finish(ax, title, _lbl(xlabel, value), _lbl(ylabel, label), grid_axis="x")
    return fig


def rollup_hbar(df, group, label, value, subtotal_label, total_group,
                title="", xlabel=None, ylabel="", figsize=(8, 5.2)):
    """Chart of a 2-level ROLLUP result (group -> label -> grand total).

    Detail rows become bars colored by their group; each group's subtotal goes
    into the legend; the grand total is a dashed reference line.
    subtotal_label: the label column's text on subtotal rows.
    total_group:    the group column's text on the grand-total row.
    """
    df = _pandas(df)
    is_total = df[group] == total_group
    is_sub = (df[label] == subtotal_label) & ~is_total
    detail = df[~is_total & ~is_sub]
    subtotals = dict(zip(df.loc[is_sub, group], df.loc[is_sub, value]))
    total = df.loc[is_total, value].iloc[0]

    fig, ax = _new(figsize)
    colors = _group_colors(detail[group])
    ax.barh(range(len(detail)), detail[value],
            color=[colors[g] for g in detail[group]], height=0.7)
    ax.set_yticks(range(len(detail)), detail[label].astype(str))
    ax.invert_yaxis()
    ax.axvline(total, color=MUTED, linewidth=1, linestyle="--")
    handles = [matplotlib.patches.Patch(color=c, label=f"{g}: {subtotals.get(g, float('nan')):g}")
               for g, c in colors.items()]
    handles.append(matplotlib.lines.Line2D([], [], color=MUTED, linewidth=1, linestyle="--",
                                           label=f"Grand total: {total:g}"))
    ax.legend(handles=handles, title="ROLLUP subtotals", title_fontsize=8,
              frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1, 1))
    _finish(ax, title, _lbl(xlabel, value), ylabel, grid_axis="x")
    return fig


def hbar_vs_zero(df, label, value, title="", xlabel=None, ylabel=None,
                 figsize=(7, 4.2)):
    """Horizontal bars around 0: blue = below 0 (better), orange = above 0 (worse)."""
    df = _pandas(df)
    fig, ax = _new(figsize)
    colors = [GOOD if v <= 0 else BAD for v in df[value]]
    ax.barh(df[label].astype(str), df[value], color=colors, height=0.7)
    ax.axvline(0, color=MUTED, linewidth=1)
    ax.invert_yaxis()
    _finish(ax, title, _lbl(xlabel, value), _lbl(ylabel, label), grid_axis="x")
    return fig


def bar_vs_zero(df, x, y, title="", xlabel=None, ylabel=None, rotation=0,
                figsize=(7, 3.6)):
    """Vertical bars around 0: blue = below 0 (better), orange = above 0 (worse).

    Missing values (e.g. the first month of a LAG) get no bar.
    """
    df = _pandas(df)
    fig, ax = _new(figsize)
    colors = [GOOD if v <= 0 else BAD for v in df[y]]
    ax.bar(df[x].astype(str), df[y].fillna(0), color=colors, width=0.7)
    ax.axhline(0, color=MUTED, linewidth=1)
    ax.tick_params(axis="x", rotation=rotation)
    _finish(ax, title, _lbl(xlabel, x), _lbl(ylabel, y))
    return fig


def stacked_bar_wide(df, x, y_cols, labels=None, title="", xlabel=None,
                     ylabel=None, rotation=0, figsize=(8, 3.8)):
    """Stacked bars from a wide table: one row per bar, one column per segment."""
    df = _pandas(df)
    labels = labels or y_cols
    fig, ax = _new(figsize)
    names = df[x].astype(str)
    bottom = [0] * len(df)
    for i, (col, lab) in enumerate(zip(y_cols, labels)):
        ax.bar(names, df[col], bottom=bottom, color=SERIES[i % len(SERIES)],
               label=lab, width=0.7, edgecolor="white", linewidth=1)
        bottom = [b + v for b, v in zip(bottom, df[col])]
    ax.tick_params(axis="x", rotation=rotation)
    ax.legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1, 1))
    _thousands(ax)
    _finish(ax, title, _lbl(xlabel, x), ylabel)
    return fig


# ─────────────────────────────────────────────
# Lines
# ─────────────────────────────────────────────
def line(df, x, y, title="", xlabel=None, ylabel=None, from_zero=False,
         rotation=0, color=SERIES[0], figsize=(7, 3.6)):
    """One line with markers, in the DataFrame's row order (sort in SQL)."""
    df = _pandas(df)
    fig, ax = _new(figsize)
    xs = df[x].astype(str)
    ax.plot(xs, df[y], color=color, linewidth=2, marker="o", markersize=5)
    if from_zero:
        ax.set_ylim(bottom=0)
    ax.tick_params(axis="x", rotation=rotation)
    _thousands(ax)
    _finish(ax, title, _lbl(xlabel, x), _lbl(ylabel, y))
    return fig


def cumulative_share(df, label, cum_pct, title="", xlabel=None, ylabel=None,
                     figsize=(8, 3.6)):
    """Pareto curve: cumulative % by rank, with an 80% reference line."""
    df = _pandas(df)
    fig, ax = _new(figsize)
    ax.plot(df[label].astype(str), df[cum_pct], color=SERIES[0], linewidth=2,
            marker="o", markersize=6)
    ax.axhline(80, color=MUTED, linewidth=1, linestyle="--")
    ax.text(len(df) - 1, 81, "80%", color=MUTED, ha="right", va="bottom",
            fontsize=8)
    ax.set_ylim(0, 105)
    _finish(ax, title, _lbl(xlabel, label), _lbl(ylabel, cum_pct))
    return fig


# ─────────────────────────────────────────────
# Points, grids
# ─────────────────────────────────────────────
def bubble(df, x, y, size, label, title="", xlabel=None, ylabel=None,
           figsize=(7, 4.4)):
    """Labeled bubbles: position = two rates, area = volume."""
    df = _pandas(df)
    fig, ax = _new(figsize)
    biggest = df[size].max()
    areas = 60 + 1400 * df[size] / biggest
    ax.scatter(df[x], df[y], s=areas, color=SERIES[0], alpha=0.55,
               edgecolor="white", linewidth=1.5)
    # labels that would sit on top of each other are moved down, one line each
    x_span = (df[x].max() - df[x].min()) or 1
    y_span = (df[y].max() - df[y].min()) or 1
    placed = []
    for _, row in df.iterrows():
        near = sum(1 for px, py in placed
                   if abs(row[x] - px) < 0.03 * x_span and abs(row[y] - py) < 0.05 * y_span)
        placed.append((row[x], row[y]))
        ax.annotate(str(row[label]), (row[x], row[y]), xytext=(0, -11 * near),
                    textcoords="offset points", fontsize=8, ha="center", va="center")
    _finish(ax, title, _lbl(xlabel, x), _lbl(ylabel, y), grid_axis="both")
    return fig


def cube_heatmap(df, row, col, value, all_row, all_col, title="", xlabel=None,
                 ylabel=None, cbar_label=None, cmap=SEQUENTIAL, figsize=(7, 3.8)):
    """Heatmap of a 2-dimension CUBE result, every cell labeled with its value.

    The subtotal rows of the CUBE (row == all_row or col == all_col) are left
    out of the colors: they are in the table next to the chart.
    """
    df = _pandas(df)
    cells = df[(df[row] != all_row) & (df[col] != all_col)]
    grid = cells.pivot_table(index=row, columns=col, values=value, aggfunc="mean")
    fig, ax = _new(figsize)
    image = ax.imshow(grid.values, aspect="auto", cmap=cmap)
    ax.set_xticks(range(len(grid.columns)), [str(c) for c in grid.columns])
    ax.set_yticks(range(len(grid.index)), [str(r) for r in grid.index])
    lo, hi = grid.values.min(), grid.values.max()
    for i in range(grid.shape[0]):
        for j in range(grid.shape[1]):
            v = grid.values[i, j]
            dark = (v - lo) / (hi - lo or 1) > 0.6   # white ink on dark cells
            ax.text(j, i, f"{v:g}", ha="center", va="center", fontsize=9,
                    color="white" if dark else "#1f1f1e")
    fig.colorbar(image, ax=ax, label=_lbl(cbar_label, value), shrink=0.9)
    _finish(ax, title, _lbl(xlabel, col), _lbl(ylabel, row), grid_axis=None)
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(False)
    return fig
