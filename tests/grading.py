"""Decides whether the AI's result matches the correct result.

Column names and extra columns don't matter. The values and the number of rows do.
"""
from datetime import date, datetime

import pandas as pd


def _clean(value):
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.strftime("%Y-%m-%d")
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        return text.lower()


def _same(right, given) -> bool:
    if isinstance(right, float) and isinstance(given, float):
        return abs(right - given) <= max(0.01, abs(right) * 0.0001)  # allows rounding
    if isinstance(right, str) and isinstance(given, str):
        # '2011-03' is the same month as the date 2011-03-01
        return right == given or (len(right) == 7 and right[4] == "-" and given == right + "-01")
    return right == given


def is_correct(right: pd.DataFrame, given: pd.DataFrame | None) -> bool:
    if given is None or len(right) != len(given):
        return False
    right_rows = [[_clean(v) for v in row] for row in right.itertuples(index=False)]
    given_rows = [[_clean(v) for v in row] for row in given.itertuples(index=False)]

    # Match each correct column to a column in the AI's result, trying every fit.
    def fits(col: int, used: tuple[int, ...]) -> bool:
        if col == len(right.columns):
            left = list(given_rows)
            for row in right_rows:
                hit = next((g for g in left if all(_same(row[i], g[j]) for i, j in enumerate(used))), None)
                if hit is None:
                    return False
                left.remove(hit)
            return True
        return any(fits(col + 1, used + (j,)) for j in range(len(given.columns)) if j not in used)

    return fits(0, ())
