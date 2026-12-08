"""
Cleaning transformations: pure functions with the signature (df, column, params) -> (new_df, rows_affected).

They never touch files or the database and never modify the dataframe they receive.
"Keep" is deliberately not here: leaving data as it is needs no transformation.
"""
import re
from collections import Counter
from numbers import Number

import numpy as np
import pandas as pd

from profiling.quality_checks import PLACEHOLDER_VALUES


class StepRefused(ValueError):
    """A step that declines to run and says why in words meant for the user (nothing is guessed, nothing changes)."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _flag_mask(condition) -> pd.Series:
    """A plain True/False mask (missing comparisons count as False)."""
    return condition.fillna(False).astype(bool)


def _null_where(series: pd.Series, mask: pd.Series) -> pd.Series:
    """Empty the masked cells. Whole-number columns become nullable integers, so 1 does not turn into 1.0."""
    if pd.api.types.is_integer_dtype(series) and not pd.api.types.is_extension_array_dtype(series):
        series = series.astype("Int64")
    return series.mask(mask)


def _date_order(text: pd.Series, params: dict) -> bool:
    """
    Day-first (True) or month-first (False) for dates like 03/04/2026. Never guessed from a country.
    The order is taken from (1) an explicit 'date_order' setting, or (2) values that fit only one reading
    (13/04/2026 can only be day-first, 04/13/2026 only month-first). Otherwise the step refuses to run.
    ISO dates (2026-04-13) and dates with month names are unambiguous and need no decision.
    """
    explicit = params.get("date_order")
    if explicit in ("day_first", "month_first"):
        return explicit == "day_first"
    if explicit is not None:
        raise StepRefused("date_order must be 'day_first' or 'month_first'.")

    parts = text.dropna().astype(str).str.extract(r"^\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}").dropna()
    if parts.empty:
        return False  # unambiguous formats: pandas reads them correctly whatever this value is
    first, second = pd.to_numeric(parts[0], errors="coerce"), pd.to_numeric(parts[1], errors="coerce")
    day_first_only, month_first_only = bool((first > 12).any()), bool((second > 12).any())
    if day_first_only and month_first_only:
        raise StepRefused("The dates mix day-first and month-first, so they cannot be converted safely. The column was left as text.")
    if day_first_only:
        return True
    if month_first_only:
        return False
    raise StepRefused(
        "The dates are ambiguous: 03/04/2026 could be 3 April or 4 March, and nothing in this column settles it. "
        "The column was left as text. Set the date order (day first or month first) to convert it."
    )


# ---------------------------------------------------------------------------
# Transformations
# ---------------------------------------------------------------------------
def convert_type(df, column, params):
    out = df.copy()
    source = out[column]
    target = params.get("target_type")
    if target == "datetime":
        day_first = _date_order(source, params)
        try:
            converted = pd.to_datetime(source, errors="coerce", dayfirst=day_first, format="mixed")
        except (ValueError, TypeError):
            converted = pd.to_datetime(source, errors="coerce", dayfirst=day_first)
    elif target == "numeric":
        text = source.astype(str).str.replace(",", "", regex=False).str.strip()
        converted = pd.to_numeric(text.where(source.notna()), errors="coerce")
    else:
        raise ValueError(f"Unknown target type: {target!r}")
    out[column] = converted
    return out, int(converted.notna().sum())


def replace_placeholders(df, column, params):
    out = df.copy()
    series = out[column]
    normalized = series.astype("string").str.strip().str.lower()
    mask = _flag_mask(normalized.isin(PLACEHOLDER_VALUES) | (normalized == ""))
    out[column] = series.mask(mask)
    return out, int(mask.sum())


def standardize_text(df, column, params):
    """Every spelling of a value becomes its most common spelling, with tidy spaces."""
    out = df.copy()
    series = out[column]

    def key(value: str) -> str:
        return re.sub(r"\s+", " ", value.strip()).lower()

    groups: dict[str, Counter] = {}
    for value in series:
        if isinstance(value, str):
            groups.setdefault(key(value), Counter())[value] += 1
    canonical = {
        k: re.sub(r"\s+", " ", sorted(counter.items(), key=lambda item: (-item[1], item[0]))[0][0].strip())
        for k, counter in groups.items()
    }
    out[column] = series.map(lambda v: canonical[key(v)] if isinstance(v, str) else v)
    changed = sum(1 for old, new in zip(series, out[column]) if isinstance(old, str) and old != new)
    return out, changed


def drop_duplicates(df, column, params):
    out = df.drop_duplicates().reset_index(drop=True)
    return out, len(df) - len(out)


def flag_rows(df, column, params):
    """Add a True/False column that marks the rows to review. No value is changed."""
    out = df.copy()
    series = out[column]
    if "min_value" in params:
        mask = _flag_mask(series < params["min_value"])
    else:  # a column that should be unique
        mask = series.duplicated(keep=False) & series.notna()
    name = params.get("flag_column") or f"{column}_needs_review"
    base, n = name, 2
    while name in out.columns:
        name, n = f"{base}_{n}", n + 1
    out[name] = mask
    return out, int(mask.sum())


def set_null(df, column, params):
    out = df.copy()
    mask = _flag_mask(out[column] < params.get("min_value", 0))
    out[column] = _null_where(out[column], mask)
    return out, int(mask.sum())


def fill_missing(df, column, params):
    out = df.copy()
    series = out[column]
    count = int(series.isna().sum())
    out[column] = series.fillna(params["fill_value"])
    return out, count


def coerce_replacement_value(series: pd.Series, value, params: dict | None = None):
    """Convert a user-entered replacement to the column or requested target type."""
    params = params or {}
    if value is None or (isinstance(value, str) and not value.strip()):
        raise StepRefused("Enter a non-empty replacement value.")
    text_value = value.strip() if isinstance(value, str) else str(value)

    target_type = params.get("target_type")
    non_null = series.dropna()
    inferred_bools = bool(len(non_null)) and non_null.map(lambda item: isinstance(item, (bool, np.bool_))).all()
    if pd.api.types.is_bool_dtype(series) or inferred_bools:
        normalized = text_value.casefold()
        if normalized not in ("true", "false"):
            raise StepRefused("This column contains true/false values. Enter 'true' or 'false'.")
        return normalized == "true"

    inferred_numbers = bool(len(non_null)) and non_null.map(
        lambda item: isinstance(item, Number) and not isinstance(item, (bool, np.bool_))
    ).all()
    if target_type == "numeric" or pd.api.types.is_numeric_dtype(series) or inferred_numbers:
        try:
            number = float(text_value.replace(",", ""))
        except ValueError as exc:
            raise StepRefused("This issue affects numeric values. Enter a numeric replacement.") from exc
        if not np.isfinite(number):
            raise StepRefused("Enter a finite number as the replacement value.")
        inferred_integers = (
            inferred_numbers
            and not pd.api.types.is_float_dtype(series)
            and non_null.map(lambda item: float(item).is_integer()).all()
        )
        if target_type != "numeric" and (pd.api.types.is_integer_dtype(series) or inferred_integers):
            if not number.is_integer():
                raise StepRefused("This column contains whole numbers. Enter a whole-number replacement.")
            return int(number)
        return number

    if target_type == "datetime" or pd.api.types.is_datetime64_any_dtype(series):
        parsed = pd.to_datetime(text_value, errors="coerce")
        if pd.isna(parsed):
            raise StepRefused("Enter a valid date or time as the replacement value.")
        return parsed if pd.api.types.is_datetime64_any_dtype(series) else parsed.isoformat()

    return text_value


def replace_custom(df, column, params):
    """Replace only rows affected by the recommendation that offered this action."""
    out = df.copy()
    series = out[column]
    issue_kind = params.get("replace_kind")

    if issue_kind == "missing_values":
        mask = series.isna()
    elif issue_kind == "invalid_values":
        mask = _flag_mask(series < params.get("min_value", 0))
    elif issue_kind == "outliers":
        mask = _outside(series, params)
    elif issue_kind == "placeholder_values":
        normalized = series.astype("string").str.strip().str.casefold()
        values = {str(value).strip().casefold() for value in params.get("values", [])}
        mask = _flag_mask(normalized.isin(values))
    elif issue_kind == "type_mismatch" and params.get("target_type") == "numeric":
        text = series.astype("string").str.replace(",", "", regex=False).str.strip()
        converted = pd.to_numeric(text.where(series.notna()), errors="coerce")
        mask = series.notna() & converted.isna()
        if not mask.any():
            raise StepRefused("No invalid numeric values remain in this column.")
        value = coerce_replacement_value(series, params.get("custom_value"), {"target_type": "numeric"})
        converted.loc[mask] = value
        out[column] = converted
        return out, int(mask.sum())
    else:
        raise StepRefused("This issue does not support custom replacement.")

    count = int(mask.sum())
    if count == 0:
        raise StepRefused("No values affected by this issue remain to replace.")
    value = coerce_replacement_value(series, params.get("custom_value"), params)
    if isinstance(series.dtype, pd.CategoricalDtype):
        series = series.astype(object)
    out[column] = series.mask(mask, value)
    return out, count


def _outside(series: pd.Series, params: dict) -> pd.Series:
    mask = pd.Series(False, index=series.index)
    if params.get("lower_bound") is not None:
        mask |= _flag_mask(series < params["lower_bound"])
    if params.get("upper_bound") is not None:
        mask |= _flag_mask(series > params["upper_bound"])
    return mask


def cap_to_bounds(df, column, params):
    out = df.copy()
    mask = _outside(out[column], params)
    out[column] = out[column].clip(lower=params.get("lower_bound"), upper=params.get("upper_bound"))
    return out, int(mask.sum())


def remove_outliers(df, column, params):
    mask = _outside(df[column], params)
    return df[~mask].reset_index(drop=True), int(mask.sum())


def drop_column(df, column, params):
    lost = int(df[column].notna().sum())
    return df.drop(columns=[column]), lost


TRANSFORMS = {
    "convert_type": convert_type,
    "replace_placeholders": replace_placeholders,
    "standardize_text": standardize_text,
    "drop_duplicates": drop_duplicates,
    "flag": flag_rows,
    "set_null": set_null,
    "impute_median": fill_missing,
    "impute_mean": fill_missing,
    "impute_mode": fill_missing,
    "fill_unknown": fill_missing,
    "replace_custom": replace_custom,
    "cap_iqr": cap_to_bounds,
    "remove": remove_outliers,
    "drop_column": drop_column,
}
