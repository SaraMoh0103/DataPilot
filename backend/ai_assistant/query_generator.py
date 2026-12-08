import re

from llm import ask_llm_json

CHART_KINDS = {"bar", "line", "pie", "none"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class PlanError(ValueError):
    """The model's answer does not have a usable shape."""


SYSTEM_PROMPT = """You are the query planner of DataPilot, an assistant for small business owners.
You never state numbers yourself. You only decide HOW to compute the answer; a database computes it.

You receive the description of one table called data and a question.
Reply with ONE JSON object and nothing else, in exactly one of these forms:

1. The question can be answered by one SQL query:
{"type":"sql","sql":"SELECT ...","title":"short title of the result","chart":{"kind":"bar|line|pie|none","x":"result column","y":"result column"}}

2. The question asks WHY a number changed (why did sales drop, fall, rise, change) between two periods:
{"type":"root_cause","metric":"column name or null","date_column":"column name","period_a":{"start":"YYYY-MM-DD","end":"YYYY-MM-DD"},"period_b":{"start":"YYYY-MM-DD","end":"YYYY-MM-DD"},"dimensions":["category columns"]}
period_a is the earlier baseline period, period_b is the period to explain. end is exclusive.
If the question names one month (for example March), period_b is that whole month and period_a is the month before it. If no year is given, use the year of the data. Use all the category columns as dimensions unless the question names one.

3. The data cannot answer it, or it is not about the data (weather, general knowledge, a missing column such as profit):
{"type":"unsupported","reason":"one friendly sentence a business owner understands"}

SQL rules:
- DuckDB syntax. One SELECT (or WITH ... SELECT). The only table is data. Never use files, other tables or comments.
- Use only the listed columns. Put column names that contain spaces in double quotes.
- Write text values exactly as listed, and compare text with lower(column) = lower('value').
- Months: date_trunc('month', column). Weeks: date_trunc('week', column).
- Words like "last month" or "this year" are relative to the latest date in the data, not today's date.
- Rankings use ORDER BY with LIMIT (default top 10).
- Round money and averages to 2 decimals. Give every result column a readable alias such as total_revenue.
- Count orders with count(distinct <order column>) when an order column is listed, otherwise count(*).
- For a vague question such as "how are we doing", return the main number per month, sorted by month, as a line chart.
- Relationship between two numbers: use corr(a, b) and also show grouped averages if useful.
- Chart: x and y must be column names of YOUR query result. line for time, bar for categories, pie only for at most 6 parts of a whole, none for a single value or a long table.
"""


def _user_prompt(question: str, schema_text: str, previous_questions) -> str:
    history = ""
    if previous_questions:
        entries = []
        for item in previous_questions:
            if isinstance(item, dict):
                role = "DataPilot" if item.get("role") == "assistant" else "User"
                content = str(item.get("content") or "").strip()[:1200]
                if content:
                    entries.append(f"{role}: {content}")
            else:
                entries.append(f"User: {str(item).strip()[:1200]}")
        if entries:
            listed = "\n".join(entries)
            history = ("\nEarlier messages in this conversation (oldest first). Use this context to "
                       f"understand follow-ups, but calculate every answer from the current dataset:\n{listed}\n")
    return f"{schema_text}\n{history}\nQuestion: {question}"


def _chart_hint(raw) -> dict:
    if not isinstance(raw, dict):
        return {"kind": None, "x": None, "y": None}
    kind = str(raw.get("kind") or "").lower()
    return {
        "kind": kind if kind in CHART_KINDS else None,
        "x": raw.get("x") if isinstance(raw.get("x"), str) else None,
        "y": raw.get("y") if isinstance(raw.get("y"), str) else None,
    }


def _period(raw):
    if isinstance(raw, dict) and _DATE.match(str(raw.get("start", ""))) and _DATE.match(str(raw.get("end", ""))):
        return {"start": raw["start"], "end": raw["end"]}
    return None


def normalize_plan(raw, column_names: list[str]) -> dict:
    if not isinstance(raw, dict):
        raise PlanError("The model did not return an object.")
    kind = str(raw.get("type", "")).lower()

    if kind == "sql":
        sql = raw.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise PlanError("The model returned no SQL.")
        return {"type": "sql", "sql": sql.strip(), "title": str(raw.get("title") or "Result")[:120],
                "chart": _chart_hint(raw.get("chart"))}

    if kind == "root_cause":
        names = set(column_names)
        dims = raw.get("dimensions")
        return {
            "type": "root_cause",
            "metric": raw.get("metric") if raw.get("metric") in names else None,
            "date_column": raw.get("date_column") if raw.get("date_column") in names else None,
            "period_a": _period(raw.get("period_a")),
            "period_b": _period(raw.get("period_b")),
            "dimensions": [d for d in dims if d in names] if isinstance(dims, list) else [],
        }

    if kind == "unsupported":
        return {"type": "unsupported",
                "reason": str(raw.get("reason") or "I can't answer that from this dataset.")[:300]}

    raise PlanError(f"Unknown plan type: {kind!r}")


def generate_plan(question: str, schema_text: str, column_names: list[str], previous_questions=()) -> dict:
    raw = ask_llm_json(SYSTEM_PROMPT, _user_prompt(question, schema_text, previous_questions),
                       purpose="assistant_plan")
    return normalize_plan(raw, column_names)


def repair_plan(question: str, schema_text: str, column_names: list[str], failed_sql: str, error: str,
                previous_questions=()) -> dict:
    history = _user_prompt(question, schema_text, previous_questions)
    user = (f"{history}\n\n"
            f"Your previous SQL was rejected or failed.\nSQL: {failed_sql}\nError: {error}\n"
            "Return the corrected JSON object in the same form. If the data truly cannot answer it, return the unsupported form.")
    raw = ask_llm_json(SYSTEM_PROMPT, user, purpose="assistant_repair")
    return normalize_plan(raw, column_names)
