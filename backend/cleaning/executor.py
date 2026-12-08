"""
Runs the APPROVED recommendations on a dataframe, in a fixed order, and reports exactly what happened.

No database and no files here: the caller decides what is approved and what is saved.
"""
import logging

import numpy as np
import pandas as pd

from cleaning.labels import ACTION_LABELS
from cleaning.recommendations import compute_fill_value
from cleaning.transformations import TRANSFORMS, StepRefused, coerce_replacement_value

logger = logging.getLogger("datapilot.cleaning")

# Fixed order: fix types and spellings first, then remove duplicates, then handle bad values, then fill gaps,
# then limit extremes. Removing a whole column comes last, so every other count stays what the user was shown.
ACTION_ORDER = {
    "convert_type": 10, "replace_placeholders": 20, "standardize_text": 30, "drop_duplicates": 40,
    "flag": 45, "set_null": 50,
    "impute_median": 60, "impute_mean": 60, "impute_mode": 60, "fill_unknown": 60,
    "replace_custom": 55, "cap_iqr": 70, "remove": 75, "keep": 80, "drop_column": 90,
}
FILL_ACTIONS = {"impute_median", "impute_mean", "impute_mode", "fill_unknown"}
NUMBER_ACTIONS = {"impute_median", "impute_mean", "set_null", "cap_iqr", "remove"}


def _show(value) -> str:
    if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
        number = float(value)
        return f"{int(number):,}" if number.is_integer() else f"{number:,.2f}"
    return f"'{value}'" if isinstance(value, str) else str(value)


def _describe(action: str, column, affected: int, fill=None) -> str:
    n = f"{affected:,}"
    if action in FILL_ACTIONS:
        return f"Filled {n} empty cells in '{column}' with {_show(fill)}."
    if action == "replace_custom":
        return f"Replaced {n} affected values in '{column}' with {_show(fill)}."
    return {
        "convert_type": f"Converted {n} values in '{column}' to the right type.",
        "replace_placeholders": f"Turned {n} placeholder values in '{column}' into empty cells.",
        "standardize_text": f"Standardized the spelling of {n} values in '{column}'.",
        "drop_duplicates": f"Removed {n} duplicate rows.",
        "flag": f"Marked {n} rows for review.",
        "set_null": f"Made {n} invalid values in '{column}' empty.",
        "cap_iqr": f"Limited {n} values in '{column}' to the normal range.",
        "remove": f"Removed {n} rows with extreme values in '{column}'.",
        "drop_column": f"Removed the column '{column}' ({n} filled values).",
    }.get(action, f"Applied '{action}' to {n} values.")


def _offered(item: dict) -> bool:
    return item["action"] in {option["action"] for option in item["params"].get("options", [])}


def _action_order(item: dict) -> tuple[int, str]:
    if item["action"] == "replace_custom":
        kind = item["params"].get("settings", {}).get("replace_kind")
        if kind == "type_mismatch":
            return 10, item["column"] or ""
        if kind == "placeholder_values":
            return 20, item["column"] or ""
        if kind == "outliers":
            return 70, item["column"] or ""
    return ACTION_ORDER.get(item["action"], 99), item["column"] or ""


def _blocked_reason(item: dict, working: pd.DataFrame, removed_columns: set) -> str | None:
    """Why this approved step must NOT run (None = it may run). Every check re-reads the current data."""
    action, column = item["action"], item["column"]
    settings = item["params"].get("settings", {})

    if not _offered(item):
        return "This action was not one of the options offered for this recommendation."
    if action == "keep":
        return None
    if action not in TRANSFORMS:
        return f"'{action}' is not a cleaning action this version can run."
    if action == "drop_duplicates":
        return None
    if column is None or column not in working.columns:
        return f"The column '{column}' is not in the data at this step."
    if action != "drop_column" and column in removed_columns:
        return "The column is being removed, so this step is not needed."

    series = working[column]
    needs_numbers = action in NUMBER_ACTIONS or (action == "flag" and "min_value" in settings)
    if needs_numbers and not (pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)):
        return f"'{column}' does not hold numbers at this step. Convert it to numbers first."
    if action in ("cap_iqr", "remove") and settings.get("lower_bound") is None and settings.get("upper_bound") is None:
        return "No limits are available for this column."
    if action == "convert_type" and settings.get("target_type") not in ("datetime", "numeric"):
        return "The target type is missing."
    return None


def run_cleaning(df: pd.DataFrame, approved: list[dict]):
    """
    `approved`: dicts with id, action, column and params (the stored recommendation params).
    Returns (cleaned_df, applied, skipped, left_as_is). The input dataframe is never modified.
    """
    working = df.copy()
    applied, skipped, left_as_is = [], [], []
    removed_columns = {
        item["column"] for item in approved if item["action"] == "drop_column" and _offered(item)
    }

    for item in sorted(approved, key=_action_order):
        action, column = item["action"], item["column"]
        base = {
            "recommendation_id": item["id"], "action": action,
            "label": ACTION_LABELS.get(action, action), "column": column,
        }

        reason = _blocked_reason(item, working, removed_columns)
        if reason:
            skipped.append({**base, "reason": reason})
            continue
        if action == "keep":
            left_as_is.append(base)
            continue

        settings = dict(item["params"].get("settings", {}))
        fill = None
        if action in FILL_ACTIONS:
            fill = compute_fill_value(working[column], action)  # from the data as it is NOW, not from the preview
            if fill is None:
                skipped.append({**base, "reason": "There is no value to fill the gaps with."})
                continue
            settings["fill_value"] = fill
        elif action == "replace_custom" and settings.get("custom_value") is None:
            skipped.append({**base, "reason": "Enter and save a replacement value before applying this fix."})
            continue
        elif action == "replace_custom":
            try:
                fill = coerce_replacement_value(working[column], settings["custom_value"], settings)
            except StepRefused as exc:
                skipped.append({**base, "reason": str(exc)})
                continue
            settings["custom_value"] = fill

        empty_before = int(working[column].isna().sum()) if column in working.columns else None
        try:
            new_df, affected = TRANSFORMS[action](working, column, settings)
        except StepRefused as exc:  # the step explains itself (for example ambiguous dates); nothing was changed
            skipped.append({**base, "reason": str(exc)})
            continue
        except Exception as exc:  # one failing step must not stop the others; the data stays as it was
            logger.exception("Cleaning step '%s' on '%s' failed", action, column)
            skipped.append({**base, "reason": f"The step failed and was not applied: {exc}"})
            continue

        working = new_df
        empty_after = int(working[column].isna().sum()) if column in working.columns else None
        applied.append({
            **base, "step": len(applied) + 1, "rows_affected": int(affected),
            "empty_before": empty_before, "empty_after": empty_after,
            "detail": _describe(action, column, int(affected), fill),
        })

    return working, applied, skipped, left_as_is


def restore_integer_columns(df: pd.DataFrame, original_schema) -> pd.DataFrame:
    """
    Pandas turns whole-number columns with gaps into floats (35 -> 35.0). Put them back as integers
    when the original file stored them as integers and every value is still a whole number.
    """
    out = df.copy()
    for name, dtype in original_schema.items():
        if name not in out.columns or not dtype.is_integer() or not pd.api.types.is_float_dtype(out[name]):
            continue
        values = out[name].dropna()
        if bool((values % 1 == 0).all()):
            out[name] = out[name].astype("Int64")
    return out
