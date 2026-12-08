import hashlib

import polars as pl
import pytest

from ai_assistant.duckdb_runner import QueryError, open_connection, run_query
from ai_assistant.sql_guard import GuardError, validate_sql

GOOD = [
    "SELECT product, SUM(revenue) AS r FROM data GROUP BY product ORDER BY r DESC LIMIT 5",
    "WITH m AS (SELECT date_trunc('month', order_date) AS month, sum(revenue) AS rev FROM data GROUP BY 1) "
    "SELECT * FROM m ORDER BY month",
    "SELECT * FROM data WHERE region = 'a;b' LIMIT 10;",
    'SELECT "Order Date", "Create Date" FROM data LIMIT 5',
]
BAD = [
    "DROP TABLE data", "SELECT 1; DROP TABLE data", "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_parquet('x.parquet'), data", "SELECT * FROM 'secrets.csv'", "COPY data TO 'out.csv'",
    "ATTACH 'x.db'", "SELECT * FROM information_schema.tables", "PRAGMA database_list",
    "INSERT INTO data VALUES (1)", "UPDATE data SET revenue = 0", "SELECT * FROM glob('*')",
    "SELECT * FROM data -- hello", "SELECT 1", "",
]


@pytest.mark.parametrize("sql", GOOD)
def test_allows_safe_queries(sql):
    assert validate_sql(sql)


@pytest.mark.parametrize("sql", BAD)
def test_rejects_dangerous_queries(sql):
    with pytest.raises(GuardError):
        validate_sql(sql)


def test_runner_cannot_modify_or_write_files(tmp_path):
    """Second lock: even if the guard were bypassed, DuckDB itself refuses file access."""
    parquet = tmp_path / "cleaned.parquet"
    pl.DataFrame({"a": [1, 2, 3]}).write_parquet(parquet)
    before = hashlib.sha256(parquet.read_bytes()).hexdigest()
    con = open_connection(parquet)
    attacks = ["COPY data TO 'stolen.csv'", f"COPY data TO '{parquet.as_posix()}' (FORMAT PARQUET)",
               "ATTACH 'other.db'", "SELECT * FROM read_csv('/etc/passwd')"]
    for sql in attacks:
        with pytest.raises(QueryError):
            run_query(con, sql)
    con.close()
    assert hashlib.sha256(parquet.read_bytes()).hexdigest() == before
    assert not (tmp_path / "stolen.csv").exists()