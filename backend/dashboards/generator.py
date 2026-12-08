"""
Builds the dashboard (KPIs and the best chart for each question) for ANY cleaned table.

Which chart is chosen depends on the data relationship, not on column names:
  values over time ........... line (bar when there are fewer than 3 periods)
  few parts of a whole ....... donut (3-6 values, additive measure, no negatives; at most one)
  many categories ............ ranked horizontal bar (top 10)
  spread of individual values  histogram (extreme 2% hidden), or a bar of counts when there are few distinct values
  two numbers moving together  scatter (only when the rank correlation is strong)
All numbers come from DuckDB queries. Column names are quoted and values are parameters, never pasted into SQL.
"""
import datetime as dt
from decimal import Decimal

import duckdb
import numpy as np
import polars as pl

from dashboards.columns import DashboardError, choose_roles, humanize, profile_columns, validate_hints

TOP_N = 10
MAX_DIMENSION_CHARTS = 3
MAX_FILTER_COLUMNS = 12
MAX_FILTER_VALUES = 100
MAX_VALUES_PER_FILTER = 200
DONUT_MIN_LEVELS, DONUT_MAX_LEVELS = 3, 6
SCATTER_MIN_RHO = 0.5
SCATTER_MAX_CANDIDATES = 12
SCATTER_POINTS = 1000
HISTOGRAM_MIN_ROWS = 30
DISCRETE_MAX_LEVELS = 12


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _q(name: str) -> str:
    """Quote a column name for SQL (names come from the data, so they are never pasted in as they are)."""
    return '"' + str(name).replace('"', '""') + '"'


def _num(value):
    if value is None:
        return None
    number = float(value) if isinstance(value, (Decimal, int, float, np.integer, np.floating)) else None
    if number is None or number != number or number in (float("inf"), float("-inf")):
        return None
    return round(number, 4)


def _trim(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _parse_date(text, which: str):
    if text is None or text == "":
        return None
    try:
        return dt.date.fromisoformat(str(text)[:10])
    except ValueError:
        raise DashboardError(f"'{text}' is not a valid {which} date. Use YYYY-MM-DD.") from None


class _Data:
    def __init__(self, frame: pl.DataFrame):
        self.con = duckdb.connect()
        self.con.register("data", frame.to_arrow())

    def rows(self, sql: str, params=()):
        return self.con.execute(sql, list(params)).fetchall()

    def frame(self, sql: str, params=()) -> pl.DataFrame:
        """Result as a Polars frame. DuckDB renamed its Arrow methods across versions, so try the known names."""
        relation = self.con.sql(sql, params=list(params))
        for name in ("to_arrow_table", "fetch_arrow_table", "arrow"):
            method = getattr(relation, name, None)
            if method is not None:
                table = method()
                if hasattr(table, "read_all"):
                    table = table.read_all()
                return pl.from_arrow(table)
        raise RuntimeError("This DuckDB version cannot return Arrow results.")

    def close(self):
        self.con.close()


def _where(parts: list[str], extra: str | None = None) -> str:
    conditions = parts + ([extra] if extra else [])
    return ("WHERE " + " AND ".join(conditions)) if conditions else ""


def _build_filters(date_column, date_from, date_to, filters, filterable: set):
    parts, params = [], []
    if date_from or date_to:
        if date_column is None:
            raise DashboardError("This dataset has no date column to filter on.")
        if date_from and date_to and date_from > date_to:
            raise DashboardError("The start date is after the end date.")
        if date_from:
            parts.append(f"CAST({_q(date_column)} AS DATE) >= ?")
            params.append(date_from)
        if date_to:
            parts.append(f"CAST({_q(date_column)} AS DATE) <= ?")
            params.append(date_to)
    for column, values in (filters or {}).items():
        if column not in filterable:
            raise DashboardError(f"Cannot filter on '{column}'.")
        ok = isinstance(values, list) and 0 < len(values) <= MAX_VALUES_PER_FILTER \
            and all(isinstance(v, (str, int, float, bool)) for v in values)
        if not ok:
            raise DashboardError(f"The filter for '{column}' must be a short list of values.")
        parts.append(f"CAST({_q(column)} AS VARCHAR) IN ({', '.join('?' for _ in values)})")
        params.extend(str(v).lower() if isinstance(v, bool) else str(v) for v in values)
    return parts, params


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------
def _granularity(span_days: int) -> str:
    if span_days <= 62:
        return "day"
    if span_days <= 150:
        return "week"
    if span_days <= 1826:
        return "month"
    return "quarter"


def _next_period(day: dt.date, granularity: str) -> dt.date:
    if granularity == "day":
        return day + dt.timedelta(days=1)
    if granularity == "week":
        return day + dt.timedelta(days=7)
    month = day.month + (1 if granularity == "month" else 3)
    return dt.date(day.year + (month - 1) // 12, (month - 1) % 12 + 1, 1)


def _period_end(day: dt.date, granularity: str) -> dt.date:
    return day if granularity == "day" else _next_period(day, granularity) - dt.timedelta(days=1)


def _period_label(day: dt.date, granularity: str) -> str:
    if granularity == "month":
        return day.strftime("%b %Y")
    if granularity == "quarter":
        return f"Q{(day.month - 1) // 3 + 1} {day.year}"
    if granularity == "week":
        return "Week of " + day.strftime("%d %b %Y")
    return day.strftime("%d %b %Y")


def _trend(data, plan, measure, parts, params, additive, notes):
    """Returns (chart or None, growth KPI or None, granularity or None)."""
    metric_label = plan["metric"]["label"]
    d = f"CAST({_q(plan['date']['column'])} AS DATE)"
    clause = _where(parts, f"{d} IS NOT NULL")
    low, high = data.rows(f"SELECT MIN({d}), MAX({d}) FROM data {clause}", params)[0]
    if low is None:
        return None, None, None

    granularity = _granularity((high - low).days)
    rows = data.rows(
        f"SELECT CAST(date_trunc('{granularity}', {d}) AS DATE) AS period, {measure} FROM data {clause} "
        "GROUP BY 1 ORDER BY 1", params)
    found = {period: _num(value) for period, value in rows}
    fill = 0.0 if additive else None   # a period with no rows adds up to 0; an average of nothing is unknown
    series, cursor = [], min(found)
    while cursor <= max(found):
        series.append((cursor, found.get(cursor, fill)))
        cursor = _next_period(cursor, granularity)

    chart_type = "line" if len(series) >= 3 else "bar"
    why = (f"Line chart: shows how {metric_label.lower()} changes over time, which is what a line does best."
           if chart_type == "line" else
           f"Bar chart: there are only {len(series)} {granularity}s of data, too few for a trend line.")
    chart = {
        "id": "trend", "type": chart_type, "title": f"{metric_label} by {granularity}", "why": why,
        "granularity": granularity, "metric": metric_label,
        "x": [p.isoformat() for p, _ in series], "labels": [_period_label(p, granularity) for p, _ in series],
        "y": [v for _, v in series],
    }

    # growth: the last two periods, but only periods the data fully covers
    def covered(period):
        return _period_end(period, granularity) <= high and (period != series[0][0] or low <= period)

    usable = list(series)
    if len(usable) >= 2 and not covered(usable[-1][0]):
        notes.append(f"Growth ignores the latest {granularity} ({_period_label(usable[-1][0], granularity)}) "
                     "because the data does not cover all of it.")
        usable = usable[:-1]
    growth = None
    if len(usable) >= 2 and covered(usable[-1][0]) and covered(usable[-2][0]):
        (p_prev, v_prev), (p_last, v_last) = usable[-2], usable[-1]
        if v_prev not in (None, 0) and v_last is not None:
            growth = {
                "id": "growth", "label": f"{metric_label} vs previous {granularity}", "format": "percent",
                "value": round((v_last - v_prev) / abs(v_prev) * 100, 2),
                "detail": f"{_period_label(p_last, granularity)} vs {_period_label(p_prev, granularity)}",
            }
    return chart, growth, granularity


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
def _by_dimension(data, column, measure, parts, params):
    c = _q(column)
    rows = data.rows(
        f"SELECT CAST({c} AS VARCHAR) AS label, {measure} AS value, COUNT(*) AS n FROM data "
        f"{_where(parts, f'{c} IS NOT NULL')} GROUP BY 1 ORDER BY value DESC NULLS LAST, label", params)
    return [(label, _num(value), int(n)) for label, value, n in rows]


def _dimension_charts(plan, results, additive):
    metric_label, metric_lower = plan["metric"]["label"], plan["metric"]["label"].lower()
    donut = None
    if additive:
        eligible = [
            (dim, rows) for dim, rows in results
            if DONUT_MIN_LEVELS <= len(rows) <= DONUT_MAX_LEVELS
            and all(v is not None and v >= 0 for _, v, _ in rows) and sum(v for _, v, _ in rows) > 0
        ]
        if eligible:
            donut = min(eligible, key=lambda item: len(item[1]))   # fewest slices reads best; ties keep rank order

    charts = []
    for dim, rows in results:
        title = f"{metric_label} by {dim['label']}"
        if donut and dim["column"] == donut[0]["column"]:
            total = sum(v for _, v, _ in rows)
            charts.append({
                "id": f"donut:{dim['column']}", "type": "donut", "title": title, "metric": metric_label,
                "why": (f"Donut chart: {dim['label']} has only {len(rows)} values and they add up to a whole, "
                        "so each slice shows its share."),
                "labels": [l for l, _, _ in rows], "values": [v for _, v, _ in rows],
                "shares": [round(v / total * 100, 1) for _, v, _ in rows],
            })
            continue
        shown, more = rows[:TOP_N], max(len(rows) - TOP_N, 0)
        why = (f"Bar chart: compares {metric_lower} across the {len(rows)} values of {dim['label']}, "
               "ranked so the biggest stands out.")
        if more:
            why = (f"Bar chart: {dim['label']} has {len(rows)} values, so the top {TOP_N} are ranked "
                   f"and {more} smaller ones are left out.")
        charts.append({
            "id": f"bar:{dim['column']}", "type": "bar", "orientation": "h", "title": title, "metric": metric_label,
            "why": why, "labels": [l for l, _, _ in shown], "values": [v for _, v, _ in shown],
            "counts": [n for _, _, n in shown], "more_levels": more,
        })
    return charts


# ---------------------------------------------------------------------------
# Distribution and relationship
# ---------------------------------------------------------------------------
def _distribution_chart(data, plan, parts, params):
    column = plan["metric"]["column"]
    c = _q(column)
    frame = data.frame(f"SELECT {c} AS v FROM data {_where(parts, f'{c} IS NOT NULL')}", params)
    values = frame["v"].cast(pl.Float64).to_numpy()
    values = values[np.isfinite(values)]
    if len(values) < HISTOGRAM_MIN_ROWS:
        return None
    label = humanize(column)

    distinct, counts = np.unique(values, return_counts=True)
    if len(distinct) <= DISCRETE_MAX_LEVELS:
        if len(distinct) < 2:
            return None
        return {
            "id": f"values:{column}", "type": "bar", "orientation": "v", "title": f"How often each {label} value occurs",
            "metric": label, "labels": [_trim(v) for v in distinct], "values": [int(n) for n in counts],
            "counts": [int(n) for n in counts], "more_levels": 0,
            "why": f"Bar chart: {label} only takes {len(distinct)} different values, so counting each is clearer than a histogram.",
        }

    low, high = (float(x) for x in np.percentile(values, [1, 99]))
    if low == high:
        low, high = float(values.min()), float(values.max())
    if low == high:
        return None
    inside = values[(values >= low) & (values <= high)]
    bins = int(np.clip(len(np.histogram_bin_edges(inside, bins="auto")) - 1, 8, 40))
    heights, edges = np.histogram(inside, bins=bins, range=(low, high))
    return {
        "id": f"histogram:{column}", "type": "histogram", "title": f"Distribution of {label} per row",
        "metric": label, "bin_edges": [round(float(e), 4) for e in edges], "counts": [int(h) for h in heights],
        "clipped": {
            "excluded": int(len(values) - len(inside)), "below": int((values < low).sum()),
            "above": int((values > high).sum()), "lowest": _num(values.min()), "highest": _num(values.max()),
        },
        "why": (f"Histogram: shows how individual {label} values are spread out. The extreme 1% at each end "
                "are left out so the typical range is readable."),
    }


def _scatter_chart(data, plan, parts, params):
    metric = plan["metric"]["column"]
    others = [m["column"] for m in plan["metrics"] if m["column"] != metric][:SCATTER_MAX_CANDIDATES]
    if not others:
        return None
    columns = [metric] + others
    frame = data.frame(f"SELECT {', '.join(_q(c) + ' AS ' + _q(c) for c in columns)} FROM data {_where(parts)}", params)

    best = None
    for other in others:
        pair = frame.select([pl.col(metric).cast(pl.Float64), pl.col(other).cast(pl.Float64)]).drop_nulls()
        if pair.height < 50:
            continue
        rho = pair.select(pl.corr(metric, other, method="spearman")).item()
        if rho is not None and rho == rho and (best is None or abs(rho) > abs(best[1])):
            best = (other, rho, pair)
    if best is None or abs(best[1]) < SCATTER_MIN_RHO:
        return None

    other, rho, pair = best
    x_low, x_high = np.percentile(pair[other].to_numpy(), [1, 99])
    y_low, y_high = np.percentile(pair[metric].to_numpy(), [1, 99])
    inside = pair.filter(pl.col(other).is_between(x_low, x_high) & pl.col(metric).is_between(y_low, y_high))
    if inside.height < 30:
        return None
    sample = inside.sample(n=min(SCATTER_POINTS, inside.height), seed=0)
    x_label, y_label = humanize(other), humanize(metric)
    return {
        "id": f"scatter:{other}:{metric}", "type": "scatter", "title": f"{y_label} against {x_label}",
        "x_title": x_label, "y_title": y_label, "x": [_num(v) for v in sample[other].to_list()],
        "y": [_num(v) for v in sample[metric].to_list()], "spearman": round(float(rho), 3),
        "points_shown": sample.height, "excluded": pair.height - inside.height,
        "why": (f"Scatter plot: {x_label} and {y_label} move together (rank correlation {rho:.2f}). "
                "It shows a relationship, not a cause."),
    }


# ---------------------------------------------------------------------------
# The dashboard
# ---------------------------------------------------------------------------
def _filter_options(data, plan):
    options = []
    for dim in plan["dimensions"][:MAX_FILTER_COLUMNS]:
        c = _q(dim["column"])
        rows = data.rows(f"SELECT CAST({c} AS VARCHAR), COUNT(*) FROM data WHERE {c} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1")
        options.append({
            "column": dim["column"], "label": dim["label"], "levels": len(rows), "truncated": len(rows) > MAX_FILTER_VALUES,
            "values": [{"value": v, "count": int(n)} for v, n in rows[:MAX_FILTER_VALUES]],
        })
    return options


def build_dashboard(frame: pl.DataFrame, roles: dict | None = None, hints_provider=None, overrides: dict | None = None,
                    date_from=None, date_to=None, filters: dict | None = None) -> dict:
    """
    `roles`: stored column roles of the quality report (optional).
    `hints_provider(columns, plan)`: called ONLY when the column names do not reveal what the data means; it may
    return AI hints, which are validated against the real columns before use. `overrides`: metric, date, agg.
    """
    if frame.width == 0 or frame.height == 0:
        raise DashboardError("The cleaned dataset has no rows to summarize.")

    columns = profile_columns(frame)
    plan = choose_roles(columns, roles, None, overrides)
    if plan["ambiguous"] and hints_provider is not None:
        try:
            hints = validate_hints(hints_provider(columns, plan), columns)
        except Exception:   # the AI is optional: the data-driven choice stands
            hints = {}
        if hints:
            plan = choose_roles(columns, roles, hints, overrides)

    date_from, date_to = _parse_date(date_from, "start"), _parse_date(date_to, "end")
    metric, date = plan["metric"], plan["date"]
    filterable = {d["column"] for d in plan["dimensions"][:MAX_FILTER_COLUMNS]}
    parts, params = _build_filters(date["column"] if date else None, date_from, date_to, filters, filterable)

    measure = "COUNT(*)" if metric["column"] is None else \
        {"sum": "SUM", "mean": "AVG", "median": "MEDIAN"}[metric["aggregation"]] + f"({_q(metric['column'])})"
    additive = metric["aggregation"] in ("sum", "count")
    notes: list[str] = []

    data = _Data(frame)
    try:
        date_info = None
        if date:
            d = f"CAST({_q(date['column'])} AS DATE)"
            low, high = data.rows(f"SELECT MIN({d}), MAX({d}) FROM data")[0]
            date_info = {"column": date["column"], "label": date["label"], "min": low.isoformat() if low else None,
                         "max": high.isoformat() if high else None}

        result = {
            "detected": {
                "metric": metric,
                "date": date,
                "dimensions": [{"column": d["column"], "label": d["label"], "levels": d["levels"]} for d in plan["dimensions"]],
                "entity": plan["entity"], "order_key": plan["order_key"], "granularity": None,
            },
            "options": {"metrics": plan["metrics"], "dates": plan["dates"], "aggregations": ["sum", "mean", "median"]},
            "filters": {"date": date_info, "dimensions": _filter_options(data, plan)},
            "applied": {"from": date_from.isoformat() if date_from else None, "to": date_to.isoformat() if date_to else None,
                        "filters": filters or {}},
            "overview": {"rows": 0, "rows_total": frame.height, "columns": frame.width},
            "empty": False, "kpis": [], "charts": [], "notes": notes,
        }

        select = ["COUNT(*)", measure]
        if plan["order_key"]:
            select.append(f"COUNT(DISTINCT {_q(plan['order_key']['column'])})")
        if plan["entity"]:
            select.append(f"COUNT(DISTINCT {_q(plan['entity']['column'])})")
        totals = data.rows(f"SELECT {', '.join(select)} FROM data {_where(parts)}", params)[0]
        n_rows = int(totals[0])
        result["overview"]["rows"] = n_rows
        if n_rows == 0:
            result.update(empty=True)
            notes.append("No rows match the current filters.")
            return result

        metric_total = _num(totals[1])
        cursor = 2
        order_count, order_label, order_singular = n_rows, "Records", "record"
        if plan["order_key"]:
            order_count, order_label, order_singular = int(totals[cursor]), plan["order_key"]["label"], plan["order_key"]["singular"]
            cursor += 1
        entity_count = int(totals[cursor]) if plan["entity"] else None

        kpis = []
        if metric["column"] is not None:
            kpis.append({"id": "metric", "label": metric["label"], "value": metric_total, "format": "number"})
        kpis.append({"id": "records", "label": order_label, "value": order_count, "format": "number"})
        if metric["column"] is not None and metric["aggregation"] == "sum" and order_count and metric_total is not None:
            kpis.append({"id": "per_record", "label": f"Average {humanize(metric['column'])} per {order_singular}",
                         "value": round(metric_total / order_count, 4), "format": "number"})
        if entity_count is not None:
            kpis.append({"id": "entity", "label": plan["entity"]["label"], "value": entity_count, "format": "number"})

        charts = []
        if date:
            trend, growth, granularity = _trend(data, plan, measure, parts, params, additive, notes)
            result["detected"]["granularity"] = granularity
            if trend:
                charts.append(trend)
            if growth:
                kpis.append(growth)

        results = []
        for dim in plan["dimensions"][:MAX_DIMENSION_CHARTS]:
            rows = _by_dimension(data, dim["column"], measure, parts, params)
            if len(rows) < 2:
                notes.append(f"Only one value of {dim['label']} is in the current selection, so its chart is hidden.")
                continue
            results.append((dim, rows))
        charts.extend(_dimension_charts(plan, results, additive))
        for dim, rows in results:
            kpis.append({"id": f"top:{dim['column']}", "label": f"Top {dim['label']}" + ("" if additive else " (highest average)"),
                         "value": rows[0][0], "format": "text", "metric_value": rows[0][1]})

        if metric["column"] is not None:
            for extra in (_distribution_chart(data, plan, parts, params), _scatter_chart(data, plan, parts, params)):
                if extra:
                    charts.append(extra)
                    if extra["type"] == "histogram" and extra["clipped"]["excluded"]:
                        notes.append(f"The distribution chart leaves out {extra['clipped']['excluded']:,} extreme values "
                                     f"(the largest is {extra['clipped']['highest']:,}); they are still counted in the totals.")

        result["kpis"], result["charts"] = kpis, charts
        return result
    finally:
        data.close()