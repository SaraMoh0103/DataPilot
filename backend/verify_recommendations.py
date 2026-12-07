"""Checks the recommendation engine against a table whose problems are known."""
import sys

import numpy as np
import pandas as pd
import polars as pl

from cleaning.recommendations import build_recommendations, improve_reasons_with_llm
from profiling.profiler import profile_dataset
from profiling.quality_checks import build_quality_report


def make_table() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    n = 600
    df = pd.DataFrame({
        "order_id": [f"ORD-{i:06d}" for i in range(n)],
        "order_date": pd.date_range("2026-01-01", periods=n, freq="6h").strftime("%Y-%m-%d"),  # dates as text
        "region": rng.choice(["Cairo", "Alexandria", "Delta"], n, p=[0.5, 0.3, 0.2]),
        "quantity": rng.integers(1, 10, n),
        "unit_price": rng.normal(100, 15, n).round(2),
        "customer_age": rng.integers(18, 70, n).astype(float),
        "discount": rng.exponential(0.05, n).round(3),           # lopsided -> median
        "notes": rng.choice(["ok", "late", "gift"], n),
    })
    df.loc[rng.choice(n, 48, replace=False), "customer_age"] = np.nan   # 8% missing, even -> mean
    df.loc[rng.choice(n, 30, replace=False), "discount"] = np.nan       # 5% missing, lopsided -> median
    df.loc[rng.choice(n, 420, replace=False), "notes"] = np.nan         # 70% missing -> drop column
    df.loc[[5, 6], "quantity"] = -1                                     # impossible negatives
    df.loc[[10, 11, 12], "unit_price"] = 50000.0                        # extreme outliers
    df.loc[20:29, "region"] = "cairo"                                   # inconsistent spelling
    df.loc[30:34, "region"] = "CAIRO "
    return pd.concat([df, df.iloc[:20]], ignore_index=True)             # 20 exact duplicate rows


failures = 0


def check(label: str, condition: bool) -> None:
    global failures
    print(("PASS  " if condition else "FAIL  ") + label)
    failures += 0 if condition else 1


df = make_table()
profile = profile_dataset(pl.from_pandas(df))
report = build_quality_report(df, profile, llm_hints=None)
recs, skipped = build_recommendations(report, df)
by_issue = {r["params"]["issue_id"]: r for r in recs}

print(f"\n{len(recs)} recommendations, {len(skipped)} skipped\n")
for r in recs:
    print(f"  [{r['severity']:<6}] {r['params']['issue_id']:<28} -> {r['action']:<18} (risk {r['params']['risk']})")
for s in skipped:
    print(f"  skipped {s['issue_id']:<24} {s['reason']}")
print()

check("customer_age (even values) -> impute_mean", by_issue.get("missing:customer_age", {}).get("action") == "impute_mean")
check("discount (lopsided values) -> impute_median", by_issue.get("missing:discount", {}).get("action") == "impute_median")
check("notes (70% empty) -> drop_column", by_issue.get("missing:notes", {}).get("action") == "drop_column")
check("duplicate rows -> drop_duplicates", by_issue.get("duplicate_rows", {}).get("action") == "drop_duplicates")
check("region spelling -> standardize_text", by_issue.get("text:region", {}).get("action") == "standardize_text")
check("negative quantity -> set_null", by_issue.get("invalid:quantity", {}).get("action") == "set_null")
check("unit_price outliers -> keep, with cap_iqr and remove offered",
      by_issue.get("outliers:unit_price", {}).get("action") == "keep"
      and {"cap_iqr", "remove"} <= {o["action"] for o in by_issue["outliers:unit_price"]["params"]["options"]})
check("order_id is never imputed", not any(r["column_name"] == "order_id" and r["action"].startswith(("impute", "fill")) for r in recs))
check("order_id duplicate key skipped (fixed by drop_duplicates)", any(s["issue_id"] == "duplicate_key:order_id" for s in skipped))
check("order_date stored as text -> convert_type", by_issue.get("type:order_date", {}).get("action") == "convert_type")
check("every recommendation lists its own action as an option",
      all(r["action"] in [o["action"] for o in r["params"]["options"]] for r in recs))

if "--llm" in sys.argv:
    print("\nAsking the LLM to rewrite the reasons...")
    before = {r["params"]["issue_id"]: r["reason"] for r in recs}
    updated = improve_reasons_with_llm(recs)
    print(f"{updated} of {len(recs)} rewritten\n")
    for r in recs[:3]:
        print("BEFORE:", before[r["params"]["issue_id"]])
        print("AFTER: ", r["reason"], "\n")
    check("LLM never changed an action", all(r["action"] == r["params"]["recommended_action"] for r in recs))

print(f"\n{'ALL CHECKS PASSED' if not failures else str(failures) + ' CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)