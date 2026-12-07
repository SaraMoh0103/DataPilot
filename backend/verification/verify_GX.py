import json
import sys
from pathlib import Path

import polars as pl

from ingestion.reader import read_file
from profiling.column_semantics import decide_column_roles, request_llm_hints
from profiling.profiler import profile_dataset
from profiling.quality_checks import (
    build_expectations,
    build_quality_report,
    run_with_gx,
    run_with_pandas,
)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    use_llm = "--llm" in sys.argv
    if not args:
        print("Usage: python verify_b4.py <path to csv> [path to planted_issues.json] [--llm]")
        return 2

    csv_path = Path(args[0])
    planted_path = Path(args[1]) if len(args) > 1 else None

    df_polars: pl.DataFrame = read_file(csv_path)
    profile = profile_dataset(df_polars)
    df = df_polars.to_pandas()

    hints = request_llm_hints(df, profile) if use_llm else None
    if use_llm:
        print(f"AI hints: {'received for ' + str(len(hints)) + ' columns' if hints else 'NOT available (data evidence only)'}\n")

    roles = decide_column_roles(df, profile, hints)
    specs = build_expectations(df, roles)
    print(f"File: {csv_path.name}  |  {df.shape[0]:,} rows x {df.shape[1]} columns  |  {len(specs)} rules\n")

    # 0) Column roles
    print("=== 0. What the program decided about each column ===")
    print(f"{'column':<20}{'key':<6}{'identifier':<12}{'non-negative':<14}format")
    for name, role in roles.items():
        print(f"{name:<20}{str(role['is_key']):<6}{str(role['is_identifier']):<12}{str(role['non_negative']):<14}{role['format'] or ''}")
    for name, role in roles.items():
        for reason in role["reasons"]:
            print(f"  - {name}: {reason}")
    print()

    # 1) GX versus Pandas on every rule
    print("=== 1. Great Expectations vs Pandas (same rules, two engines) ===")
    gx_results = run_with_gx(df, specs)
    pandas_results = run_with_pandas(df, specs)
    mismatches = 0
    for gx_row, pd_row in zip(gx_results, pandas_results):
        same = gx_row["unexpected_count"] == pd_row["unexpected_count"] and gx_row["passed"] == pd_row["passed"]
        mismatches += 0 if same else 1
        mark = "OK      " if same else "MISMATCH"
        print(
            f"{mark} {gx_row['check']:<17} {gx_row['column']:<16} "
            f"GX={gx_row['unexpected_count']:<6} Pandas={pd_row['unexpected_count']:<6}"
        )
    print(f"-> {len(specs) - mismatches}/{len(specs)} rules agree\n")

    # 2) Missing values: Polars profile vs GX vs Pandas
    print("=== 2. Missing values: Polars profile vs GX vs Pandas ===")
    gx_missing = {r["column"]: r["unexpected_count"] for r in gx_results if r["check"] == "missing"}
    three_way_problems = 0
    for column in profile["columns"]:
        name = column["name"]
        polars_value, gx_value, pandas_value = column["missing_count"], gx_missing[name], int(df[name].isna().sum())
        same = polars_value == gx_value == pandas_value
        three_way_problems += 0 if same else 1
        if polars_value or not same:
            mark = "OK      " if same else "MISMATCH"
            print(f"{mark} {name:<16} Polars={polars_value:<6} GX={gx_value:<6} Pandas={pandas_value:<6}")
    print(f"-> {'all columns agree' if not three_way_problems else str(three_way_problems) + ' column(s) disagree'}\n")

    # 3) The report
    print("=== 3. Quality report ===")
    report = build_quality_report(df, profile, hints)
    print(f"Score: {report['score']} ({report['rating']})  |  engine: {report['engine']['validation']}  |  {report['engine']['total_ms']} ms")
    print(f"Sub-scores: {report['sub_scores']}")
    print(f"Summary: {report['summary']}\n")
    for issue in report["issues"]:
        print(f"[{issue['severity']:<6}] {issue['title']}")
        if issue["examples"] and issue["type"] != "duplicate_rows":
            print(f"          examples: {issue['examples']}")

    # 4) Planted issues
    if planted_path and planted_path.exists():
        print("\n=== 4. planted_issues.json (compare by eye with section 3) ===")
        print(json.dumps(json.loads(planted_path.read_text(encoding="utf-8")), indent=2, ensure_ascii=False))

    return 1 if (mismatches or three_way_problems) else 0


if __name__ == "__main__":
    raise SystemExit(main())