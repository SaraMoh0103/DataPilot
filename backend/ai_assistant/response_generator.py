import json
import logging
import re

from dashboards.columns import humanize
from llm import LLMError, ask_llm, ask_llm_json

logger = logging.getLogger("datapilot.assistant")

EXPLAIN_SYSTEM = """You explain a query result to a small business owner in plain language.
Rules: use ONLY the numbers that appear in the result table. Never invent numbers, causes or trends the table does not show.
Write 2 to 4 short sentences. Mention the most important finding first. Do not assume a currency unless a column name says so.
Do not mention SQL or databases."""


# ===========================================================================
# B11: charts and explanations for normal SQL answers
# ===========================================================================
def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numeric_column(rows, index) -> bool:
    values = [row[index] for row in rows if row[index] is not None]
    return bool(values) and all(_is_number(v) for v in values)


def _pretty(name: str) -> str:
    return str(name).replace("_", " ").strip().capitalize()


def build_chart(hint: dict, columns: list[str], rows: list[list], title: str) -> dict | None:
    if not rows or len(columns) < 2 or len(rows) > 200:
        return None
    kind = hint.get("kind")
    if kind == "none":
        return None

    x, y = hint.get("x"), hint.get("y")
    if x not in columns or y not in columns or not _numeric_column(rows, columns.index(y)):
        x = columns[0]
        y = next((c for i, c in enumerate(columns) if i > 0 and _numeric_column(rows, i)), None)
        if y is None:
            return None
        kind = None

    xi, yi = columns.index(x), columns.index(y)
    xs, ys = [row[xi] for row in rows], [row[yi] for row in rows]

    if kind not in ("bar", "line", "pie"):
        looks_like_dates = all(isinstance(v, str) and len(v) >= 7 and v[:4].isdigit() and v[4] == "-" for v in xs if v)
        kind = "line" if looks_like_dates else "bar"
    if kind == "pie" and (len(rows) > 8 or any((v or 0) < 0 for v in ys)):
        kind = "bar"

    if kind == "pie":
        trace = {"type": "pie", "labels": xs, "values": ys, "hole": 0.4}
    elif kind == "line":
        trace = {"type": "scatter", "mode": "lines+markers", "x": xs, "y": ys}
    else:
        trace = {"type": "bar", "x": xs, "y": ys}

    layout = {"title": {"text": title}, "xaxis": {"title": {"text": _pretty(x)}},
              "yaxis": {"title": {"text": _pretty(y)}}}
    if kind == "pie":
        layout.pop("xaxis"), layout.pop("yaxis")
    return {"data": [trace], "layout": layout}


def explain_result(question: str, title: str, result: dict, privacy: bool = False) -> str:
    rows, columns = result["rows"], result["columns"]
    if not rows:
        return "No rows matched that question. Try a different period or filter."

    note = " (showing the first 1000)" if result["truncated"] else ""
    fallback = f"{title}: {len(rows)} row(s) returned{note}. See the table below."
    if privacy:
        return fallback

    payload = json.dumps({"columns": columns, "rows": rows[:25]}, ensure_ascii=False, default=str)
    user = f"Question: {question}\nResult table ({len(rows)} rows, first 25 shown):\n{payload}"
    try:
        text = ask_llm(EXPLAIN_SYSTEM, user, purpose="assistant_explain").strip()
    except LLMError:
        return fallback
    return text or fallback


# ===========================================================================
# B12: the investigation answer
# ===========================================================================
def _fmt(value) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.2f}"


def build_root_cause_chart(analysis: dict) -> dict | None:
    """Grouped bars: the biggest movers of the leading category, period A next to period B."""
    if not analysis["dimensions"]:
        return None
    lead = analysis["dimensions"][0]
    segments = lead["segments"][:6]
    if not segments:
        return None
    names = [s["segment"] for s in segments]
    pa, pb = analysis["periods"]["a"]["label"], analysis["periods"]["b"]["label"]
    return {
        "data": [
            {"type": "bar", "name": pa, "x": names, "y": [s["a"] for s in segments]},
            {"type": "bar", "name": pb, "x": names, "y": [s["b"] for s in segments]},
        ],
        "layout": {"barmode": "group",
                   "title": {"text": f"{analysis['metric']['label']} by {lead['label']}: {pa} vs {pb}"},
                   "xaxis": {"title": {"text": lead["label"].capitalize()}},
                   "yaxis": {"title": {"text": analysis["metric"]["label"]}}},
    }


def _target(analysis: dict) -> str | None:
    """What to point the owner at: where the change is concentrated, e.g. 'Smartphone in Delta'."""
    dd = analysis["drill_down"]
    if dd:
        return dd["label"]
    if analysis["dimensions"] and analysis["dimensions"][0]["segments"]:
        return analysis["dimensions"][0]["segments"][0]["segment"]
    return None


def template_report(analysis: dict) -> dict:
    """The answer built without any LLM. Always available, always grounded."""
    metric, totals = analysis["metric"]["label"], analysis["totals"]
    pa, pb = analysis["periods"]["a"], analysis["periods"]["b"]
    verb = {"down": "fell", "up": "rose", "flat": "stayed the same"}[analysis["direction"]]
    if totals["change_pct"] is not None and analysis["direction"] != "flat":
        summary = (f"{metric} {verb} {abs(totals['change_pct']):.1f}% from {_fmt(totals['a'])} in {pa['label']} "
                   f"to {_fmt(totals['b'])} in {pb['label']}.")
    else:
        summary = f"{metric} went from {_fmt(totals['a'])} in {pa['label']} to {_fmt(totals['b'])} in {pb['label']}."

    observed = []
    dd = analysis["drill_down"]
    if dd:
        previous = None
        for step in dd["steps"]:
            if previous is None:
                observed.append(f"{step['label'].capitalize()} '{step['value']}' moved the most: a change of "
                                f"{_fmt(step['change'])}, which is {step['share_of_total_pct']:.1f}% of the total change.")
            else:
                observed.append(f"Inside '{previous}', {step['label']} '{step['value']}' accounts for "
                                f"{step['share_of_previous_pct']:.1f}% of that change ({step['share_of_total_pct']:.1f}% of the total).")
            previous = step["value"]
    elif analysis["dimensions"] and analysis["dimensions"][0]["segments"]:
        lead = analysis["dimensions"][0]
        seg = lead["segments"][0]
        if seg["share_pct"] is not None:
            observed.append(f"{lead['label'].capitalize()} '{seg['segment']}' moved the most: a change of "
                            f"{_fmt(seg['change'])}, which is {seg['share_pct']:.1f}% of the total change.")
    moved = sorted((f for f in analysis["factors"] if f["change_pct"] is not None),
                   key=lambda f: -abs(f["change_pct"]))[:2]
    for f in moved:
        observed.append(f"{f['label']} went from {_fmt(f['a'])} to {_fmt(f['b'])} ({f['change_pct']:+.1f}%).")
    if not observed:
        observed.append("The totals changed, but no category column was available to explain where.")

    if pa["days"] != pb["days"] and totals["per_day_change_pct"] is not None:
        observed.append(f"Per day, {metric.lower()} went from {_fmt(totals['per_day_a'])} to {_fmt(totals['per_day_b'])} "
                        f"({totals['per_day_change_pct']:+.1f}%), because the periods have {pa['days']} and {pb['days']} days.")

    target = _target(analysis)
    possible = []
    if target:
        possible.append(f"Possible reasons to check for {target} (these are ideas, not findings): a stock shortage, "
                        "a price or discount change, a promotion that ended, or a delivery or competitor issue.")

    limitations = ["This analysis only uses the numbers in your file. Stock, marketing and competitors are not in "
                   "it, so the real cause has to be confirmed outside the data."]
    limitations += analysis["assumptions"][:1]

    recommendations = []
    if target:
        recommendations.append({"text": f"Check what changed for {target} between {pa['label']} and {pb['label']}: "
                                        "stock, price, promotions and delivery.",
                                "based_on": "It is the segment that explains most of the change."})
    by_key = {f["key"]: f for f in analysis["factors"]}
    orders, aov = by_key.get("orders"), by_key.get("aov")
    if orders and aov and orders["change_pct"] is not None and aov["change_pct"] is not None:
        if abs(orders["change_pct"]) >= abs(aov["change_pct"]):
            recommendations.append({"text": "Focus on the number of orders: look at orders per week to see when they dropped.",
                                    "based_on": f"Orders changed {orders['change_pct']:+.1f}% while average order value changed {aov['change_pct']:+.1f}%."})
        else:
            recommendations.append({"text": "Focus on order size: review prices and discounts for the affected products.",
                                    "based_on": f"Average order value changed {aov['change_pct']:+.1f}% while orders changed {orders['change_pct']:+.1f}%."})
    discount = by_key.get("discount")
    if discount and discount["change_pct"] is not None and abs(discount["change_pct"]) >= 10:
        recommendations.append({"text": "Review how discounts were used in this period.",
                                "based_on": f"{discount['label']} changed {discount['change_pct']:+.1f}%."})
    return {"summary": summary, "observed": observed, "possible_causes": possible,
            "limitations": limitations, "recommendations": recommendations}


REPORT_SYSTEM = """You write the answer to a "why did this change" question for a small business owner.
You receive the result of a finished calculation as JSON. Rules:
- Use ONLY numbers that appear in that JSON. Never calculate new numbers, never round differently, never invent any.
- Percentages in the JSON are already in percent (63.5 means 63.5%).
- "observed" holds facts taken from the calculation. "possible_causes" holds ideas that are NOT proven by the data; word them as possibilities.
- "limitations" says what the data cannot tell.
- Give 2 to 4 recommendations. Each has "text" (what to do) and "based_on" (the specific finding, with its number, that supports it).
- Plain, short sentences. No jargon.
Reply with ONE JSON object only:
{"summary":"one or two sentences","observed":["..."],"possible_causes":["..."],"limitations":["..."],"recommendations":[{"text":"...","based_on":"..."}]}"""

_NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?:\s?(k|m|b|thousand|million|billion)\b)?", re.IGNORECASE)
_MULTIPLIER = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}


def _collect_numbers(obj, out: set) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.add(abs(float(obj)))
    elif isinstance(obj, str):
        out.update(float(n.replace(",", "").rstrip(".")) for n in re.findall(r"\d[\d,]*\.?\d*", obj))
    elif isinstance(obj, dict):
        for value in obj.values():
            _collect_numbers(value, out)
    elif isinstance(obj, list):
        for value in obj:
            _collect_numbers(value, out)


def ungrounded_numbers(text: str, allowed: set) -> list[str]:
    """Numbers written in `text` that cannot be matched to a number of the calculation (rounding is tolerated)."""
    bad = []
    for match in _NUMBER.finditer(text):
        raw, suffix = match.group(1).rstrip(","), match.group(2)
        value = float(raw.replace(",", ""))
        decimals = "." in raw
        if suffix:
            value *= _MULTIPLIER[suffix.lower()]
        elif not decimals and value <= 12:
            continue  # "3 products", "top 2", month numbers
        tolerance = 0.051 if decimals else 0.51
        if suffix:
            tolerance = max(tolerance, 0.05 * value)
        if not any(abs(value - known) <= tolerance for known in allowed):
            bad.append(match.group(0))
    return bad


def _clean_report(raw) -> dict | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("summary"), str) or not raw["summary"].strip():
        return None

    def strings(key, limit):
        value = raw.get(key)
        if not isinstance(value, list):
            return None
        return [s.strip()[:400] for s in value if isinstance(s, str) and s.strip()][:limit]

    observed, possible, limits = strings("observed", 5), strings("possible_causes", 3), strings("limitations", 3)
    recs_raw = raw.get("recommendations")
    if observed is None or possible is None or limits is None or not isinstance(recs_raw, list):
        return None
    recs = [{"text": r["text"].strip()[:400], "based_on": r["based_on"].strip()[:400]}
            for r in recs_raw
            if isinstance(r, dict) and isinstance(r.get("text"), str) and isinstance(r.get("based_on"), str)
            and r["text"].strip() and r["based_on"].strip()][:4]
    if not observed or not recs:
        return None
    return {"summary": raw["summary"].strip()[:500], "observed": observed, "possible_causes": possible,
            "limitations": limits, "recommendations": recs}


def _report_strings(report: dict):
    yield report["summary"]
    for key in ("observed", "possible_causes", "limitations"):
        yield from report[key]
    for rec in report["recommendations"]:
        yield rec["text"]
        yield rec["based_on"]


def explain_root_cause(question: str, analysis: dict, privacy: bool = False) -> dict:
    fallback = template_report(analysis)
    if privacy:
        return fallback

    user = f"Question: {question}\nCalculation result:\n{json.dumps(analysis, ensure_ascii=False, default=str)}"
    try:
        report = _clean_report(ask_llm_json(REPORT_SYSTEM, user, purpose="assistant_root_cause"))
    except LLMError:
        return fallback
    if report is None:
        logger.warning("Root-cause report had the wrong shape; using the template answer.")
        return fallback

    allowed: set = set()
    _collect_numbers(analysis, allowed)
    bad = [n for text in _report_strings(report) for n in ungrounded_numbers(text, allowed)]
    if bad:
        logger.warning("Root-cause report contained numbers not in the calculation %s; using the template answer.", bad)
        return fallback
    return report