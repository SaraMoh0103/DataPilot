"""Summary statistics: one block per numeric column and one per category column."""
import pandas as pd

from analytics.selection import humanize, pct, round_value

PERCENTILES = (5, 10, 25, 50, 75, 90, 95, 99)
TOP_VALUES = 10


def numeric_summary(df: pd.DataFrame, columns: list[dict]) -> list[dict]:
    """
    mean, median, mode, variance, std, quartiles and percentiles for every numeric column.
    Variance and std are the SAMPLE versions (divide by n - 1), like Excel's VAR.S / STDEV.S.
    The mode is only reported when some value really repeats; for measurements where every value is different
    there is no useful mode. If several values tie, the smallest is shown.
    """
    out = []
    for col in columns:
        name = col["name"]
        series = df[name].dropna().astype(float)
        n = len(series)
        info = {"column": name, "label": humanize(name), "count": n, "missing": len(df) - n,
                "missing_pct": pct(len(df) - n, len(df)), "distinct": col["n_unique"], "constant": col["constant"]}
        if n:
            q = series.quantile([p / 100 for p in PERCENTILES])
            mode = series.mode().iloc[0]
            info.update({
                "mean": round_value(series.mean()), "median": round_value(series.median()),
                "mode": round_value(mode) if (series == mode).sum() >= 2 else None,
                "variance": round_value(series.var()) if n > 1 else None,
                "std": round_value(series.std()) if n > 1 else None,
                "min": round_value(series.min()), "max": round_value(series.max()),
                "q1": round_value(q[0.25]), "q3": round_value(q[0.75]), "iqr": round_value(q[0.75] - q[0.25]),
                "percentiles": {f"p{p}": round_value(q[p / 100]) for p in PERCENTILES},
                "skew": round_value(series.skew(), 3) if n > 2 else None,
            })
        out.append(info)
    return out


def categorical_summary(df: pd.DataFrame, columns: list[dict], top_n: int = TOP_VALUES) -> list[dict]:
    """Value counts and shares (of the non-empty values) for every category column, top 10 plus 'other'."""
    out = []
    for col in columns:
        name = col["name"]
        series = df[name].dropna().astype(str)
        n = len(series)
        counts = sorted(series.value_counts().items(), key=lambda item: (-item[1], item[0]))   # ties: A to Z
        top = [{"value": value, "count": int(count), "share_pct": pct(count, n)} for value, count in counts[:top_n]]
        shown = sum(item["count"] for item in top)
        out.append({"column": name, "label": humanize(name), "count": n, "missing": len(df) - n,
                    "missing_pct": pct(len(df) - n, len(df)), "distinct": len(counts), "top": top,
                    "other_count": n - shown, "other_pct": pct(n - shown, n) if n else None})
    return out
