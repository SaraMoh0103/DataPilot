"""
Cleaning recommendations: a deterministic rule engine plus optional LLM wording.

The rules decide WHAT to do. The LLM may only rewrite the explanation text.
Nothing in this file changes data: it only describes suggestions.
"""
import json
import logging
import re

import numpy as np
import pandas as pd

from cleaning.labels import ACTION_LABELS

logger = logging.getLogger("datapilot.cleaning")

DROP_COLUMN_THRESHOLD = 60.0   # a column empty in more than 60% of rows is suggested for removal
SKEW_LIMIT = 1.0               # |skewness| above this: median is safer than mean
MODE_SHARE_MIN = 0.5           # most common value must cover half the rows to be a fair fill value
NEAR_UNIQUE_RATIO = 0.9        # categorical columns this unique are free text / labels, not categories
DISCRETE_MAX_LEVELS = 12       # a number column with this few distinct values behaves like a category
SHARED_ROWS_MIN_OVERLAP = 0.8  # two columns "share" invalid rows when 80% of one's bad rows are also the other's
REASON_MIN_LEN, REASON_MAX_LEN = 20, 500


_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


# ---------------------------------------------------------------------------
# Fill values (also used by B7 when the approved action is executed)
# ---------------------------------------------------------------------------
def numeric_view(series: pd.Series, type_issue: dict | None = None) -> pd.Series | None:
    """The column as finite numbers (non-null only), or None if it is not numeric."""
    if pd.api.types.is_bool_dtype(series):
        return None
    if pd.api.types.is_numeric_dtype(series):
        return series.replace([np.inf, -np.inf], np.nan).dropna()
    if type_issue and type_issue.get("problem") == "number_as_text":
        cleaned = series.dropna().astype(str).str.replace(",", "", regex=False).str.strip()
        return pd.to_numeric(cleaned, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    return None


def _snap(statistic: float, numeric: pd.Series) -> float:
    """
    Make a fill value realistic: a column with few levels (a 0-0.25 discount, a 1-5 rating) gets the nearest
    level that really occurs, and a whole-number column (ages, counts) gets a whole number.
    """
    if numeric.nunique() <= DISCRETE_MAX_LEVELS:
        levels = numeric.unique().astype(float)
        return float(levels[np.abs(levels - statistic).argmin()])
    if bool((numeric % 1 == 0).all()):
        return float(round(statistic))
    return float(statistic)


def compute_fill_value(series: pd.Series, action: str, type_issue: dict | None = None):
    """The value an impute_* / fill_unknown action would write into the empty cells (None if not applicable)."""
    if action in ("impute_median", "impute_mean"):
        numeric = numeric_view(series, type_issue)
        if numeric is None or numeric.empty:
            return None
        statistic = numeric.median() if action == "impute_median" else numeric.mean()
        return _snap(float(statistic), numeric)
    if action == "impute_mode":
        modes = series.dropna().mode()
        return None if modes.empty else modes.iloc[0]
    if action == "fill_unknown":
        return "Unknown"
    return None


def _fmt(value: float) -> str:
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,.2f}"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _make(issue: dict, action: str, alternatives: list[str], reason: str, risk: str,
          settings: dict | None = None, severity: str | None = None) -> dict:
    """One recommendation, shaped like a `Recommendation` row. Extras live inside `params`."""
    options = [{"action": a, "label": ACTION_LABELS[a]} for a in [action, *alternatives]]
    return {
        "column_name": issue.get("column"),
        "issue": issue["title"],
        "action": action,
        "reason": reason,
        "severity": severity or issue["severity"],
        "params": {
            "issue_id": issue["id"],
            "risk": risk,
            "recommended_action": action,
            "options": options,
            "settings": settings or {},
            "template_reason": reason,
        },
    }


def _skip(skipped: list, issue: dict, why: str) -> None:
    skipped.append({"issue_id": issue["id"], "column": issue.get("column"), "reason": why})


# ---------------------------------------------------------------------------
# One rule per issue type
# ---------------------------------------------------------------------------
def _missing_rule(issue, df, roles, type_by_col, skipped):
    column, count, percent = issue["column"], issue["count"], issue["percent"]
    role = roles.get(column, {})
    series = df[column]
    type_issue = type_by_col.get(column)

    if role.get("is_identifier") or role.get("is_key"):
        _skip(skipped, issue, f"'{column}' looks like an identifier. Empty IDs are never filled with made-up values.")
        return None

    is_date = pd.api.types.is_datetime64_any_dtype(series) or (
        type_issue is not None and type_issue.get("problem") == "date_as_text"
    )
    missing_settings = {"replace_kind": "missing_values"}
    if type_issue is not None and type_issue.get("problem") == "date_as_text":
        missing_settings["target_type"] = "datetime"

    if percent > DROP_COLUMN_THRESHOLD:
        reason = (f"'{column}' is empty in {count:,} rows ({percent:.0f}%), which is too little information to fill "
                  "reliably. Removing the column is the cleanest option; keep it if the few values it has matter to you.")
        return _make(issue, "drop_column", ["replace_custom", "keep"], reason, "high",
                     missing_settings, severity="high")

    if is_date:
        reason = f"'{column}' is a date column. Dates are not guessed, but you can enter a date to fill the {count:,} empty values yourself."
        return _make(issue, "keep", ["replace_custom"], reason, risk="medium",
                     settings=missing_settings)

    risk = "low" if percent <= 20 else "medium"
    numeric = numeric_view(series, type_issue)

    if numeric is not None and len(numeric) >= 1:
        skew = float(numeric.skew()) if len(numeric) >= 3 else 0.0
        if not np.isfinite(skew):      # a constant column has no skewness; NaN would break the JSON response
            skew = 0.0
        few_levels = numeric.nunique() <= DISCRETE_MAX_LEVELS
        settings = {"skewness": round(skew, 2), "distinct_values": int(numeric.nunique())}
        settings["replace_kind"] = "missing_values"

        if few_levels or abs(skew) > SKEW_LIMIT:
            value = compute_fill_value(series, "impute_median", type_issue)
            settings["preview_value"] = value
            if few_levels:
                reason = (f"{count:,} values ({percent:.1f}%) of '{column}' are empty. This column only takes a few "
                          f"different values, so the median ({_fmt(value)}) is a real value that occurs in your data.")
            else:
                reason = (f"{count:,} values ({percent:.1f}%) of '{column}' are empty. The values are lopsided, so the "
                          f"median ({_fmt(value)}) is a safer stand-in than the average.")
            return _make(issue, "impute_median", ["impute_mean", "replace_custom", "keep"], reason, risk, settings)

        value = compute_fill_value(series, "impute_mean", type_issue)
        settings["preview_value"] = value
        reason = (f"{count:,} values ({percent:.1f}%) of '{column}' are empty. The values are fairly even, so the "
                  f"average ({_fmt(value)}) is a fair stand-in.")
        return _make(issue, "impute_mean", ["impute_median", "replace_custom", "keep"], reason, risk, settings)

    # categorical / text
    counts = series.dropna().astype(str).value_counts()
    if counts.empty:
        reason = f"'{column}' has no values to learn from. You can enter a value yourself to fill its {count:,} empty cells."
        return _make(issue, "keep", ["replace_custom"], reason, risk,
                     {"replace_kind": "missing_values"})
    if role.get("unique_ratio", 0) >= NEAR_UNIQUE_RATIO:
        _skip(skipped, issue, f"'{column}' holds almost-unique text, so a typical value would be meaningless.")
        return None

    share = float(counts.iloc[0] / counts.sum())
    if share >= MODE_SHARE_MIN:
        reason = (f"{count:,} values ({percent:.1f}%) of '{column}' are empty. One value covers {share:.0%} of the "
                  "rows, so filling with it changes very little.")
        return _make(issue, "impute_mode", ["fill_unknown", "replace_custom", "keep"], reason, risk,
                     {"preview_value": str(counts.index[0]), "mode_share": round(share, 3), "replace_kind": "missing_values"})
    reason = (f"{count:,} values ({percent:.1f}%) of '{column}' are empty. No single value dominates, so guessing the "
              "most common one could mislead. Filling with 'Unknown' keeps them visible.")
    return _make(issue, "fill_unknown", ["impute_mode", "replace_custom", "keep"], reason, risk,
                 {"fill_value": "Unknown", "mode_share": round(share, 3), "replace_kind": "missing_values"})


def _duplicate_rows_rule(issue):
    reason = (f"{issue['count']:,} rows are exact copies of another row. Keeping one copy of each removes them "
              "without losing any information.")
    return _make(issue, "drop_duplicates", ["keep"], reason, "low")


def _duplicate_key_rule(issue, df, skipped):
    column = issue["column"]
    deduped = df.drop_duplicates()
    if not deduped[column].dropna().duplicated().any():
        _skip(skipped, issue, f"The repeated '{column}' values only come from exact duplicate rows, "
                              "so removing those rows fixes this too.")
        return None
    reason = (f"{issue['count']:,} rows share a value of '{column}' that should be unique, and removing exact "
              "duplicates would not fix it. This needs a human decision, so the rows are only marked for review.")
    return _make(issue, "flag", ["keep"], reason, "low", {"flag_column": f"{column}_needs_review"})


def _invalid_masks(df, checks) -> dict:
    """Row masks of the failed 'must not be negative' checks, to see which columns break on the same rows."""
    masks = {}
    for (kind, column), check in checks.items():
        if kind == "invalid_negative" and check.get("unexpected_count", 0) > 0 and column in df.columns:
            masks[column] = (df[column] < check.get("min_value", 0)).fillna(False)
    return masks


def _is_confident(check: dict, hint: dict) -> bool:
    """Both signals agree that a negative value is impossible (the column name, and the AI review if there is one)."""
    return check.get("confidence") == "high" and hint.get("non_negative") is not False


def _invalid_rule(issue, checks, hints, masks):
    column, count = issue["column"], issue["count"]
    check = checks.get(("invalid_negative", column), {})
    min_value = check.get("min_value", 0)

    partners = []
    mine = masks.get(column)
    if mine is not None and mine.any():
        for other, mask in masks.items():
            if other != column and (mask & mine).sum() / mine.sum() >= SHARED_ROWS_MIN_OVERLAP:
                partners.append(other)
    names = ", ".join(f"'{p}'" for p in partners)
    settings = {"min_value": min_value, "flag_column": f"{column}_needs_review", "same_rows_as": partners,
                "replace_kind": "invalid_values"}

    if _is_confident(check, hints.get(column, {})):
        reason = (f"{count:,} values in '{column}' are below {min_value}, which should be impossible. Making them "
                  "empty keeps wrong numbers out of your totals. Your original file is never changed.")
        if partners:
            reason += f" These are the same rows as the negative values in {names}."
        return _make(issue, "set_null", ["replace_custom", "flag", "keep"], reason, "medium", settings)

    explained_by = [p for p in partners
                    if _is_confident(checks.get(("invalid_negative", p), {}), hints.get(p, {}))]
    if explained_by:
        reason = (f"{count:,} values in '{column}' are below {min_value}. They sit on the same rows as the invalid "
                  f"values in {', '.join(repr(p) for p in explained_by)}, so they come from the same mistake. "
                  "Making them empty keeps them out of your totals.")
        return _make(issue, "set_null", ["replace_custom", "flag", "keep"], reason, "medium", settings)

    if check.get("confidence") == "high":
        reason = (f"{count:,} values in '{column}' are below {min_value}. The column name suggests that is impossible, "
                  "but negative values can be genuine here (for example refunds or returns), so they are only "
                  "marked for review.")
        return _make(issue, "flag", ["set_null", "replace_custom", "keep"], reason, "low", settings)

    reason = (f"Only {count:,} values in '{column}' are negative while almost everything else is {min_value} or "
              "higher. They are probably mistakes, but a negative can be a genuine entry such as a return, so they "
              "are only marked for review.")
    return _make(issue, "flag", ["set_null", "replace_custom", "keep"], reason, "low", settings)


def _outlier_rule(issue, outliers, roles):
    column, finding = issue["column"], outliers.get(issue["column"], {})
    lower, upper = finding.get("lower_bound"), finding.get("upper_bound")
    if lower is not None and lower < 0 and roles.get(column, {}).get("non_negative"):
        lower = 0.0  # "-17,902 to 26,728" makes no sense for a column that cannot be negative
    if lower is None:
        reason = (f"{issue['count']:,} values in '{column}' are far outside the normal range. They may be genuine "
                  "large transactions, so the safe default is to keep them.")
    else:
        reason = (f"{issue['count']:,} values in '{column}' fall far outside the normal range ({lower:,.2f} to "
                  f"{upper:,.2f}). They may be genuine large transactions, so the safe default is to keep them.")
    return _make(issue, "keep", ["cap_iqr", "remove", "replace_custom"], reason, "low",
                 {"lower_bound": lower, "upper_bound": upper, "count": issue["count"], "replace_kind": "outliers"})


def _text_rule(issue, texts):
    column, finding = issue["column"], texts.get(issue["column"], {})
    preview = [
        {"normalized": group["normalized"], "variants": [v["value"] for v in group["variants"]]}
        for group in finding.get("groups", [])[:3]
    ]
    reason = (f"'{column}' writes the same value in different ways, such as capital letters or extra spaces. "
              f"Standardizing fixes {issue['count']:,} rows, so totals per group become correct.")
    return _make(issue, "standardize_text", ["keep"], reason, "low",
                 {"method": "most_common_spelling", "preview": preview})


def _type_rule(issue, types):
    column, finding = issue["column"], types.get(issue["column"], {})
    if finding.get("problem") == "date_as_text":
        reason = (f"'{column}' holds dates stored as text. Converting them to real dates enables monthly trends "
                  "and comparisons.")
        return _make(issue, "convert_type", ["keep"], reason, "low", {"target_type": "datetime"})
    bad = int(finding.get("non_numeric_values", 0))
    reason = f"'{column}' holds numbers stored as text. Converting them enables sums and averages."
    if bad:
        reason += f" {bad:,} values are not numbers and would become empty."
    options = ["keep", "replace_custom"] if bad else ["keep"]
    return _make(issue, "convert_type", options, reason, "medium" if bad else "low",
                 {"target_type": "numeric", "non_numeric_values": bad,
                  "replace_kind": "type_mismatch" if bad else None})


def _placeholder_rule(issue, placeholders):
    column, finding = issue["column"], placeholders.get(issue["column"], {})
    reason = (f"{issue['count']:,} values in '{column}' are text such as N/A or a dash that usually means 'no value'. "
              "Treating them as empty lets them be counted and handled like other missing data. If they are real "
              "categories in your data, keep them.")
    return _make(issue, "replace_placeholders", ["replace_custom", "keep"], reason, "medium",
                 {"values": [v["value"] for v in finding.get("values", [])],
                  "replace_kind": "placeholder_values"})


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------
def build_recommendations(report: dict, df: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """Return (recommendations, skipped). `report` is the stored raw quality report."""
    details = report.get("details", {})
    roles = report.get("column_roles", {})
    hints = report.get("llm_hints") or {}
    checks = {(c["check"], c["column"]): c for c in report.get("checks", [])}
    outliers = {f["column"]: f for f in details.get("outliers", [])}
    texts = {f["column"]: f for f in details.get("text_inconsistency", [])}
    types = {f["column"]: f for f in details.get("type_issues", [])}
    placeholders = {f["column"]: f for f in details.get("placeholders", [])}
    invalid_masks = _invalid_masks(df, checks)

    recommendations, skipped = [], []
    for issue in report.get("issues", []):  # already sorted: most severe first
        kind, column = issue["type"], issue.get("column")
        if column is not None and column not in df.columns:
            _skip(skipped, issue, f"Column '{column}' is not in the stored data.")
            continue

        rec = None
        if kind == "missing_values":
            rec = _missing_rule(issue, df, roles, types, skipped)
        elif kind == "duplicate_rows":
            rec = _duplicate_rows_rule(issue)
        elif kind == "duplicate_key":
            rec = _duplicate_key_rule(issue, df, skipped)
        elif kind == "invalid_values":
            rec = _invalid_rule(issue, checks, hints, invalid_masks)
        elif kind == "outliers":
            rec = _outlier_rule(issue, outliers, roles)
        elif kind == "text_inconsistency":
            rec = _text_rule(issue, texts)
        elif kind == "type_mismatch":
            rec = _type_rule(issue, types)
        elif kind == "placeholder_values":
            rec = _placeholder_rule(issue, placeholders)
        else:
            _skip(skipped, issue, f"No cleaning rule exists for '{kind}' yet.")

        if rec:
            recommendations.append(rec)
    return recommendations, skipped


# ---------------------------------------------------------------------------
# LLM wording (text only: it can never change an action or a number)
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT = (
    "You write short explanations of data-cleaning suggestions for small business owners who are not technical. "
    "You never change the suggested action and never invent facts. Reply with JSON only."
)

_INSTRUCTIONS = """For each item write a new "reason": 1 or 2 plain sentences that say what is wrong in the column and
what the suggested action does to the data. Rules:
- Use ONLY the numbers that appear in "facts", copied exactly as written. Add no other numbers.
- Do not mention technical terms such as IQR, imputation, null, or skewness.
- Do not say the action is mandatory; the owner decides.
Return exactly: {"reasons": [{"id": "...", "reason": "..."}]}

Items:
"""


def _numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


def improve_reasons_with_llm(recommendations: list[dict]) -> int:
    """
    Rewrite `reason` in place for the given recommendations. Returns how many were rewritten.
    Any failure leaves the template reasons untouched.
    """
    if not recommendations:
        return 0

    from llm import LLMError, ask_llm_json

    # Names, actions and counts only. Raw cell values are never sent.
    items = [
        {"id": f"r{i}", "action": rec["action"], "column": rec["column_name"], "facts": rec["reason"]}
        for i, rec in enumerate(recommendations)
    ]
    try:
        answer = ask_llm_json(
            _SYSTEM_PROMPT,
            _INSTRUCTIONS + json.dumps(items, ensure_ascii=False),
            temperature=0.2,
            purpose="cleaning_reasons",
        )
    except LLMError as exc:
        logger.warning("AI wording unavailable, keeping template reasons: %s", exc)
        return 0
    except Exception:
        logger.exception("AI wording failed, keeping template reasons")
        return 0

    entries = answer.get("reasons") if isinstance(answer, dict) else answer
    if not isinstance(entries, list):
        return 0

    by_id = {item["id"]: rec for item, rec in zip(items, recommendations)}
    updated = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        rec, text = by_id.get(entry.get("id")), entry.get("reason")
        if rec is None or not isinstance(text, str):
            continue
        text = text.strip()
        if not REASON_MIN_LEN <= len(text) <= REASON_MAX_LEN:
            continue
        if not _numbers(text) <= _numbers(rec["params"]["template_reason"]):
            logger.warning("AI wording for '%s' contained a new number: rejected.", rec["column_name"])
            continue
        rec["reason"] = text
        updated += 1
    logger.info("AI rewrote %d of %d cleaning reasons", updated, len(recommendations))
    return updated
