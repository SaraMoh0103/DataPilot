"""
Works out what every column MEANS for a dashboard, from its data and (only as a weight) its name:
which number to total (the metric), which column holds dates, which columns are categories, who the customers are.

Nothing here is specific to sales data. The data type and shape decide what is possible; names only rank the options.
"""
import re

import polars as pl

MAX_DIMENSION_LEVELS = 500   # a "category" with more distinct values than this is not a category
MAX_LEVEL_RATIO = 0.5        # a category repeats: at most half of the rows can hold a distinct value
MIN_COVERAGE = 0.5           # a column that is mostly empty is not used to summarize the data


class DashboardError(ValueError):
    """The request cannot be answered (for example a filter on a column that does not exist)."""


# Name words only add a weight. Unknown names get 0 and the AI review (or the data) decides.
METRIC_WEIGHTS = {
    "revenue": 10, "sales": 9, "turnover": 9, "gmv": 9, "income": 8, "amount": 7, "profit": 7, "total": 6,
    "spend": 5, "spending": 5, "cost": 4, "expense": 4, "expenses": 4, "payment": 4, "value": 3,
    "quantity": 3, "qty": 3, "units": 3, "volume": 3, "count": 2,
    "price": 2, "salary": 2, "wage": 2, "fee": 2, "score": 1, "rating": 1, "discount": 1, "age": 1,
}
SUM_TOKENS = {
    "revenue", "sales", "turnover", "gmv", "income", "amount", "profit", "total", "spend", "spending", "cost",
    "expense", "expenses", "payment", "quantity", "qty", "units", "volume", "count",
}
AVERAGE_WORDS = {"avg", "average", "mean", "per", "rate", "ratio", "pct", "percent", "percentage"}
AVERAGE_TOKENS = {
    "price", "age", "discount", "rating", "score", "margin", "temperature", "temp", "height", "salary", "wage",
    "fee", "duration", "length", "speed",
}
NOT_A_METRIC = {
    "id", "uuid", "guid", "code", "zip", "postal", "phone", "mobile", "latitude", "longitude", "lat", "lon", "lng",
    "index", "year", "month", "day", "week", "quarter",
}
DATE_WEIGHTS = {
    "date": 5, "time": 4, "timestamp": 4, "created": 4, "ordered": 4, "order": 3, "purchase": 3, "invoice": 3,
    "sale": 3, "transaction": 3, "day": 2, "period": 2, "month": 2, "updated": 1,
}
DIMENSION_WEIGHTS = {
    "product": 6, "region": 5, "category": 5, "country": 5, "city": 4, "segment": 4, "channel": 4,
    "department": 4, "store": 3, "branch": 3, "type": 3, "brand": 3, "status": 2, "gender": 2, "state": 3,
}
IDENTITY_TOKENS = {"id", "uuid", "guid", "sku", "code", "phone", "mobile", "email", "url", "iban", "barcode"}
ENTITY_TOKENS = {
    "customer", "client", "user", "buyer", "member", "patient", "employee", "student", "account", "visitor",
    "subscriber", "guest",
}
ORDER_TOKENS = {
    "order": "Orders", "invoice": "Invoices", "transaction": "Transactions", "txn": "Transactions",
    "receipt": "Receipts", "ticket": "Tickets", "booking": "Bookings",
}
AGGREGATIONS = ("sum", "mean", "median")


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------
def tokens(name: str) -> list[str]:
    """'UnitPrice' / 'unit_price' / 'Unit Price' -> ['unit', 'price']. Letters of any language are kept."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name))
    return [token for token in re.split(r"[\W_]+", spaced.lower()) if token]


def humanize(name: str) -> str:
    return " ".join(tokens(name)) or str(name)


def _weight(words: list[str], table: dict) -> int:
    return max((table.get(w, table.get(w.rstrip("s"), 0)) for w in words), default=0)


def _capitalize(text: str) -> str:
    return text[:1].upper() + text[1:]


def metric_label(column: str, aggregation: str) -> str:
    base = humanize(column)
    words = tokens(column)
    if words and words[0] in ("total", "average", "avg", "mean", "median"):
        return _capitalize(base)
    return f"{ {'sum': 'Total', 'mean': 'Average', 'median': 'Median'}[aggregation] } {base}"


# ---------------------------------------------------------------------------
# Step 1: describe every column
# ---------------------------------------------------------------------------
def _kind(dtype) -> str:
    base = dtype.base_type()
    if base == pl.Boolean:
        return "boolean"
    if base in (pl.Date, pl.Datetime):
        return "datetime"
    if dtype.is_numeric():
        return "numeric"
    if base in (pl.String, pl.Categorical, pl.Enum):
        return "text"
    return "other"


def profile_columns(frame: pl.DataFrame) -> list[dict]:
    n_rows = frame.height
    columns = []
    for position, (name, dtype) in enumerate(frame.schema.items()):
        series = frame[name]
        non_null = n_rows - series.null_count()
        kind = _kind(dtype)
        n_unique = int(series.drop_nulls().n_unique()) if kind != "other" and non_null else 0
        info = {
            "name": name, "position": position, "kind": kind, "tokens": tokens(name),
            "non_null": non_null, "coverage": (non_null / n_rows) if n_rows else 0.0,
            "n_unique": n_unique, "unique_ratio": (n_unique / non_null) if non_null else 0.0,
            "constant": n_unique <= 1, "min": None, "max": None,
        }
        if kind == "numeric" and non_null:
            info["min"], info["max"] = float(series.min()), float(series.max())
        columns.append(info)
    return columns


# ---------------------------------------------------------------------------
# Step 2: decide the roles
# ---------------------------------------------------------------------------
def default_aggregation(column: dict) -> tuple[str, str]:
    words = set(column["tokens"])
    if words & AVERAGE_WORDS:
        return "mean", "its name says it is already an average or a rate"
    if words & SUM_TOKENS:
        return "sum", "amounts like this add up"
    if words & AVERAGE_TOKENS:
        return "mean", "values like this are averaged, not added"
    if column["min"] is not None and column["min"] >= 0 and column["max"] <= 1:
        return "mean", "values between 0 and 1 are shares or rates"
    return "mean", "adding values of this kind rarely makes sense, so the average is shown"


def _is_identifier(column: dict, role: dict) -> bool:
    return bool(
        role.get("is_identifier") or role.get("is_key") or set(column["tokens"]) & IDENTITY_TOKENS
        or (column["kind"] == "text" and column["unique_ratio"] >= 0.9)
    )


def choose_roles(columns: list[dict], roles: dict | None = None, hints: dict | None = None,
                 overrides: dict | None = None) -> dict:
    """
    `roles`: the stored column roles of the quality report (optional). `hints`: validated AI answer (optional).
    `overrides`: what the user picked in the dashboard (metric, date, agg). Invalid picks raise DashboardError.
    """
    roles, hints, overrides = roles or {}, hints or {}, overrides or {}
    identifier = {c["name"]: _is_identifier(c, roles.get(c["name"], {})) for c in columns}
    by_name = {c["name"]: c for c in columns}

    # ---- metric candidates: numbers that are not identifiers, not constant, not obviously a date part or a code
    metrics = []
    for c in columns:
        if c["kind"] != "numeric" or c["constant"] or identifier[c["name"]] or set(c["tokens"]) & NOT_A_METRIC:
            continue
        aggregation, why = default_aggregation(c)
        metrics.append({"column": c["name"], "weight": _weight(c["tokens"], METRIC_WEIGHTS), "position": c["position"],
                        "aggregation": aggregation, "reason": why})
    metrics.sort(key=lambda m: (-m["weight"], m["position"]))
    metric_names = [m["column"] for m in metrics]

    ambiguous = bool(metrics) and metrics[0]["weight"] == 0

    chosen, source = None, "rules"
    if overrides.get("metric") is not None:
        if overrides["metric"] not in metric_names:
            raise DashboardError(f"'{overrides['metric']}' cannot be used as the number to summarize.")
        chosen, source = next(m for m in metrics if m["column"] == overrides["metric"]), "user"
    elif hints.get("metric") in metric_names:
        chosen, source = next(m for m in metrics if m["column"] == hints["metric"]), "ai"
    elif metrics:
        chosen, source = metrics[0], ("fallback" if metrics[0]["weight"] == 0 else "rules")

    if chosen is None:
        metric = {"column": None, "label": "Records", "aggregation": "count", "source": "fallback",
                  "reason": "there is no numeric column to total, so rows are counted"}
    else:
        aggregation, reason = chosen["aggregation"], chosen["reason"]
        if overrides.get("agg") is not None:
            if overrides["agg"] not in AGGREGATIONS:
                raise DashboardError(f"The summary must be one of: {', '.join(AGGREGATIONS)}.")
            aggregation, reason = overrides["agg"], "chosen by the user"
        metric = {"column": chosen["column"], "label": metric_label(chosen["column"], aggregation),
                  "aggregation": aggregation, "source": source, "reason": reason}

    # ---- date
    dates = []
    for c in columns:
        if c["kind"] == "datetime" and c["coverage"] >= MIN_COVERAGE and c["n_unique"] >= 2:
            dates.append({"column": c["name"], "weight": _weight(c["tokens"], DATE_WEIGHTS),
                          "n_unique": c["n_unique"], "position": c["position"]})
    dates.sort(key=lambda d: (-d["weight"], -d["n_unique"], d["position"]))
    date_names = [d["column"] for d in dates]
    date = None
    if overrides.get("date") is not None:
        if overrides["date"] not in date_names:
            raise DashboardError(f"'{overrides['date']}' is not a date column that can be used.")
        date = overrides["date"]
    elif hints.get("date") in date_names:
        date = hints["date"]
    elif dates:
        date = dates[0]["column"]

    # ---- categories (dimensions)
    dimensions = []
    for c in columns:
        if c["kind"] not in ("text", "boolean") or identifier[c["name"]] or c["coverage"] < MIN_COVERAGE:
            continue
        if not 2 <= c["n_unique"] <= MAX_DIMENSION_LEVELS or c["unique_ratio"] > MAX_LEVEL_RATIO:
            continue
        levels = c["n_unique"]
        name_weight = _weight(c["tokens"], DIMENSION_WEIGHTS)
        shape_bonus = 2 if levels <= 15 else (1 if levels <= 50 else 0)
        dimensions.append({"column": c["name"], "label": humanize(c["name"]), "levels": levels,
                           "weight": name_weight, "score": name_weight + shape_bonus, "position": c["position"]})
    dimensions.sort(key=lambda d: (-d["score"], d["levels"], d["position"]))
    hinted = [name for name in hints.get("dimensions", []) if name in {d["column"] for d in dimensions}]
    if hinted:
        dimensions.sort(key=lambda d: (hinted.index(d["column"]) if d["column"] in hinted else len(hinted)))
    if len(dimensions) >= 2 and max(d["weight"] for d in dimensions) == 0:
        ambiguous = True

    # ---- who the customers are, and what an "order" is
    entity = None
    wanted = hints.get("entity")
    for c in columns:
        words = set(c["tokens"])
        if c["kind"] not in ("text", "numeric") or c["n_unique"] < 2 or c["coverage"] < MIN_COVERAGE:
            continue
        looks_like_entity = bool(words & ENTITY_TOKENS) and (identifier[c["name"]] or "id" in words)
        if (wanted == c["name"]) or (wanted is None and looks_like_entity):
            token = next((t for t in c["tokens"] if t in ENTITY_TOKENS), c["tokens"][0] if c["tokens"] else "item")
            entity = {"column": c["name"], "label": _capitalize(token) + ("" if token.endswith("s") else "s")}
            break

    order_key = None
    for c in columns:
        words = set(c["tokens"])
        if c["kind"] in ("text", "numeric") and c["n_unique"] >= 2 and words & set(ORDER_TOKENS) \
                and (identifier[c["name"]] or "number" in words or "no" in words):
            token = next(t for t in c["tokens"] if t in ORDER_TOKENS)
            order_key = {"column": c["name"], "label": ORDER_TOKENS[token], "singular": token if token != "txn" else "transaction"}
            break

    return {
        "metric": metric,
        "metrics": [{"column": m["column"], "label": metric_label(m["column"], m["aggregation"]),
                     "aggregation": m["aggregation"]} for m in metrics],
        "date": ({"column": date, "label": humanize(date)} if date else None),
        "dates": [{"column": d["column"], "label": humanize(d["column"])} for d in dates],
        "dimensions": dimensions,
        "entity": entity,
        "order_key": order_key,
        "ambiguous": ambiguous and not overrides.get("metric"),
    }


def validate_hints(hints, columns: list[dict]) -> dict:
    """Keep only what the data can support: names that exist, with the right kind of column."""
    if not isinstance(hints, dict):
        return {}
    by_name = {c["name"]: c for c in columns}
    clean = {}
    metric = hints.get("metric")
    if metric in by_name and by_name[metric]["kind"] == "numeric" and not by_name[metric]["constant"]:
        clean["metric"] = metric
    date = hints.get("date")
    if date in by_name and by_name[date]["kind"] == "datetime":
        clean["date"] = date
    dims = hints.get("dimensions")
    if isinstance(dims, list):
        clean["dimensions"] = [d for d in dims if d in by_name and by_name[d]["kind"] in ("text", "boolean")]
    entity = hints.get("entity")
    if entity in by_name and by_name[entity]["kind"] in ("text", "numeric"):
        clean["entity"] = entity
    return clean