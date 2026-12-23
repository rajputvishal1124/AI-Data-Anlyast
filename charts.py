"""Picks a chart from the shape of the result. Fixed rules, no AI, so it never surprises you."""
import re

import pandas as pd
import plotly.graph_objects as go

from database import is_date

GREEN = "#0B6B3A"
INK = "#10261B"
RULE = "#C9DDCD"
MONTH = re.compile(r"^\d{4}-(\d{2}|Q[1-4])(-\d{2})?$")


def _is_time(column: pd.Series) -> bool:
    values = column.dropna()
    if values.empty:
        return False
    if pd.api.types.is_datetime64_any_dtype(values) or values.map(is_date).all():
        return True
    if pd.api.types.is_integer_dtype(values) and column.name in ("year", "month", "hour", "day"):
        return True
    return values.map(lambda v: isinstance(v, str) and bool(MONTH.match(v))).all()


def is_id(name: str) -> bool:
    return name in ("id", "invoice") or name.endswith(("_id", "_code", "_no"))


def label(name: str) -> str:
    return str(name).replace("_", " ").capitalize()


def pick(table: pd.DataFrame) -> tuple[str, str, str] | None:
    """Return (kind, x, y), or None when a table is clearer than a chart."""
    if table is None or len(table) < 2 or len(table.columns) < 2:
        return None
    times = [c for c in table.columns if _is_time(table[c])]
    numbers = [
        c for c in table.columns
        if pd.api.types.is_numeric_dtype(table[c]) and not pd.api.types.is_bool_dtype(table[c])
        and c not in times and not is_id(c)
    ]
    if not numbers:
        return None
    if times and table[times[0]].is_unique:
        return ("line" if len(table) > 2 else "bar", times[0], numbers[0])
    names = [c for c in table.columns if c not in numbers and c not in times]
    if names and len(table) <= 25:
        # Prefer a readable name (description) over a code (stock_code).
        readable = [c for c in names if not is_id(c)] or names
        unique = [c for c in readable if table[c].is_unique] or [c for c in names if table[c].is_unique]
        if unique:
            return ("bar", unique[0], numbers[0])
    return None


def draw(table: pd.DataFrame) -> go.Figure | None:
    choice = pick(table)
    if choice is None:
        return None
    kind, x, y = choice
    if kind == "line":
        data = table.sort_values(x)
        figure = go.Figure(go.Scatter(
            x=data[x], y=data[y], mode="lines+markers",
            line=dict(color=GREEN, width=2.5), marker=dict(size=6),
            hovertemplate="%{x}<br><b>%{y:,.2f}</b><extra></extra>",
        ))
        low = data[y].min()
        figure.update_yaxes(title=dict(text=label(y), font=dict(size=13)), gridcolor=RULE, zeroline=False, automargin=True, rangemode="tozero" if low >= 0 else "normal")
        figure.update_xaxes(showgrid=False, type="category" if data[x].map(lambda v: isinstance(v, str)).all() else None, nticks=9, automargin=True)
        height = 320
    else:
        names = table[x].map(lambda v: "(empty)" if pd.isna(v) else str(v))
        short = names.map(lambda s: s if len(s) <= 28 else s[:27] + "…")
        figure = go.Figure(go.Bar(
            y=list(range(len(table))), x=table[y], orientation="h", marker_color=GREEN,
            text=table[y].map(lambda v: "" if pd.isna(v) else f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")),
            textposition="outside", cliponaxis=False, customdata=names,
            hovertemplate="%{customdata}<br><b>%{x:,.2f}</b><extra></extra>",
        ))
        figure.update_yaxes(tickvals=list(range(len(table))), ticktext=short, autorange="reversed", showgrid=False, automargin=True, ticksuffix="  ")
        top, low = table[y].max(), min(table[y].min(), 0)
        figure.update_xaxes(title=dict(text=label(y), standoff=14, font=dict(size=13)), showticklabels=False, showgrid=False, zeroline=False, range=[low * 1.2, max(top, 0) * 1.3 or 1])
        height = 110 + 30 * len(table)
    figure.update_layout(
        height=height, margin=dict(l=8, r=16, t=12, b=8), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Spline Sans, sans-serif", size=13, color=INK), showlegend=False, bargap=0.35,
    )
    return figure
