"""Pearson and Spearman correlation matrices and the strongest pairs. Always worded as "relationship", never as cause."""
import numpy as np
import pandas as pd

from analytics.selection import humanize, round_value

MAX_CORR_COLUMNS = 20
MIN_PAIRS = 10          # a correlation from fewer complete pairs than this is not reported
TOP_PAIRS = 5
DISAGREE_BY = 0.3
MIN_REPORTED_STRENGTH = 0.3

NOTE = ("A correlation shows that two columns move together in this data. It does not show that one of them "
        "affects the other.")


def strength(r: float) -> str:
    size = abs(r)
    if size < 0.1:
        return "negligible"
    if size < 0.3:
        return "weak"
    if size < 0.5:
        return "moderate"
    if size < 0.7:
        return "strong"
    return "very strong"


def _describe(a: str, b: str, pearson: float, spearman: float | None) -> str:
    kind = strength(pearson)
    if kind == "negligible":
        text = f"'{a}' and '{b}' show almost no linear relationship (Pearson {pearson:.2f})."
    else:
        way = "positively" if pearson > 0 else "negatively"
        text = f"'{a}' and '{b}' are {kind}ly {way} correlated (Pearson {pearson:.2f})."
    if spearman is not None and abs(pearson - spearman) > DISAGREE_BY:
        text += (f" The rank-based Spearman value ({spearman:.2f}) is quite different, which usually points to "
                 "unusual values or a curved relationship.")
    return text


def correlations(df: pd.DataFrame, columns: list[dict]) -> dict | None:
    usable = [c["name"] for c in columns if not c["constant"] and c["non_null"] >= MIN_PAIRS][:MAX_CORR_COLUMNS]
    if len(usable) < 2:
        return None

    sub = df[usable].astype(float)
    pearson = sub.corr(method="pearson", min_periods=MIN_PAIRS)
    spearman = sub.corr(method="spearman", min_periods=MIN_PAIRS)

    pairs = []
    for i in range(len(usable)):
        for j in range(i + 1, len(usable)):
            p, s = pearson.iloc[i, j], spearman.iloc[i, j]
            if np.isnan(p):
                continue
            s_value = None if np.isnan(s) else float(s)
            pairs.append({"a": usable[i], "b": usable[j], "pearson": round_value(p, 3),
                          "spearman": round_value(s_value, 3), "strength": strength(float(p)),
                          "direction": "positive" if p > 0 else "negative" if p < 0 else "none",
                          "text": _describe(humanize(usable[i]), humanize(usable[j]), float(p), s_value)})
    pairs = [item for item in pairs if abs(item["pearson"]) >= MIN_REPORTED_STRENGTH]
    pairs.sort(key=lambda item: (-abs(item["pearson"]), item["a"], item["b"]))
    positive = next((p for p in pairs if p["pearson"] > 0), None)
    negative = next((p for p in pairs if p["pearson"] < 0), None)
    selected = []
    for pair in (positive, negative, *pairs):
        if pair and pair not in selected and len(selected) < TOP_PAIRS:
            selected.append(pair)

    def matrix(frame):
        return [[round_value(v, 3) for v in row] for row in frame.to_numpy()]

    return {"columns": usable, "labels": [humanize(c) for c in usable], "pearson": matrix(pearson),
            "spearman": matrix(spearman), "top_pairs": selected,
            "strongest_positive": positive, "strongest_negative": negative, "note": NOTE}
