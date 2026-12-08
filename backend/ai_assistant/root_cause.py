"""
"Why did X change?" answered with plain calculations. No LLM is used in this file.

Idea: total change = sum of the change of every segment. So for each category column we can say how much of the
total change each segment is responsible for, then drill into the biggest segment to find where inside it the
change is concentrated (for example "Product P, in region R").
"""
import datetime as dt
import logging

import polars as pl

from dashboards.columns import choose_roles, humanize, profile_columns

logger = logging.getLogger("datapilot.assistant")

MAX_DIMENSIONS = 4
TOP_SEGMENTS = 5
QUANTITY_TOKENS = {"quantity", "qty", "units"}
CONCENTRATED_PCT = 50.0   # a segment "explains" the change when it holds at least this share of it
MAX_DRILL_STEPS = 3


class RootCauseError(ValueError):
    """The investigation cannot be done. The message is written for the business owner."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _date(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def _next_month(day: dt.date) -> dt.date:
    return (day.replace(day=1) + dt.timedelta(days=32)).replace(day=1)


def period_label(period: dict) -> str:
    start, end = _date(period["start"]), _date(period["end"])
    if start.day == 1 and end == _next_month(start):
        return start.strftime("%b %Y")
    return f"{start.isoformat()} to {(end - dt.timedelta(days=1)).isoformat()}"


def _pct(change: float, base: float):
    return round(change / base * 100, 1) if base else None


def _round(value: float) -> float:
    return round(value, 4) if abs(value) < 1 else round(value, 2)


def default_periods(frame: pl.DataFrame, date_col: str) -> tuple[dict, dict]:
    """No periods given: compare the latest month in the data with the month before it."""
    last = frame[date_col].cast(pl.Date).drop_nulls().max()
    this_start = last.replace(day=1)
    prev_start = (this_start - dt.timedelta(days=1)).replace(day=1)
    return ({"start": prev_start.isoformat(), "end": this_start.isoformat()},
            {"start": this_start.isoformat(), "end": _next_month(this_start).isoformat()})


def _slice(frame: pl.DataFrame, date_col: str, period: dict) -> pl.DataFrame:
    day = pl.col(date_col).cast(pl.Date)
    return frame.filter((day >= _date(period["start"])) & (day < _date(period["end"])))


def _metric_expr(metric_col: str | None) -> pl.Expr:
    expr = pl.col(metric_col).sum() if metric_col else pl.len()
    return expr.cast(pl.Float64)


# ---------------------------------------------------------------------------
# Segments: who is responsible for the change?
# ---------------------------------------------------------------------------
def _aggregate(frame: pl.DataFrame, dims: list[str], expr: pl.Expr) -> pl.DataFrame:
    keyed = frame.with_columns([pl.col(d).cast(pl.String).fill_null("(missing)") for d in dims])
    return keyed.group_by(dims).agg(expr.alias("v"))


def _segments(a_df, b_df, dims: list[str], expr: pl.Expr, base_change: float) -> list[dict]:
    """Every segment of `dims`, biggest mover (in the direction of the total change) first."""
    a = _aggregate(a_df, dims, expr)
    b = _aggregate(b_df, dims, expr).rename({"v": "v_b"})
    joined = (
        a.join(b, on=dims, how="full", coalesce=True)
        .with_columns(pl.col("v").fill_null(0.0), pl.col("v_b").fill_null(0.0))
        .with_columns((pl.col("v_b") - pl.col("v")).alias("change"))
        .sort(["change", *dims], descending=[base_change > 0] + [False] * len(dims))
    )
    rows = []
    for row in joined.iter_rows(named=True):
        change = row["change"]
        rows.append({
            "values": {d: row[d] for d in dims},
            "segment": " / ".join(str(row[d]) for d in dims),
            "a": _round(row["v"]), "b": _round(row["v_b"]), "change": _round(change),
            "change_pct": _pct(change, row["v"]),
            "share_pct": round(change / base_change * 100, 1) if base_change else None,
        })
    return rows


# ---------------------------------------------------------------------------
# Supporting factors: orders, order size, customers, discount, units
# ---------------------------------------------------------------------------
def _factors(a_df, b_df, cols, detected, metric_col) -> list[dict]:
    order_col = (detected["order_key"] or {}).get("column")
    entity = detected["entity"]
    discount = next((c["name"] for c in cols if c["kind"] == "numeric" and "discount" in c["tokens"]), None)
    quantity = next((c["name"] for c in cols if c["kind"] == "numeric" and set(c["tokens"]) & QUANTITY_TOKENS
                     and c["name"] != metric_col), None)

    def measure(df):
        out = {"orders": df[order_col].n_unique() if order_col else df.height}
        if metric_col and out["orders"]:
            out["aov"] = float(df[metric_col].sum() or 0) / out["orders"]
        if entity:
            out["customers"] = df[entity["column"]].n_unique()
        if discount:
            out["discount"] = df[discount].mean()
        if quantity:
            out["units"] = float(df[quantity].sum() or 0)
        return out

    ma, mb = measure(a_df), measure(b_df)
    labels = {
        "orders": (detected["order_key"] or {}).get("label", "Records"),
        "aov": "Average order value" if order_col else "Average per record",
        "customers": f"Distinct {(entity or {}).get('label', 'customers').lower()}",
        "discount": f"Average {humanize(discount)}" if discount else "",
        "units": f"Total {humanize(quantity)}" if quantity else "",
    }
    factors = []
    for key in ("orders", "aov", "customers", "discount", "units"):
        if key in ma and key in mb and ma[key] is not None and mb[key] is not None:
            va, vb = float(ma[key]), float(mb[key])
            factors.append({"key": key, "label": labels[key], "a": _round(va), "b": _round(vb),
                            "change": _round(vb - va), "change_pct": _pct(vb - va, va)})
    return factors



def _drill(a_df, b_df, dims: list[str], expr: pl.Expr, total_change: float) -> list[dict]:
    """
    Walk down from the whole data to the narrowest place that still holds most of the change.
    At each step, among the category columns not used yet, take the one with the MOST segments (the finest) whose
    biggest segment holds at least half of the change left to explain. "Electronics" may hold more than
    "Smartphone", but "Smartphone" is the more useful answer, so the finer column wins.
    """
    if total_change == 0:
        return []
    steps, remaining, base = [], list(dims), total_change
    cur_a, cur_b = a_df, b_df
    while remaining and len(steps) < MAX_DRILL_STEPS:
        best = None
        for dim in remaining:
            found = _segments(cur_a, cur_b, [dim], expr, base)
            if len(found) < 2:      # fully inside what was already chosen: nothing new to learn
                continue
            top = found[0]
            if top["share_pct"] is None or top["share_pct"] < CONCENTRATED_PCT:
                continue
            key = (len(found), top["share_pct"])
            if best is None or key > best[0]:
                best = (key, dim, top)
        if best is None:
            break
        _, dim, top = best
        value = top["values"][dim]
        steps.append({"dimension": dim, "label": humanize(dim), "value": value, "a": top["a"], "b": top["b"],
                      "change": top["change"], "change_pct": top["change_pct"],
                      "share_of_previous_pct": top["share_pct"],
                      "share_of_total_pct": round(top["change"] / total_change * 100, 1)})
        mask = pl.col(dim).cast(pl.String).fill_null("(missing)") == value
        cur_a, cur_b = cur_a.filter(mask), cur_b.filter(mask)
        base = top["change"]
        remaining.remove(dim)
    return steps

# ---------------------------------------------------------------------------
# The investigation
# ---------------------------------------------------------------------------
def root_cause(frame: pl.DataFrame, plan: dict, roles: dict | None = None) -> dict:
    cols = profile_columns(frame)
    detected = choose_roles(cols, roles)

    # ---- date column
    date_names = [d["column"] for d in detected["dates"]]
    date_col = plan.get("date_column") if plan.get("date_column") in date_names else (detected["date"] or {}).get("column")
    if not date_col:
        raise RootCauseError("This dataset has no usable date column, so I can't compare two periods.")

    # ---- metric: totals and counts only (they add up across segments)
    metrics = {m["column"]: m for m in detected["metrics"]}
    metric_col = plan.get("metric") if plan.get("metric") in metrics else detected["metric"]["column"]
    if metric_col is not None and metrics[metric_col]["aggregation"] != "sum":
        raise RootCauseError(
            f"I can explain changes in totals (like total revenue or orders). '{humanize(metric_col)}' is an "
            "average-type value, so it can't be split fairly between products or regions.")
    metric_label = detected["metric"]["label"] if metric_col == detected["metric"]["column"] else f"Total {humanize(metric_col)}" if metric_col else "Records"
    if metric_col is None:
        metric_label = "Number of records"

    # ---- dimensions
    valid_dims = [d["column"] for d in detected["dimensions"]]
    dims = [d for d in plan.get("dimensions", []) if d in valid_dims] or valid_dims
    dims = dims[:MAX_DIMENSIONS]

    # ---- periods
    period_a, period_b = plan.get("period_a"), plan.get("period_b")
    assumptions = []
    if not period_a or not period_b:
        period_a, period_b = default_periods(frame, date_col)
        assumptions.append("No clear periods were given, so the latest month was compared with the month before it.")
    a_start, a_end, b_start, b_end = _date(period_a["start"]), _date(period_a["end"]), _date(period_b["start"]), _date(period_b["end"])
    if a_start >= a_end or b_start >= b_end:
        raise RootCauseError("A period must end after it starts.")
    if not (a_end <= b_start or b_end <= a_start):
        raise RootCauseError("The two periods overlap, so they can't be compared.")

    a_df, b_df = _slice(frame, date_col, period_a), _slice(frame, date_col, period_b)
    data_days = frame[date_col].cast(pl.Date).drop_nulls()
    for label, part, period in (("first", a_df, period_a), ("second", b_df, period_b)):
        if part.height == 0:
            raise RootCauseError(
                f"There is no data in the {label} period ({period_label(period)}). "
                f"Your data covers {data_days.min()} to {data_days.max()}.")

    periods = {}
    for key, period in (("a", period_a), ("b", period_b)):
        days = (_date(period["end"]) - _date(period["start"])).days
        periods[key] = {**period, "label": period_label(period), "days": days}

    # ---- totals
    expr = _metric_expr(metric_col)
    total_a, total_b = float(a_df.select(expr).item()), float(b_df.select(expr).item())
    change = total_b - total_a
    direction = "down" if change < 0 else "up" if change > 0 else "flat"
    per_day_a, per_day_b = total_a / periods["a"]["days"], total_b / periods["b"]["days"]
    totals = {"a": _round(total_a), "b": _round(total_b), "change": _round(change), "change_pct": _pct(change, total_a),
              "per_day_a": _round(per_day_a), "per_day_b": _round(per_day_b),
              "per_day_change_pct": _pct(per_day_b - per_day_a, per_day_a)}
    if periods["a"]["days"] != periods["b"]["days"]:
        assumptions.append(
            f"The periods have different lengths ({periods['a']['days']} and {periods['b']['days']} days), "
            "so the per-day change is shown as well.")

    # ---- every dimension, ranked by how much of the change its biggest segment explains
    ranked = []
    for dim in dims:
        segments = _segments(a_df, b_df, [dim], expr, change)
        top = segments[0]["share_pct"] if segments and segments[0]["share_pct"] is not None else 0.0
        ranked.append({"dimension": dim, "label": humanize(dim), "levels": len(segments),
                       "top_share_pct": top, "segments": segments[:TOP_SEGMENTS]})
    ranked.sort(key=lambda d: -d["top_share_pct"])

    # ---- drill down to the narrowest place that holds most of the change, e.g. Smartphone -> Delta
    steps = _drill(a_df, b_df, dims, expr, change)
    drill_down = {"steps": steps, "label": " in ".join(step["value"] for step in steps)} if steps else None
    if steps:   # show the columns that explain the change first
        order = {step["dimension"]: i for i, step in enumerate(steps)}
        ranked.sort(key=lambda d: (order.get(d["dimension"], len(order)), -d["top_share_pct"]))

    factors = _factors(a_df, b_df, cols, detected, metric_col)
    assumptions.append("Shares can be above 100% or negative when other segments moved the opposite way.")
    assumptions.append("Outliers kept during cleaning are included in the totals.")

    method = "\n".join([
        f"1. Added up {metric_label.lower()} for {periods['a']['label']} ({period_a['start']} up to, not including, {period_a['end']}) "
        f"and for {periods['b']['label']} ({period_b['start']} up to, not including, {period_b['end']}).",
        "2. For every category column, split both totals by segment and measured each segment's change.",
        "3. Share of the change = a segment's change divided by the total change.",
        "4. Took the narrowest segment holding at least half of the change and repeated the split inside it, to find where it is concentrated.",
        "5. Compared order count, average order value, customers, discount and units between the periods.",
        "All numbers come from calculations on your cleaned data; the AI only words the result.",
    ])

    return {
        "metric": {"column": metric_col, "label": metric_label},
        "date_column": date_col, "periods": periods, "totals": totals, "direction": direction,
        "dimensions": ranked, "drill_down": drill_down, "factors": factors,
        "assumptions": assumptions, "method": method,
    }


def analysis_table(analysis: dict) -> dict:
    """The evidence table shown under the answer (same shape as a normal query result)."""
    t = analysis["totals"]
    rows = [["All data", "Total", t["a"], t["b"], t["change"], t["change_pct"], 100.0 if t["change"] else None]]
    for dim in analysis["dimensions"][:3]:
        for seg in dim["segments"][:3]:
            rows.append([dim["label"].capitalize(), seg["segment"], seg["a"], seg["b"], seg["change"],
                         seg["change_pct"], seg["share_pct"]])
    dd = analysis["drill_down"]
    if dd and len(dd["steps"]) >= 2:
        last = dd["steps"][-1]
        rows.append(["Combination", dd["label"].replace(" in ", " / "), last["a"], last["b"], last["change"],
                     last["change_pct"], last["share_of_total_pct"]])
    return {"columns": ["dimension", "segment", "before", "after", "change", "change_pct", "share_of_change_pct"],
            "rows": rows, "truncated": False}