import json
import logging
import os
import re
import time

import numpy as np
import pandas as pd

from profiling.column_semantics import decide_column_roles, is_text_series
from utils import deep_json_safe

# GX sends anonymous usage statistics by default; switch that off before GX is imported.
os.environ.setdefault("GX_ANALYTICS_ENABLED", "false")

logger = logging.getLogger("datapilot.quality")

FENCE_FACTOR = 3.0         # a value is an outlier only if it is beyond Q1 - 3*IQR or Q3 + 3*IQR ("far outside")
MAX_EXAMPLES = 5
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# Text that usually stands for "no value".
PLACEHOLDER_VALUES = {
    "n/a", "na", "n.a.", "#n/a", "null", "none", "nil", "nan", "-", "--", "?", "unknown",
    "missing", "not available", "undefined", "blank", "(blank)",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _unique_examples(values, limit: int = MAX_EXAMPLES) -> list:
    """First few distinct, non-empty values, in their original order."""
    seen, result = set(), []
    for value in values:
        if value is None or (isinstance(value, float) and np.isnan(value)):
            continue
        key = repr(value)
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
        if len(result) == limit:
            break
    return result


def _records(frame: pd.DataFrame) -> list[dict]:
    cleaned = frame.astype(object).where(frame.notna(), None)
    return deep_json_safe(cleaned.to_dict(orient="records"))


# ---------------------------------------------------------------------------
# Step 1: the rule list (shared by both engines), driven by the column roles
# ---------------------------------------------------------------------------
def build_expectations(df: pd.DataFrame, roles: dict) -> list[dict]:
    specs = []
    for column in df.columns:
        role = roles.get(column, {})
        specs.append({"check": "missing", "column": column})
        if role.get("non_negative"):
            specs.append(
                {"check": "invalid_negative", "column": column, "min_value": 0, "confidence": role["non_negative"]}
            )
        if role.get("is_key"):
            specs.append({"check": "duplicate_key", "column": column})
    return specs


def _result_row(spec: dict, element_count: int, unexpected_count: int, examples: list) -> dict:
    element_count, unexpected_count = int(element_count), int(unexpected_count)
    row = {
        "check": spec["check"],
        "column": spec["column"],
        "passed": unexpected_count == 0,
        "element_count": element_count,
        "unexpected_count": unexpected_count,
        "unexpected_percent": round(unexpected_count / element_count * 100, 4) if element_count else 0.0,
        "examples": deep_json_safe(_unique_examples(examples)),
    }
    if "min_value" in spec:
        row["min_value"] = spec["min_value"]
    if "confidence" in spec:
        row["confidence"] = spec["confidence"]
    return row


# ---------------------------------------------------------------------------
# Step 2a: the Great Expectations engine
# ---------------------------------------------------------------------------
def _make_gx_expectation(gx, spec: dict):
    column = spec["column"]
    if spec["check"] == "missing":
        return gx.expectations.ExpectColumnValuesToNotBeNull(column=column)
    if spec["check"] == "invalid_negative":
        return gx.expectations.ExpectColumnValuesToBeBetween(column=column, min_value=spec["min_value"])
    if spec["check"] == "duplicate_key":
        return gx.expectations.ExpectColumnValuesToBeUnique(column=column)
    raise ValueError(f"Unknown check: {spec['check']}")


def run_with_gx(df: pd.DataFrame, specs: list[dict]) -> list[dict]:
    import great_expectations as gx  # imported here so a GX problem cannot stop the whole app

    # An "ephemeral" context lives only in memory: no files or folders are created.
    context = gx.get_context(mode="ephemeral")
    try:  # switch off the "Calculating Metrics" progress bars that flood the terminal
        from great_expectations.data_context.types.base import ProgressBarsConfig

        context.variables.progress_bars = ProgressBarsConfig(globally=False, metric_calculations=False)
    except Exception:
        logger.debug("Could not disable GX progress bars; continuing with them on.")

    data_source = context.data_sources.add_pandas("datapilot_pandas")
    asset = data_source.add_dataframe_asset(name="dataset")
    batch_definition = asset.add_batch_definition_whole_dataframe("whole_dataframe")
    batch = batch_definition.get_batch(batch_parameters={"dataframe": df})

    results = []
    for spec in specs:
        validation = batch.validate(_make_gx_expectation(gx, spec))
        details = validation.result or {}
        examples = [] if spec["check"] == "missing" else details.get("partial_unexpected_list", [])
        results.append(
            _result_row(
                spec,
                element_count=details.get("element_count", len(df)),
                unexpected_count=details.get("unexpected_count", 0) or 0,
                examples=examples,
            )
        )
    return results


# ---------------------------------------------------------------------------
# Step 2b: the same rules in plain Pandas (fallback and cross-check)
# ---------------------------------------------------------------------------
def run_with_pandas(df: pd.DataFrame, specs: list[dict]) -> list[dict]:
    results = []
    for spec in specs:
        series = df[spec["column"]]
        if spec["check"] == "missing":
            unexpected, examples = int(series.isna().sum()), []
        elif spec["check"] == "invalid_negative":
            bad = series[series < spec["min_value"]]
            unexpected, examples = len(bad), bad.tolist()
        elif spec["check"] == "duplicate_key":
            values = series.dropna()
            repeated = values[values.duplicated(keep=False)]
            unexpected, examples = len(repeated), repeated.tolist()
        else:
            raise ValueError(f"Unknown check: {spec['check']}")
        results.append(_result_row(spec, element_count=len(df), unexpected_count=unexpected, examples=examples))
    return results


# ---------------------------------------------------------------------------
# Step 3: the detectors (problems that are not simple rules)
# ---------------------------------------------------------------------------
def detect_duplicate_rows(df: pd.DataFrame) -> dict:
    extra_copies = int(df.duplicated().sum())  # rows you would remove, keeping one copy
    involved = df[df.duplicated(keep=False)]   # every row that has a twin
    return {
        "duplicate_rows": extra_copies,
        "rows_involved": int(len(involved)),
        "examples": _records(involved.head(4)),
    }


def detect_outliers(df: pd.DataFrame, profile: dict, roles: dict) -> tuple[list[dict], dict]:
    """
    IQR method with a wide fence (FENCE_FACTOR x IQR), so only values far from the rest are flagged.
    Returns (findings, row masks of the flagged values, used by the score).
    """
    findings, masks = [], {}
    for info in profile["columns"]:
        column = info["name"]
        if (
            info["kind"] != "numeric"
            or roles.get(column, {}).get("is_identifier")
            or not pd.api.types.is_numeric_dtype(df[column])
        ):
            continue

        values = df[column]
        non_null = values.dropna()
        if non_null.empty:
            continue

        q1, q3 = non_null.quantile(0.25), non_null.quantile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            continue  # almost every value is identical, so "unusual" has no meaning

        lower, upper = q1 - FENCE_FACTOR * iqr, q3 + FENCE_FACTOR * iqr
        mask = (values < lower) | (values > upper)  # missing values compare as False
        count = int(mask.sum())
        if count == 0:
            continue
        masks[column] = mask

        flagged = values[mask]
        farthest = (flagged - non_null.median()).abs().sort_values(ascending=False).index[:MAX_EXAMPLES]
        findings.append(
            {
                "column": column,
                "outlier_count": count,
                "percent": round(count / len(non_null) * 100, 2),
                "lower_bound": float(lower),
                "upper_bound": float(upper),
                "examples": flagged.loc[farthest].tolist(),
            }
        )
    return findings, masks


def detect_text_inconsistency(df: pd.DataFrame, profile: dict) -> list[dict]:
    """Different spellings of the same value ("Cairo", "cairo", "CAIRO ")."""
    findings = []
    for info in profile["columns"]:
        column = info["name"]
        if info["kind"] != "categorical" or not is_text_series(df[column]):
            continue

        counts = df[column].dropna().astype(str).value_counts()
        if counts.empty:
            continue

        grouped: dict[str, list[tuple[str, int]]] = {}
        for value, count in counts.items():
            key = re.sub(r"\s+", " ", value.strip()).lower()
            grouped.setdefault(key, []).append((value, int(count)))

        groups, rows_to_fix = [], 0
        for key, members in grouped.items():
            if len(members) < 2:
                continue
            members.sort(key=lambda member: -member[1])
            rows_to_fix += sum(count for _, count in members[1:])  # everything except the most common spelling
            groups.append(
                {
                    "normalized": key,
                    "variants": [
                        {"value": value, "display": json.dumps(value, ensure_ascii=False), "count": count}
                        for value, count in members
                    ],
                }
            )

        if groups:
            findings.append(
                {
                    "column": column,
                    "raw_unique": int(len(counts)),
                    "normalized_unique": int(len(grouped)),
                    "rows_to_fix": rows_to_fix,
                    "groups": groups[:10],
                }
            )
    return findings


def detect_type_issues(df: pd.DataFrame, profile: dict, roles: dict) -> list[dict]:
    """Dates or numbers that are stored as text."""
    findings = []
    for info in profile["columns"]:
        column = info["name"]
        if info["kind"] == "datetime" and info["stored_as_text"]:
            findings.append(
                {
                    "column": column,
                    "problem": "date_as_text",
                    "count": info["non_null_count"],
                    "non_numeric_values": 0,
                    "examples": _unique_examples(df[column].dropna().tolist()),
                }
            )
        elif (
            info["kind"] in ("categorical", "text")
            and is_text_series(df[column])
            and not roles.get(column, {}).get("is_identifier")
        ):
            text = df[column].dropna().astype(str)
            if text.empty:
                continue
            if text.str.strip().str.match(r"^0\d").any():
                continue  # leading zeros ("0100123456") mean a code, not a quantity
            cleaned = text.str.replace(",", "", regex=False).str.strip()
            numbers = pd.to_numeric(cleaned, errors="coerce")
            if float(numbers.notna().mean()) >= 0.9:
                bad = text[numbers.isna()]
                findings.append(
                    {
                        "column": column,
                        "problem": "number_as_text",
                        "count": int(len(text)),
                        "non_numeric_values": int(len(bad)),
                        "examples": _unique_examples(bad.tolist()),
                    }
                )
    return findings


def detect_placeholders(df: pd.DataFrame, profile: dict, skip: set) -> list[dict]:
    """Text such as "N/A", "-" or "unknown" that stands in for a missing value."""
    findings = []
    for info in profile["columns"]:
        column = info["name"]
        if column in skip or info["kind"] not in ("categorical", "text") or not is_text_series(df[column]):
            continue
        text = df[column].dropna().astype(str)
        if text.empty:
            continue
        normalized = text.str.strip().str.lower()
        mask = normalized.isin(PLACEHOLDER_VALUES) | (normalized == "")
        count = int(mask.sum())
        if count == 0:
            continue
        findings.append(
            {
                "column": column,
                "count": count,
                "values": [
                    {"value": value, "count": int(n)} for value, n in text[mask].value_counts().head(MAX_EXAMPLES).items()
                ],
            }
        )
    return findings


# ---------------------------------------------------------------------------
# Step 4: turn everything into one readable issue list
# ---------------------------------------------------------------------------
def _missing_severity(percent: float) -> str:
    if percent > 30:
        return "high"
    if percent >= 5:
        return "medium"
    return "low"


def _duplicate_severity(percent: float) -> str:
    if percent > 5:
        return "high"
    if percent >= 1:
        return "medium"
    return "low"


def _issue(issue_id, issue_type, column, severity, count, percent, title, detail, examples, source) -> dict:
    return {
        "id": issue_id,
        "type": issue_type,
        "column": column,
        "severity": severity,
        "count": int(count),
        "percent": percent,
        "title": title,
        "detail": detail,
        "examples": deep_json_safe(examples),
        "source": source,
    }


def _build_issues(n_rows, checks, duplicates, outliers, text_findings, type_findings, placeholders, source) -> list[dict]:
    def pct(count):
        return round(count / n_rows * 100, 2) if n_rows else 0.0

    issues = []

    for row in checks:
        count, column = row["unexpected_count"], row["column"]
        if count == 0:
            continue
        percent = pct(count)
        if row["check"] == "missing":
            issues.append(_issue(
                f"missing:{column}", "missing_values", column, _missing_severity(percent), count, percent,
                f"{column}: {count:,} missing values ({percent:.1f}%)",
                "Empty cells. Depending on the column, they can be filled with a typical value or left as they are.",
                [], source,
            ))
        elif row["check"] == "invalid_negative" and row.get("confidence") == "suspected":
            issues.append(_issue(
                f"invalid:{column}", "invalid_values", column, "low", count, percent,
                f"{column}: {count:,} unusual negative values",
                "Almost every value in this column is zero or higher, so these few negative values are probably "
                "mistakes. Please review them.",
                row["examples"], source,
            ))
        elif row["check"] == "invalid_negative":
            issues.append(_issue(
                f"invalid:{column}", "invalid_values", column, "high" if percent > 1 else "medium", count, percent,
                f"{column}: {count:,} values below {row['min_value']}",
                "This kind of column should not contain negative numbers. These values are probably data-entry mistakes.",
                row["examples"], source,
            ))
        elif row["check"] == "duplicate_key":
            issues.append(_issue(
                f"duplicate_key:{column}", "duplicate_key", column,
                max(_duplicate_severity(percent), "medium", key=lambda s: -SEVERITY_ORDER[s]),
                count, percent,
                f"{column}: {count:,} rows share a value that should be unique",
                "Every row should have its own value in this column. Repeated values usually mean duplicated records.",
                row["examples"], source,
            ))

    if duplicates["duplicate_rows"] > 0:
        count = duplicates["duplicate_rows"]
        percent = pct(count)
        issues.append(_issue(
            "duplicate_rows", "duplicate_rows", None, _duplicate_severity(percent), count, percent,
            f"{count:,} duplicate rows ({percent:.1f}%)",
            "Rows that are exact copies of another row. Keeping one copy of each would remove this many rows.",
            duplicates["examples"], "pandas",
        ))

    for finding in outliers:
        column, count = finding["column"], finding["outlier_count"]
        issues.append(_issue(
            # outliers are kept by default, so they are "low" unless they affect 5% or more of the values
            # (a share that large points to mixed or broken data, not a few stray values)
            f"outliers:{column}", "outliers", column, "medium" if finding["percent"] >= 5 else "low", count, finding["percent"],
            f"{column}: {count:,} values far outside the normal range ({finding['percent']:.1f}%)",
            f"Values outside {finding['lower_bound']:,.2f} to {finding['upper_bound']:,.2f} "
            f"(more than {FENCE_FACTOR:g} x IQR beyond the middle half of the data). They are flagged for review and "
            "never deleted automatically, because an unusual value can be a genuine transaction.",
            finding["examples"], "pandas",
        ))

    for finding in text_findings:
        column, count = finding["column"], finding["rows_to_fix"]
        percent = pct(count)
        shown = [v["display"] for group in finding["groups"] for v in group["variants"]][:MAX_EXAMPLES]
        issues.append(_issue(
            f"text:{column}", "text_inconsistency", column, "medium" if percent >= 1 else "low", count, percent,
            f"{column}: {finding['raw_unique']} spellings for {finding['normalized_unique']} distinct values",
            "The same value is written in different ways (capital letters or extra spaces). "
            f"Standardizing the text would fix {count:,} rows.",
            shown, "pandas",
        ))

    for finding in type_findings:
        column = finding["column"]
        if finding["problem"] == "date_as_text":
            title = f"{column}: dates are stored as text"
            detail = "Converting this column to a real date type enables trends and monthly comparisons."
        else:
            title = f"{column}: numbers are stored as text"
            detail = "Converting this column to numbers enables sums and averages."
            if finding["non_numeric_values"]:
                detail += f" {finding['non_numeric_values']:,} values are not numbers and need review."
        issues.append(_issue(
            f"type:{column}", "type_mismatch", column, "medium", finding["count"], pct(finding["count"]),
            title, detail, finding["examples"], "pandas",
        ))

    for finding in placeholders:
        column, count = finding["column"], finding["count"]
        percent = pct(count)
        issues.append(_issue(
            f"placeholder:{column}", "placeholder_values", column, "medium" if percent >= 5 else "low", count, percent,
            f"{column}: {count:,} values that look like empty placeholders ({percent:.1f}%)",
            "Text such as N/A, - or unknown usually stands for a missing value. They are not counted as missing "
            "yet. If they are real categories in your data, you can ignore this.",
            [f"{v['value']!r} x{v['count']}" for v in finding["values"]], "pandas",
        ))

    issues.sort(key=lambda item: (SEVERITY_ORDER[item["severity"]], -item["count"]))
    return issues


# ---------------------------------------------------------------------------
# Step 5: the report and the score
# ---------------------------------------------------------------------------
def _rating(score: float, issues_by_severity: dict) -> str:
    # The score is mostly "share of filled cells", so it stays high even for messy data.
    # The rating therefore also looks at the issues found, so dirty data can never be called "Excellent".
    if issues_by_severity["high"] or score < 85:
        return "Needs attention"
    if issues_by_severity["medium"] or score < 95:
        return "Fair"
    if issues_by_severity["low"] or score < 99:
        return "Good"
    return "Excellent"


def build_quality_report(df: pd.DataFrame, profile: dict, llm_hints: dict | None = None) -> dict:
    started = time.perf_counter()
    n_rows, n_cols = df.shape

    # Decide what each column is (key? identifier? never negative?) from the data, plus optional AI hints.
    roles = decide_column_roles(df, profile, llm_hints)
    specs = build_expectations(df, roles)

    # Rules: Great Expectations first, plain Pandas if GX is unavailable.
    gx_started = time.perf_counter()
    try:
        checks, engine = run_with_gx(df, specs), "great_expectations"
    except Exception:
        logger.exception("Great Expectations failed; running the same checks with Pandas instead.")
        checks, engine = run_with_pandas(df, specs), "pandas_fallback"
    validation_ms = int((time.perf_counter() - gx_started) * 1000)

    duplicates = detect_duplicate_rows(df)
    outliers, outlier_masks = detect_outliers(df, profile, roles)
    text_findings = detect_text_inconsistency(df, profile)
    type_findings = detect_type_issues(df, profile, roles)
    number_text_columns = {f["column"] for f in type_findings if f["problem"] == "number_as_text"}
    placeholders = detect_placeholders(df, profile, skip=number_text_columns)

    # Row-level flags used by the score. Only high-confidence negative checks count;
    # "suspected" ones are listed for review but do not change the score.
    missing_cells = int(df.isna().sum().sum())
    rows_with_missing = int(df.isna().any(axis=1).sum())
    flagged = pd.Series(False, index=df.index)
    for mask in outlier_masks.values():
        flagged |= mask
    invalid_cells = 0
    for row in checks:
        if row["check"] == "invalid_negative" and row["unexpected_count"] > 0 and row.get("confidence") == "high":
            invalid_mask = df[row["column"]] < row["min_value"]
            flagged |= invalid_mask
            invalid_cells += int(invalid_mask.sum())
    rows_flagged = int(flagged.sum())

    # Completeness = share of cells that are filled, so one mostly-empty column cannot zero the whole score.
    completeness = 1 - missing_cells / max(n_rows * n_cols, 1)
    uniqueness = 1 - duplicates["duplicate_rows"] / max(n_rows, 1)
    validity = 1 - rows_flagged / max(n_rows, 1)
    score = round(100 * (0.4 * completeness + 0.3 * uniqueness + 0.3 * validity), 1)

    issues = _build_issues(n_rows, checks, duplicates, outliers, text_findings, type_findings, placeholders, engine)
    issues_by_severity = {
        level: sum(1 for issue in issues if issue["severity"] == level) for level in ("high", "medium", "low")
    }

    report = {
        "score": score,
        "rating": _rating(score, issues_by_severity),
        "sub_scores": {
            "completeness": round(completeness * 100, 1),
            "uniqueness": round(uniqueness * 100, 1),
            "validity": round(validity * 100, 1),
        },
        "summary": {
            "n_rows": n_rows,
            "n_cols": n_cols,
            "missing_cells": missing_cells,
            "rows_with_missing": rows_with_missing,
            "duplicate_rows": duplicates["duplicate_rows"],
            "rows_with_invalid_or_extreme_values": rows_flagged,
            "invalid_cells": invalid_cells,
            "issue_count": len(issues),
            "issues_by_severity": issues_by_severity,
        },
        "issues": issues,
        "checks": checks,
        "column_roles": roles,
        "llm_hints": llm_hints,   # saved so the same dataset always gets the same rules
        "details": {
            "duplicates": duplicates,
            "outliers": outliers,
            "text_inconsistency": text_findings,
            "type_issues": type_findings,
            "placeholders": placeholders,
        },
        "engine": {
            "validation": engine,
            "validation_ms": validation_ms,
            "ai_hints": "used" if llm_hints else "not_used",
            "total_ms": int((time.perf_counter() - started) * 1000),
        },
    }
    return deep_json_safe(report)