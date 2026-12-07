"""
Runs the REAL pipeline (profiler -> quality report -> recommendations) on a different kind of dataset (HR data)
with problems the sales demo does not have. Lines marked REVIEW are printed for you to read, not asserted.
"""
import json
import string
import sys

import numpy as np
import pandas as pd
import polars as pl

from cleaning.recommendations import build_recommendations
from profiling.profiler import profile_dataset
from profiling.quality_checks import build_quality_report


def make_hr_table(seed: int = 7, n: int = 800) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    letters = list(string.ascii_lowercase)
    df = pd.DataFrame({
        "employee_id": np.arange(1001, 1001 + n),                                        # sequential key
        "hire_date": pd.date_range("2019-01-01", periods=n, freq="2D").strftime("%Y-%m-%d"),  # dates stored as text
        "department": rng.choice(["Sales", "Engineering", "HR", "Finance"], n, p=[0.4, 0.3, 0.1, 0.2]),
        "salary": rng.normal(9000, 2500, n).round(0),                                    # whole numbers
        "salary_text": [f"{int(v):,}" for v in rng.normal(9000, 2500, n)],               # numbers as text with commas
        "rating": rng.integers(1, 6, n).astype(float),                                   # 1-5, few levels
        "overtime_hours": rng.poisson(3, n).astype(float) ** 2,                          # lopsided whole numbers
        "net_change": rng.normal(0, 500, n).round(1),                                    # signed: negatives are normal
        "status": rng.choice(["active", "on leave"], n, p=[0.9, 0.1]),
        "is_remote": rng.choice([True, False], n).astype(object),
        "country": ["Egypt"] * n,                                                        # constant column
        "middle_name": [None] * n,                                                       # completely empty
        "notes": ["".join(rng.choice(letters, 14)) for _ in range(n)],                   # free text, all different
    })
    df.loc[rng.choice(n, 40, replace=False), "salary"] = np.nan                          # 5% missing
    df.loc[rng.choice(n, 30, replace=False), "salary_text"] = None
    df.loc[rng.choice(n, 50, replace=False), "rating"] = np.nan
    df.loc[rng.choice(n, 24, replace=False), "is_remote"] = None
    df.loc[rng.choice(n, 16, replace=False), "country"] = None
    df.loc[rng.choice(n, 320, replace=False), "notes"] = None                            # 40% missing free text
    df.loc[[10, 11], "salary"] = [-9000.0, -12000.0]                                     # impossible negatives
    df.loc[rng.choice(n, 60, replace=False), "department"] = "  sales "                  # spelling variants
    df.loc[rng.choice(n, 40, replace=False), "department"] = "ENGINEERING"
    df.loc[rng.choice(n, 70, replace=False), "status"] = rng.choice(["N/A", "-", "unknown"], 70)  # placeholders
    return pd.concat([df, df.iloc[:15]], ignore_index=True)                              # 15 exact duplicates


failures = 0


def check(label: str, condition: bool) -> None:
    global failures
    print(("PASS    " if condition else "FAIL    ") + label)
    failures += 0 if condition else 1


df = make_hr_table()
print(f"Dataset: {df.shape[0]} rows x {df.shape[1]} columns\n")

try:
    profile = profile_dataset(pl.from_pandas(df))
    report = build_quality_report(df, profile, llm_hints=None)
except Exception as exc:  # a crash here is itself the finding
    print("FAIL    the pipeline crashed before recommendations:", repr(exc))
    raise

recs, skipped = build_recommendations(report, df)
by_issue = {r["params"]["issue_id"]: r for r in recs}

print("Quality score:", report["score"], "| issues:", report["summary"]["issue_count"])
for r in recs:
    s = r["params"]["settings"]
    extra = f" fill={s['preview_value']}" if "preview_value" in s else ""
    print(f"  [{r['severity']:<6}] {r['params']['issue_id']:<26} -> {r['action']:<20} risk={r['params']['risk']}{extra}")
for s in skipped:
    print(f"  skipped {s['issue_id']:<24} {s['reason']}")
print()

# ---- asserted: these follow directly from the rules
try:
    json.dumps(recs, allow_nan=False)
    check("recommendations are JSON-safe (no NaN, no numpy types)", True)
except (TypeError, ValueError) as exc:
    check(f"recommendations are JSON-safe: {exc}", False)

check("empty column -> drop_column", by_issue.get("missing:middle_name", {}).get("action") == "drop_column")
check("1-5 rating -> median, filled with a level that exists",
      by_issue.get("missing:rating", {}).get("action") == "impute_median"
      and by_issue["missing:rating"]["params"]["settings"]["preview_value"] in (1, 2, 3, 4, 5))
check("whole-number salary is filled with a whole number",
      float(by_issue.get("missing:salary", {}).get("params", {}).get("settings", {}).get("preview_value", 0.5)).is_integer())
check("negative salary -> set_null", by_issue.get("invalid:salary", {}).get("action") == "set_null")
check("signed column 'net_change' gets no invalid-value recommendation", "invalid:net_change" not in by_issue)
check("constant column with gaps -> impute_mode 'Egypt'",
      by_issue.get("missing:country", {}).get("action") == "impute_mode"
      and by_issue["missing:country"]["params"]["settings"].get("preview_value") == "Egypt")
check("employee_id is never imputed or filled", not any(r["column_name"] == "employee_id" and r["action"].startswith(("impute", "fill")) for r in recs))
check("free-text 'notes' gets no fill recommendation", "missing:notes" not in by_issue)
check("department spelling -> standardize_text", by_issue.get("text:department", {}).get("action") == "standardize_text")
check("exact duplicates -> drop_duplicates", by_issue.get("duplicate_rows", {}).get("action") == "drop_duplicates")

# ---- printed for you to judge (these depend on how your profiler classifies things)
def show(label: str, issue_id: str) -> None:
    rec = by_issue.get(issue_id)
    print(f"REVIEW  {label:<34} " + (f"{rec['action']}  ({rec['reason'][:90]}...)" if rec else "no recommendation"))

show("hire_date stored as text", "type:hire_date")
show("salary_text (numbers as text)", "type:salary_text")
show("status placeholders (N/A, -)", "placeholder:status")
show("overtime_hours (lopsided ints)", "outliers:overtime_hours")
show("is_remote (True/False gaps)", "missing:is_remote")
show("salary_text empty cells", "missing:salary_text")

print(f"\n{'ALL CHECKS PASSED' if not failures else str(failures) + ' CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)