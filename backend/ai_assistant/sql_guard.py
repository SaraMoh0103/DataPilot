import re


class GuardError(ValueError):
    """The SQL is not allowed. The message is safe to show to the model and to log."""


BLOCKED_WORDS = {
    "insert", "update", "delete", "drop", "alter", "attach", "detach", "copy", "pragma", "create",
    "install", "load", "export", "import", "call", "truncate", "merge", "grant", "revoke", "vacuum",
    "checkpoint", "information_schema", "sqlite_master", "pg_catalog", "pg_tables",
}

# Functions that read files, the network, or the system. Quoted names are caught too ("read_csv"(...)).
BLOCKED_FUNCTIONS = re.compile(
    r'\b(?:read_\w+|\w+_scan|parquet_\w+|glob|getenv|current_setting|query|query_table|sniff_csv|'
    r'duckdb_\w+|pragma_\w+|which_secret)\b"?\s*\(',
    re.IGNORECASE,
)

_SINGLE_QUOTED = re.compile(r"'(?:[^']|'')*'")
_DOUBLE_QUOTED = re.compile(r'"(?:[^"]|"")*"')


def validate_sql(sql) -> str:
    """Return the SQL ready to run (no trailing semicolon) or raise GuardError."""
    if not isinstance(sql, str) or not sql.strip():
        raise GuardError("The query is empty.")

    text = sql.strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise GuardError("The query is empty.")

    if "$$" in text:
        raise GuardError("Dollar-quoted strings are not allowed.")

    no_strings = _SINGLE_QUOTED.sub("''", text)            # string contents hidden, identifiers kept
    skeleton = _DOUBLE_QUOTED.sub('""', no_strings)         # identifiers hidden too, for keyword checks

    if "--" in skeleton or "/*" in skeleton:
        raise GuardError("Comments are not allowed.")
    if ";" in skeleton:
        raise GuardError("Only one statement is allowed.")

    first_word = re.match(r"\s*\(*\s*([a-zA-Z_]+)", skeleton)
    if not first_word or first_word.group(1).lower() not in {"select", "with"}:
        raise GuardError("Only SELECT queries are allowed.")

    words = set(re.findall(r"[a-z_]+", skeleton.lower()))
    blocked = sorted(words & BLOCKED_WORDS)
    if blocked:
        raise GuardError(f"Not allowed in a query: {', '.join(blocked)}.")

    if BLOCKED_FUNCTIONS.search(no_strings):
        raise GuardError("File, network and system functions are not allowed.")

    # DuckDB can read a file with FROM 'file.csv'. A table name is never a quoted string.
    if re.search(r"\b(?:from|join)\s*'", text, re.IGNORECASE):
        raise GuardError("Only the data table can be queried.")

    if not re.search(r'\bdata\b|"data"', no_strings, re.IGNORECASE):
        raise GuardError("The query must read from the data table.")

    return text