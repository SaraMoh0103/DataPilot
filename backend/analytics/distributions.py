"""Histogram bins and box-plot numbers for every numeric column."""
import numpy as np
import pandas as pd

from analytics.selection import humanize, pct, round_value

MIN_BINS, MAX_BINS = 8, 24
SMALL_SAMPLE_MAX_BINS = 6
HISTOGRAM_FENCE = 1.5
MAX_EXAMPLES = 8
FENCE = 3.0   # Match Data Quality's far-outlier threshold.


def distribution(series: pd.Series) -> dict | None:
    values = series.dropna().astype(float)
    n = len(values)
    if n == 0:
        return None

    lo, hi = float(values.min()), float(values.max())
    if lo == hi:      # every value is the same: one bar at the observed value
        edges, counts = [lo, hi], [n]
    else:
        q1, q3 = (float(values.quantile(p)) for p in (0.25, 0.75))
        iqr = q3 - q1
        if n < MIN_BINS:
            bins = min(SMALL_SAMPLE_MAX_BINS, max(1, n - 1))
            edges_arr = np.linspace(lo, hi, bins + 1)
        elif iqr > 0:
            # Freedman–Diaconis sets detail from the data's spread. Separate extreme tails
            # into their own end bins so a few outliers do not flatten the main distribution.
            width = 2 * iqr / np.cbrt(n)
            core_lo = max(lo, q1 - HISTOGRAM_FENCE * iqr)
            core_hi = min(hi, q3 + HISTOGRAM_FENCE * iqr)
            core_bins = int(np.clip(np.ceil((core_hi - core_lo) / width), MIN_BINS, MAX_BINS)) if width > 0 else MIN_BINS
            core_edges = np.linspace(core_lo, core_hi, core_bins + 1)
            edges_arr = np.concatenate((
                [lo] if lo < core_lo else [],
                core_edges,
                [hi] if hi > core_hi else [],
            ))
        else:
            # With repeated/constant-heavy data the IQR can be zero; use observed-value
            # midpoints where possible, which also keeps a distant outlier in its own bin.
            unique = np.sort(values.unique())
            if len(unique) <= MAX_BINS:
                midpoints = (unique[:-1] + unique[1:]) / 2
                edges_arr = np.concatenate(([lo], midpoints, [hi]))
            else:
                bins = int(np.clip(np.ceil(np.sqrt(n)), MIN_BINS, MAX_BINS))
                edges_arr = np.linspace(lo, hi, bins + 1)
        counts_arr, edges_arr = np.histogram(values, bins=edges_arr)
        # Keep enough precision that narrow, valid bins do not collapse together in JSON.
        edges, counts = [round_value(e, 8) for e in edges_arr], [int(c) for c in counts_arr]

    q1, median, q3 = (float(values.quantile(p)) for p in (0.25, 0.5, 0.75))
    iqr = q3 - q1
    box = {"q1": round_value(q1), "median": round_value(median), "q3": round_value(q3),
           "mean": round_value(values.mean())}
    if iqr == 0:
        # At least half of the values are identical, so "unusual" has no meaning: report no outliers.
        box.update({"lower_whisker": round_value(lo), "upper_whisker": round_value(hi),
                    "lower_fence": None, "upper_fence": None,
                    "outliers": {"count": 0, "share_pct": 0.0, "low_count": 0, "high_count": 0, "examples": [],
                                 "reliable": False}})
    else:
        low_fence, high_fence = q1 - FENCE * iqr, q3 + FENCE * iqr
        inside = values[(values >= low_fence) & (values <= high_fence)]
        low, high = values[values < low_fence], values[values > high_fence]
        far = pd.concat([low, high])
        examples = far.reindex(far.sub(median).abs().sort_values(ascending=False).index).head(MAX_EXAMPLES)
        box.update({"lower_whisker": round_value(inside.min()), "upper_whisker": round_value(inside.max()),
                    "lower_fence": round_value(low_fence), "upper_fence": round_value(high_fence),
                    "outliers": {"count": len(far), "share_pct": pct(len(far), n, 2), "low_count": len(low),
                                 "high_count": len(high), "examples": [round_value(v) for v in examples],
                                 "reliable": True}})
    return {"histogram": {"edges": edges, "counts": counts, "min": round_value(lo), "max": round_value(hi)}, "boxplot": box}


def distributions(df: pd.DataFrame, columns: list[dict]) -> list[dict]:
    out = []
    for col in columns:
        result = distribution(df[col["name"]])
        if result is not None:
            out.append({"column": col["name"], "label": humanize(col["name"]), **result})
    return out
