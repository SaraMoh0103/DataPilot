import datetime as dt
import decimal
import logging
import math
import threading
from pathlib import Path

import duckdb

logger = logging.getLogger("datapilot.assistant")

MAX_ROWS = 1000
TIMEOUT_SECONDS = 10


class QueryError(RuntimeError):
    """DuckDB could not run the query (bad column, bad syntax, timeout...)."""


def open_connection(parquet_path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(database=":memory:")
    literal = str(Path(parquet_path)).replace("'", "''")
    con.execute(f"CREATE TABLE data AS SELECT * FROM read_parquet('{literal}')")
    con.execute("SET memory_limit='512MB'")
    con.execute("SET enable_external_access=false")
    try:
        con.execute("SET lock_configuration=true")
    except duckdb.Error:
        logger.warning("This DuckDB version could not lock its configuration.")
    return con


def _json_safe(value):
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.date().isoformat() if isinstance(value, dt.datetime) and value.time() == dt.time(0) else value.isoformat()
    return str(value)


def run_query(con, sql: str, max_rows: int = MAX_ROWS, timeout: int = TIMEOUT_SECONDS) -> dict:
    timer = threading.Timer(timeout, con.interrupt)
    timer.start()
    try:
        cursor = con.execute(sql)
        if cursor.description is None:
            raise QueryError("The query did not return a result.")
        columns = [item[0] for item in cursor.description]
        fetched = cursor.fetchmany(max_rows + 1)
    except duckdb.Error as exc:
        raise QueryError(str(exc)[:400]) from exc
    finally:
        timer.cancel()

    truncated = len(fetched) > max_rows
    rows = [[_json_safe(v) for v in row] for row in fetched[:max_rows]]
    return {"columns": columns, "rows": rows, "truncated": truncated}