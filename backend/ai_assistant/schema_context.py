import polars as pl

from dashboards.columns import choose_roles, profile_columns

MAX_LISTED_VALUES = 30
TYPE_NAMES = {"numeric": "number", "datetime": "date", "text": "text", "boolean": "boolean"}


def build_schema(frame: pl.DataFrame, roles: dict | None = None, include_values: bool = True) -> dict:
    columns = profile_columns(frame)
    detected = choose_roles(columns, roles)

    described = []
    for col in columns:
        series = frame[col["name"]]
        item = {
            "name": col["name"],
            "type": TYPE_NAMES.get(col["kind"], "other"),
            "distinct": col["n_unique"],
            "missing": frame.height - col["non_null"],
        }
        if col["kind"] == "numeric" and col["min"] is not None:
            item["range"] = [col["min"], col["max"]]
        elif col["kind"] == "datetime" and col["non_null"]:
            item["range"] = [str(series.min()), str(series.max())]
        elif col["kind"] in ("text", "boolean") and include_values and 0 < col["n_unique"] <= MAX_LISTED_VALUES:
            item["values"] = sorted(str(v)[:40] for v in series.drop_nulls().cast(pl.String).unique().to_list())
        described.append(item)

    return {"n_rows": frame.height, "columns": described, "roles": detected}


def _num(value) -> str:
    return f"{value:g}"


def schema_to_prompt(schema: dict) -> str:
    lines = [f"Table: data ({schema['n_rows']} rows)", "Columns:"]
    for col in schema["columns"]:
        detail = [col["type"]]
        if "range" in col:
            low, high = col["range"]
            detail.append(f"from {_num(low)} to {_num(high)}" if col["type"] == "number" else f"from {low} to {high}")
        if "values" in col:
            detail.append("values: " + ", ".join(f"'{v}'" for v in col["values"]))
        else:
            detail.append(f"{col['distinct']} distinct")
        if col["missing"]:
            detail.append(f"{col['missing']} empty")
        lines.append(f"- {col['name']} ({'; '.join(detail)})")

    roles = schema["roles"]
    lines.append("What the columns mean (detected automatically):")
    metric = roles["metric"]
    if metric["column"]:
        verb = {"sum": "added up", "mean": "averaged", "median": "median is used"}[metric["aggregation"]]
        lines.append(f"- Main number: {metric['column']} ({verb})")
    if roles["date"]:
        lines.append(f"- Main date column: {roles['date']['column']}")
    if roles["dimensions"]:
        lines.append("- Category columns: " + ", ".join(d["column"] for d in roles["dimensions"]))
    if roles["entity"]:
        lines.append(f"- Customers are identified by: {roles['entity']['column']}")
    if roles["order_key"]:
        lines.append(f"- {roles['order_key']['label']} are identified by: {roles['order_key']['column']}")
    return "\n".join(lines)