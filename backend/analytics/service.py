"""Builds and reuses the whole exploration result for one cleaned dataset."""
import json
from collections import OrderedDict
from pathlib import Path

import polars as pl

from analytics.correlations import correlations
from analytics.distributions import distributions
from analytics.insights import build_insights
from analytics.selection import MAX_CATEGORICAL, MAX_NUMERIC, humanize, jsonable, profile_columns, select_columns
from analytics.statistics import categorical_summary, numeric_summary
from analytics.trends import trends
from dashboards.ai_hints import ai_enabled, cached_hints
from storage import dataset_dir

_EDA_CACHE = OrderedDict()
_EDA_CACHE_SIZE = 12


def build_eda(frame: pl.DataFrame, roles: dict | None = None, hints: dict | None = None) -> dict:
    selection = select_columns(frame, roles, hints)
    detected = selection["detected"]
    df = frame.to_pandas()        # the one conversion: Polars read the file, Pandas does the statistics

    numeric = numeric_summary(df, selection["numeric"])
    categorical = categorical_summary(df, selection["categorical"])
    dist = distributions(df, selection["numeric"])
    corr = correlations(df, selection["numeric"])

    metric = detected["metric"]
    date_col = (detected["date"] or {}).get("column")
    trend = trends(df, date_col, {"column": metric["column"], "label": metric["label"],
                                  "aggregation": metric["aggregation"]})
    all_columns = []
    for name in frame.columns:
        missing = int(frame[name].null_count())
        all_columns.append({"column": name, "label": humanize(name),
                            "missing_pct": round(missing / frame.height * 100, 2) if frame.height else 0})
    insights = build_insights(df, detected, numeric, categorical, dist, corr, trend, all_columns)

    notes = ["ID and code columns are left out of the statistics."]
    if selection["numeric_total"] > MAX_NUMERIC:
        notes.append(f"Showing {MAX_NUMERIC} of {selection['numeric_total']} numeric columns.")
    if selection["categorical_total"] > MAX_CATEGORICAL:
        notes.append(f"Showing {MAX_CATEGORICAL} of {selection['categorical_total']} category columns.")

    dates = [{"column": c["name"], "label": humanize(c["name"]),
              "start": frame[c["name"]].min(), "end": frame[c["name"]].max()} for c in selection["dates"]]
    return jsonable({
        "n_rows": frame.height, "n_cols": frame.width,
        "metric": metric, "date": detected["date"], "dates": dates,
        "numeric": numeric, "categorical": categorical, "distributions": dist,
        "correlations": corr, "trends": trend, "insights": insights, "notes": notes,
    })


def cached_eda(path: str | Path, dataset_id: str, roles: dict | None = None, use_hints: bool = True) -> dict:
    """Reuse calculated EDA while the cleaned file and semantic roles are unchanged."""
    path = Path(path)
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size, use_hints,
           json.dumps(roles or {}, sort_keys=True, default=str))
    if key in _EDA_CACHE:
        _EDA_CACHE.move_to_end(key)
        return _EDA_CACHE[key]
    frame = pl.read_parquet(path)
    hints = cached_hints(dataset_dir(dataset_id), profile_columns(frame)) if use_hints and ai_enabled() else None
    result = build_eda(frame, roles, hints)
    _EDA_CACHE[key] = result
    while len(_EDA_CACHE) > _EDA_CACHE_SIZE:
        _EDA_CACHE.popitem(last=False)
    return result
