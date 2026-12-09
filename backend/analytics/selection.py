"""
Decides WHICH columns the exploration page analyses, and holds the small helpers all analytics files share.
It reuses dashboards/columns.py, so the Explore page, the dashboard and the assistant agree on what each column is.
"""
import datetime as dt
import math

import numpy as np
import pandas as pd
import polars as pl

from dashboards.columns import _is_identifier, choose_roles, humanize, profile_columns

MAX_NUMERIC = 25       # more numeric columns than this are not shown (the page would be unreadable)
MAX_CATEGORICAL = 12


def select_columns(frame: pl.DataFrame, roles: dict | None = None, hints: dict | None = None) -> dict:
    """Numeric / category / date columns worth analysing. IDs, codes and empty columns are left out."""
    columns = profile_columns(frame)
    detected = choose_roles(columns, roles, hints)
    stored = roles or {}
    numeric, categorical, dates = [], [], []
    for col in columns:
        if col["kind"] == "datetime" and col["non_null"] > 0:
            dates.append(col)
            continue
        if col["non_null"] == 0 or _is_identifier(col, stored.get(col["name"], {})):
            continue
        if col["kind"] == "numeric":
            numeric.append(col)
        elif col["kind"] in ("text", "boolean"):
            categorical.append(col)
    # Always include the selected metric, even when the display cap is reached.
    metric_name = detected["metric"]["column"]
    selected_numeric = numeric[:MAX_NUMERIC]
    if metric_name and metric_name not in {c["name"] for c in selected_numeric}:
        selected_numeric = [*selected_numeric[:-1], next(c for c in numeric if c["name"] == metric_name)]
    return {
        "detected": detected,
        "numeric": selected_numeric, "numeric_total": len(numeric),
        "categorical": categorical[:MAX_CATEGORICAL], "categorical_total": len(categorical),
        "dates": dates,
    }


def round_value(value, digits: int | None = None):
    """Plain float, None for NaN/inf, 4 decimals for small numbers and 2 for the rest."""
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits) if digits is not None else (round(value, 4) if abs(value) < 1 else round(value, 2))


def pct(part: float, whole: float, digits: int = 1):
    return round(part / whole * 100, digits) if whole else None


def jsonable(obj):
    """Make anything numpy/pandas produced safe for JSON (NaN and inf become null)."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if obj is pd.NaT:
        return None
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return float(obj) if math.isfinite(float(obj)) else None
    if isinstance(obj, (pd.Timestamp, dt.datetime, dt.date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, np.ndarray)):
        return [jsonable(v) for v in obj]
    return str(obj)


__all__ = ["select_columns", "round_value", "pct", "jsonable", "humanize"]
