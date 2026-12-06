import numpy as np
import polars as pl

from utils import to_json_safe

CATEGORICAL_MAX_UNIQUE = 50
CATEGORICAL_MAX_RATIO = 0.05
HISTOGRAM_BINS = 10
TOP_VALUES = 5

# A text column with this many distinct values or fewer lists EVERY value
# (so spelling variants like "cairo" / "CAIRO" are visible).
ALL_VALUES_MAX_UNIQUE = 30

# A numeric column with this many distinct values or fewer is shown as exact
# value counts instead of a 10-bin histogram (quantity, discount, ratings...).
DISCRETE_MAX_UNIQUE = 20

# If a few extreme values stretch the full range to more than STRETCH_FACTOR times
# the range of the middle 98% of the data, the histogram is drawn over the
# 1st-99th percentile instead, and the values outside are counted separately.
ROBUST_LOW_PCT = 1
ROBUST_HIGH_PCT = 99
STRETCH_FACTOR = 3


def _looks_like_dates(series: pl.Series) -> bool:
    """True when a text column mostly contains dates."""
    sample = series.drop_nulls().head(200)
    if sample.is_empty():
        return False
    # Numbers stored as text (for example "2026" or "12345") are not dates.
    if sample.str.contains(r"^\s*-?\d+(\.\d+)?\s*$").all():
        return False
    try:
        parsed = sample.str.to_datetime(strict=False)
    except Exception:
        return False  # Polars could not infer any date format
    return parsed.null_count() / len(sample) <= 0.1


def _detect_kind(series: pl.Series, non_null: int) -> tuple[str, bool]:
    """Return (kind, stored_as_text)."""
    if non_null == 0:
        return "empty", False

    dtype = series.dtype
    if dtype == pl.Boolean:
        return "boolean", False
    if dtype.is_numeric():
        return "numeric", False
    if dtype.is_temporal():
        return "datetime", False
    if dtype == pl.String:
        if _looks_like_dates(series):
            return "datetime", True
        unique = series.drop_nulls().n_unique()
        if unique <= CATEGORICAL_MAX_UNIQUE or unique / non_null < CATEGORICAL_MAX_RATIO:
            return "categorical", False
        return "text", False
    return "other", False


def _value_counts(series: pl.Series, non_null: int, as_text: bool, limit: int | None = None) -> list[dict]:
    """
    Exact counts per distinct value.
    Text columns: most frequent first. Numeric columns: sorted by value.
    """
    rows = series.drop_nulls().value_counts().rows()  # (value, count) pairs
    if as_text:
        rows.sort(key=lambda row: (-row[1], str(row[0])))
    else:
        rows.sort(key=lambda row: row[0])
    if limit is not None:
        rows = rows[:limit]
    return [
        {
            "value": str(value) if as_text else to_json_safe(value),
            "count": int(count),
            "percent": round(count / non_null * 100, 2),
        }
        for value, count in rows
    ]


def _histogram(series: pl.Series) -> dict | None:
    values = series.drop_nulls().cast(pl.Float64).to_numpy()
    values = values[np.isfinite(values)]
    if values.size == 0:
        return None

    low, high = float(values.min()), float(values.max())
    range_mode = "full"
    if low < high:
        p_low, p_high = np.percentile(values, [ROBUST_LOW_PCT, ROBUST_HIGH_PCT])
        if p_high > p_low and (high - low) > STRETCH_FACTOR * (p_high - p_low):
            low, high, range_mode = float(p_low), float(p_high), "p1_p99"

    counts, edges = np.histogram(values, bins=HISTOGRAM_BINS, range=(low, high))
    return {
        "range_mode": range_mode,  # "full" or "p1_p99"
        "bin_edges": [round(float(edge), 6) for edge in edges],
        "counts": [int(count) for count in counts],
        "below_range": int((values < low).sum()),  # values left of the first bin
        "above_range": int((values > high).sum()),  # values right of the last bin
    }


def _numeric_stats(series: pl.Series, unique: int) -> dict:
    values = series.drop_nulls()
    stats = {
        "min": to_json_safe(values.min()),
        "max": to_json_safe(values.max()),
        "mean": to_json_safe(values.mean()),
        "median": to_json_safe(values.median()),
        "std": to_json_safe(values.std()),
    }
    if unique <= DISCRETE_MAX_UNIQUE:
        stats["distribution"] = "value_counts"
        stats["value_counts"] = _value_counts(values, len(values), as_text=False)
    else:
        stats["distribution"] = "histogram"
        stats["histogram"] = _histogram(series)
    return stats


def profile_column(series: pl.Series) -> dict:
    n_rows = len(series)
    missing = series.null_count()
    non_null = n_rows - missing
    kind, stored_as_text = _detect_kind(series, non_null)
    unique = series.drop_nulls().n_unique() if non_null else 0

    profile = {
        "name": series.name,
        "polars_dtype": str(series.dtype),
        "kind": kind,
        "stored_as_text": stored_as_text,
        "non_null_count": non_null,
        "missing_count": missing,
        "missing_pct": round(missing / n_rows * 100, 2) if n_rows else 0.0,
        "unique_count": unique,
        "is_unique": bool(non_null) and unique == non_null,
    }

    if kind == "numeric":
        profile.update(_numeric_stats(series, unique))
    elif kind == "categorical":
        list_all = unique <= ALL_VALUES_MAX_UNIQUE
        rows = _value_counts(series, non_null, as_text=True, limit=unique if list_all else TOP_VALUES)
        profile["top_values"] = rows[:TOP_VALUES]
        if list_all:
            profile["all_values"] = rows
    elif kind == "datetime" and not stored_as_text:
        values = series.drop_nulls()
        profile["min"] = to_json_safe(values.min())
        profile["max"] = to_json_safe(values.max())
    elif kind == "boolean":
        values = series.drop_nulls()
        true_count = int(values.sum())
        profile["true_count"] = true_count
        profile["false_count"] = int(non_null - true_count)

    return profile


def profile_dataset(df: pl.DataFrame) -> dict:
    columns = [profile_column(df[name]) for name in df.columns]
    return {
        "n_rows": df.height,
        "n_cols": df.width,
        "total_missing_cells": sum(column["missing_count"] for column in columns),
        "columns": columns,
    }