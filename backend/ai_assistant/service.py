import logging

import polars as pl

from ai_assistant.config import privacy_mode
from ai_assistant.duckdb_runner import QueryError, open_connection, run_query
from ai_assistant.query_generator import PlanError, generate_plan, repair_plan
from ai_assistant.response_generator import (
    build_chart, build_root_cause_chart, explain_result, explain_root_cause,
)
from ai_assistant.root_cause import RootCauseError, analysis_table, root_cause
from ai_assistant.schema_context import build_schema, schema_to_prompt
from ai_assistant.sql_guard import GuardError, validate_sql
from analytics.service import cached_eda

logger = logging.getLogger("datapilot.assistant")

FAILED_TEXT = "I couldn't turn that into a reliable calculation. Try rephrasing, for example by naming the column or period you mean."


def _response(kind: str, answer: str, **extra) -> dict:
    return {"type": kind, "answer": answer, "title": None, "table": None, "chart": None, "sql": None,
            "method": None, "insights": None, "analysis": None, **extra}


def _root_cause_response(frame: pl.DataFrame, plan: dict, roles, question: str, private: bool) -> dict:
    try:
        analysis = root_cause(frame, plan, roles)
    except RootCauseError as exc:
        return _response("unsupported", str(exc))
    report = explain_root_cause(question, analysis, private)
    return _response(
        "root_cause", report["summary"],
        title=f"Why {analysis['metric']['label'].lower()} changed: {analysis['periods']['a']['label']} vs {analysis['periods']['b']['label']}",
        table=analysis_table(analysis), chart=build_root_cause_chart(analysis), method=analysis["method"],
        insights={k: report[k] for k in ("observed", "possible_causes", "limitations", "recommendations")},
        analysis=analysis,
    )


def answer_question(parquet_path, question: str, roles: dict | None = None, previous_questions=(),
                   dataset_id: str | None = None) -> dict:
    private = privacy_mode()
    frame = pl.read_parquet(parquet_path)
    schema = build_schema(frame, roles, include_values=not private)
    schema_text = schema_to_prompt(schema)
    if dataset_id and not private:
        # Reuse calculated findings without triggering dashboard hint or summary model calls.
        eda = cached_eda(parquet_path, dataset_id, roles, use_hints=False)
        facts = [item["text"] for item in eda.get("insights", [])]
        if facts:
            schema_text += ("\n\nCalculated EDA findings for this selected dataset (grounded in its cleaned rows). "
                            "Use them to understand the question, but calculate requested values from the data; "
                            "correlation is not causation:\n- " + "\n- ".join(facts[:8]))
    names = [c["name"] for c in schema["columns"]]

    try:
        plan = generate_plan(question, schema_text, names, previous_questions)
    except PlanError as exc:
        logger.warning("Unusable plan: %s", exc)
        return _response("failed", FAILED_TEXT)

    if plan["type"] == "unsupported":
        return _response("unsupported", plan["reason"])
    if plan["type"] == "root_cause":
        return _root_cause_response(frame, plan, roles, question, private)

    con = open_connection(parquet_path)
    try:
        for attempt in range(2):  # the first try, then one repair
            try:
                safe_sql = validate_sql(plan["sql"])
                result = run_query(con, safe_sql)
                break
            except (GuardError, QueryError) as exc:
                logger.warning("Query attempt %d failed: %s | SQL: %s", attempt + 1, exc, plan["sql"])
                if attempt == 1:
                    return _response("failed", FAILED_TEXT, sql=plan["sql"])
                try:
                    plan = repair_plan(question, schema_text, names, plan["sql"], str(exc), previous_questions)
                except PlanError:
                    return _response("failed", FAILED_TEXT)
                if plan["type"] == "unsupported":
                    return _response("unsupported", plan["reason"])
                if plan["type"] == "root_cause":
                    return _root_cause_response(frame, plan, roles, question, private)
    finally:
        con.close()

    chart = build_chart(plan["chart"], result["columns"], result["rows"], plan["title"])
    answer = explain_result(question, plan["title"], result, private)
    return _response("sql", answer, title=plan["title"], table=result, chart=chart, sql=safe_sql)
