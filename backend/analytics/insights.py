"""Rule-based insight cards. Every sentence is built from computed numbers; no LLM is involved here."""
import re

import pandas as pd

from analytics.selection import humanize, pct

MAX_INSIGHTS = 8


def _fmt(value) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.2f}"


def _trend_insights(trends: dict | None) -> list[dict]:
    if not trends or not trends["highlights"]:
        return []
    h, label = trends["highlights"], trends["metric"]["label"]
    out = []
    if h["best"]["period"] != h["worst"]["period"]:
        out.append({"kind": "trend", "columns": [c for c in (trends["metric"].get("column"), trends.get("date_column")) if c],
                    "title": "Best and worst months",
                    "text": f"{label} was highest in {h['best']['label']} ({_fmt(h['best']['value'])}) "
                            f"and lowest in {h['worst']['label']} ({_fmt(h['worst']['value'])})."})
    move = h["latest_change"]
    if move:
        way = "rose" if move["change_pct"] > 0 else "fell"
        out.append({"kind": "trend", "columns": [c for c in (trends["metric"].get("column"), trends.get("date_column")) if c],
                    "title": "Latest month",
                    "text": f"In the latest complete month ({move['label']}), {label.lower()} {way} "
                            f"{abs(move['change_pct']):.1f}% compared with the month before."})
    return out


def _concentration_insights(df: pd.DataFrame, detected: dict) -> list[dict]:
    metric, out = detected["metric"], []
    for dim in detected["dimensions"][:2]:
        name = dim["column"]
        if metric["column"] and metric["aggregation"] == "sum":
            totals, whole = df.groupby(name, observed=True)[metric["column"]].sum(), f"total {humanize(metric['column'])}"
        else:
            totals, whole = df.groupby(name, observed=True).size(), "all records"
        ordered = totals.sort_values(ascending=False, kind="stable")
        if len(ordered) < 2 or ordered.sum() <= 0:
            continue
        k = 3 if len(ordered) >= 5 else 1
        share = pct(ordered.head(k).sum(), ordered.sum())
        names = ", ".join(str(v) for v in ordered.head(k).index)
        text = (f"The top 3 values of '{dim['label']}' ({names}) account for {share}% of {whole}." if k == 3 else
                f"'{names}' accounts for {share}% of {whole}, more than any other '{dim['label']}' value.")
        out.append({"kind": "concentration", "columns": [name, metric["column"]] if metric["column"] else [name],
                    "title": f"Concentration by {dim['label']}", "text": text})
    return out


def _correlation_insight(correlations: dict | None) -> list[dict]:
    if not correlations or not correlations["top_pairs"]:
        return []
    top = correlations["top_pairs"][0]
    if abs(top["pearson"]) < 0.3:
        return []
    return [{"kind": "correlation", "columns": [top["a"], top["b"]], "title": "Strongest relationship",
             "text": f"The strongest relationship is between '{humanize(top['a'])}' and '{humanize(top['b'])}' "
                     f"(Pearson {top['pearson']:.2f}). It is a pattern in the data, not proof that one affects the other."}]


def _skew_insight(numeric: list[dict], detected: dict) -> list[dict]:
    column = detected["metric"]["column"]
    info = next((n for n in numeric if n["column"] == column), None)
    if not info or not info.get("median") or info["median"] <= 0 or info["mean"] <= 1.15 * info["median"]:
        return []
    return [{"kind": "skew", "columns": [column], "title": "Typical vs average",
             "text": f"The average {humanize(column)} per row ({_fmt(info['mean'])}) is higher than the typical value "
                     f"({_fmt(info['median'])}, the median), because a few large values pull the average up."}]


def _outlier_insights(distributions: list[dict]) -> list[dict]:
    flagged = [d for d in distributions if d["boxplot"]["outliers"]["count"] > 0]
    flagged.sort(key=lambda d: -d["boxplot"]["outliers"]["count"])
    out = []
    for d in flagged[:2]:
        o = d["boxplot"]["outliers"]
        where = "high" if not o["low_count"] else "low" if not o["high_count"] else "high or low"
        out.append({"kind": "outliers", "columns": [d["column"]], "title": "Unusual values",
                    "text": f"'{d['label']}' has {o['count']} unusually {where} values ({o['share_pct']}% of its values). "
                            "They are kept in the data; check whether they are real."})
    return out


def _missing_insight(numeric: list[dict], categorical: list[dict], all_columns: list[dict] | None = None) -> list[dict]:
    gaps = sorted((c for c in (all_columns if all_columns is not None else numeric + categorical)
                   if (c["missing_pct"] or 0) >= 1), key=lambda c: -c["missing_pct"])
    if not gaps:
        return []
    worst = gaps[0]
    return [{"kind": "missing", "columns": [worst["column"]], "title": "Missing data",
             "text": f"{len(gaps)} column(s) still have empty cells; the most affected is '{worst['label']}' "
                     f"({worst['missing_pct']}% empty)."}]


def build_insights(df, detected, numeric, categorical, distributions, correlations, trends, all_columns=None) -> list[dict]:
    insights = (_trend_insights(trends) + _concentration_insights(df, detected) + _correlation_insight(correlations)
                + _skew_insight(numeric, detected) + _outlier_insights(distributions)
                + _missing_insight(numeric, categorical, all_columns))
    return insights[:MAX_INSIGHTS]


_BROAD_QUESTION = re.compile(
    r"\b(important findings|key findings|main findings|overall|summari[sz]e|overview|"
    r"what did you find|what have you found|main insights|all insights|tell me about (the )?dataset)\b",
    re.IGNORECASE,
)
_INTENTS = {
    "trend": re.compile(r"\b(trend|over time|monthly|month|weekly|week|increase|increased|rise|rose|decrease|decreased|fell|drop|change|growth|decline)\b", re.I),
    "concentration": re.compile(r"\b(top|most|largest|biggest|highest|leading|majority|share|contribut\w*|account for|concentrat\w*|rank\w*)\b", re.I),
    "correlation": re.compile(r"\b(correlat\w*|relationship|related|association|move together)\b", re.I),
    "skew": re.compile(r"\b(distribut\w*|typical|average|mean|median|skew\w*|spread|unusual|outlier|extreme)\b", re.I),
    "outliers": re.compile(r"\b(distribut\w*|unusual|outlier|extreme|spread)\b", re.I),
    "missing": re.compile(r"\b(missing|null|empty|blank|incomplete|completeness|quality)\b", re.I),
}


def _contains_column(text: str, column: str) -> bool:
    term = re.escape(str(column).strip()).replace(r"\_", r"[_\s]+").replace(r"\ ", r"[_\s]+")
    if not term:
        return False
    return re.search(rf"(?<![\w]){term}(?![\w])", text, re.IGNORECASE) is not None


def relevant_insights(eda: dict, question: str, answer: dict) -> list[dict]:
    """Select calculated findings that match the question and columns in its answer."""
    findings = eda.get("insights", [])
    if not findings:
        return []
    if _BROAD_QUESTION.search(question):
        return findings
    if answer.get("type") != "sql" or not answer.get("sql"):
        return []

    searchable = f"{question}\n{answer['sql']}"
    referenced = {
        column
        for finding in findings
        for column in finding.get("columns", [])
        if _contains_column(searchable, column)
    }
    matches = []
    for finding in findings:
        kind = finding.get("kind")
        intent = _INTENTS.get(kind)
        if not intent or not intent.search(question):
            continue
        columns = set(finding.get("columns", []))
        if columns and columns.issubset(referenced):
            matches.append(finding)
    return matches[:4]
