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

MAX_DIMENSIONS = 8
TOP_SEGMENTS = 5
QUANTITY_TOKENS = {"quantity", "qty", "units"}
CONCENTRATED_PCT = 50.0   # a segment "explains" the change when it holds at least this share of it
MAX_DRILL_STEPS = 3
SMALL_CHANGE_PCT = 2.0    # below this, differences between segments may just be noise
COUNT_WORDS = {"record", "records", "row", "rows", "count", "order", "orders", "transaction", "transactions"}
FLAG_SUFFIX = "_needs_review"   # columns added by the cleaning step; never a business dimension

# Internal column names. The prefix means they can never clash with a real column.
VALUE, VALUE_B, CHANGE, DAY = "__value", "__value_b", "__change", "__day"


class RootCauseError(ValueError):
    """The investigation cannot be done. The message is written for the business owner."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _date(value) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value))


def _next_month(day: dt.date) -> dt.date:
    return (day.replace(day=1) + dt.timedelta(days=32)).replace(day=1)


def period_label(period: dict) -> str:
    start, end = _date(period["start"]), _date(period["end"])
    if start.day == 1 and end == _next_month(start):
        return start.strftime("%b %Y")
    return f"{start.isoformat()} to {(end - dt.timedelta(days=1)).isoformat()}"


def _parse_period(period, name: str) -> tuple[dt.date, dt.date]:
    try:
        start, end = _date(period["start"]), _date(period["end"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RootCauseError(
            f"I couldn't understand the {name} period. Please name it with dates, for example 'February 2026'."
        ) from exc
    if start >= end:
        raise RootCauseError("A period must end after it starts.")
    return start, end


def _pct(change: float, base: float):
    return round(change / base * 100, 1) if base else None


def _round(value: float) -> float:
    return round(value, 4) if abs(value) < 1 else round(value, 2)


def _day_series(frame: pl.DataFrame, date_col: str) -> pl.Series:
    try:
        return frame[date_col].cast(pl.Date)
    except Exception as exc:
        raise RootCauseError(
            f"I couldn't read the dates in '{humanize(date_col)}'. They may be stored as text in an unusual format."
        ) from exc


def _default_periods(days: pl.Series) -> tuple[dict, dict, list[str]]:
    """No periods given: the last two COMPLETE months in the data."""
    last = days.max()
    this_start = last.replace(day=1)
    notes = []
    if last < _next_month(this_start) - dt.timedelta(days=1):
        this_start = (this_start - dt.timedelta(days=1)).replace(day=1)
        notes.append(
            f"Your data ends on {last.isoformat()}, so the latest month is incomplete. "
            "The last two complete months were compared instead."
        )
    prev_start = (this_start - dt.timedelta(days=1)).replace(day=1)
    return (
        {"start": prev_start.isoformat(), "end": this_start.isoformat()},
        {"start": this_start.isoformat(), "end": _next_month(this_start).isoformat()},
        notes,
    )


def default_periods(frame: pl.DataFrame, date_col: str) -> tuple[dict, dict]:
    """Kept for existing callers: (earlier period, later period)."""
    first, second, _ = _default_periods(_day_series(frame, date_col).drop_nulls())
    return first, second


def _slice(frame: pl.DataFrame, start: dt.date, end: dt.date) -> pl.DataFrame:
    return frame.filter((pl.col(DAY) >= start) & (pl.col(DAY) < end))


def _metric_expr(metric_col: str | None) -> pl.Expr:
    expr = pl.col(metric_col).sum() if metric_col else pl.len()
    return expr.cast(pl.Float64)


# ---------------------------------------------------------------------------
# Segments: who is responsible for the change?
# ---------------------------------------------------------------------------
def _aggregate(frame: pl.DataFrame, dims: list[str], expr: pl.Expr) -> pl.DataFrame:
    keyed = frame.with_columns([pl.col(d).cast(pl.String).fill_null("(missing)") for d in dims])
    return keyed.group_by(dims).agg(expr.alias(VALUE))


def _segments(a_df, b_df, dims: list[str], expr: pl.Expr, base_change: float) -> list[dict]:
    """Every segment of `dims`, biggest mover (in the direction of the total change) first."""
    a = _aggregate(a_df, dims, expr)
    b = _aggregate(b_df, dims, expr).rename({VALUE: VALUE_B})
    joined = (
        a.join(b, on=dims, how="full", coalesce=True)
        .with_columns(pl.col(VALUE).fill_null(0.0), pl.col(VALUE_B).fill_null(0.0))
        .with_columns((pl.col(VALUE_B) - pl.col(VALUE)).alias(CHANGE))
        .sort([CHANGE, *dims], descending=[base_change > 0] + [False] * len(dims))
    )
    rows = []
    for row in joined.iter_rows(named=True):
        change = row[CHANGE]
        rows.append({
            "values": {d: row[d] for d in dims},
            "segment": " / ".join(str(row[d]) for d in dims),
            "a": _round(row[VALUE]), "b": _round(row[VALUE_B]), "change": _round(change),
            "change_pct": _pct(change, row[VALUE]),
            "share_pct": round(change / base_change * 100, 1) if base_change else None,
        })
    return rows


# ---------------------------------------------------------------------------
# Supporting factors: orders, order size, customers, discount, units
# ---------------------------------------------------------------------------
def _factors(a_df, b_df, cols, detected, metric_col) -> list[dict]:
    order_info = detected["order_key"] or {}
    order_col = order_info.get("column")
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

    # A discount stored as 0.05 means 5%: show it as a percentage, and its change in percentage points.
    discount_is_fraction = False
    if discount:
        peak = max(float(a_df[discount].max() or 0), float(b_df[discount].max() or 0))
        discount_is_fraction = peak <= 1

    labels = {
        "orders": order_info.get("label", "Records"),
        "aov": "Average order value" if order_col else "Average per record",
        "customers": f"Distinct {(entity or {}).get('label', 'customers').lower()}",
        "discount": f"Average {humanize(discount)} (%)" if discount else "",
        "units": f"Total {humanize(quantity)}" if quantity else "",
    }
    kinds = {"orders": "count", "aov": "money", "customers": "count", "discount": "percent", "units": "count"}

    factors = []
    for key in ("orders", "aov", "customers", "discount", "units"):
        if key not in ma or key not in mb or ma[key] is None or mb[key] is None:
            continue
        va, vb = float(ma[key]), float(mb[key])
        if key == "discount":
            if discount_is_fraction:
                va, vb = va * 100, vb * 100
            factors.append({"key": key, "kind": "percent", "label": labels[key], "a": _round(va), "b": _round(vb),
                            "change": _round(vb - va), "change_pct": None, "unit": "percentage points"})
            continue
        factors.append({"key": key, "kind": kinds[key], "label": labels[key], "a": _round(va), "b": _round(vb),
                        "change": _round(vb - va), "change_pct": _pct(vb - va, va), "unit": None})
    return factors


# ---------------------------------------------------------------------------
# Drill down: where inside the data is the change concentrated?
# ---------------------------------------------------------------------------
def _drill(a_df, b_df, dims: list[str], expr: pl.Expr, total_change: float):
    """
    Walk down from the whole data to the narrowest place that still holds most of the change.
    At each step, among the category columns not used yet, take the one with the MOST segments (the finest) whose
    biggest segment holds at least half of the change left to explain. "Electronics" may hold more than
    "Smartphone", but "Smartphone" is the more useful answer, so the finer column wins.
    Returns (steps, the narrowed first-period frame, the narrowed second-period frame).
    """
    if total_change == 0:
        return [], a_df, b_df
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
    return steps, cur_a, cur_b


# ---------------------------------------------------------------------------
# The investigation
# ---------------------------------------------------------------------------
def root_cause(frame: pl.DataFrame, plan: dict, roles: dict | None = None) -> dict:
    plan = plan or {}
    cols = profile_columns(frame)
    detected = choose_roles(cols, roles)

    # ---- date column
    date_names = [d["column"] for d in detected["dates"]]
    requested_date = plan.get("date_column") or plan.get("date_col")
    date_col = requested_date if requested_date in date_names else (detected["date"] or {}).get("column")
    if not date_col:
        raise RootCauseError("This dataset has no usable date column, so I can't compare two periods.")
    days = _day_series(frame, date_col)
    frame = frame.with_columns(days.alias(DAY))
    known_days = days.drop_nulls()
    if known_days.is_empty():
        raise RootCauseError(f"The column '{humanize(date_col)}' contains no dates.")
    first_day, last_day = known_days.min(), known_days.max()

    # ---- metric: totals and counts only (they add up across segments). Never silently swap it for another.
    metrics = {m["column"]: m for m in detected["metrics"]}
    requested = plan.get("metric")
    if requested in (None, ""):
        metric_col = detected["metric"]["column"]
    elif requested in metrics:
        metric_col = requested
    elif str(requested).strip().lower() in COUNT_WORDS:
        metric_col = None   # the user asked about the number of orders or records
    else:
        available = [m["label"] if isinstance(m.get("label"), str) else humanize(m["column"])
                     for m in metrics.values() if m.get("aggregation") == "sum"]
        available.append("the number of records")
        raise RootCauseError(
            f"There is no '{requested}' column in this data, so I can't explain changes in it. "
            f"I can explain changes in: {', '.join(available)}.")

    if metric_col is not None and metrics[metric_col]["aggregation"] != "sum":
        raise RootCauseError(
            f"I can explain changes in totals (like total revenue or orders). '{humanize(metric_col)}' is an "
            "average-type value, so it can't be split fairly between products or regions.")
    if metric_col is None:
        metric_label = (detected["order_key"] or {}).get("label") or "Number of records"
    elif metric_col == detected["metric"]["column"]:
        metric_label = detected["metric"]["label"]
    else:
        metric_label = f"Total {humanize(metric_col)}"

    # ---- dimensions: the planner's picks first, then every other category column, never the cleaning flags
    valid_dims = [d["column"] for d in detected["dimensions"] if not d["column"].endswith(FLAG_SUFFIX)]
    picked = [d for d in (plan.get("dimensions") or []) if d in valid_dims]
    dims = (picked + [d for d in valid_dims if d not in picked])[:MAX_DIMENSIONS]

    # ---- periods
    assumptions = []
    raw_a, raw_b = plan.get("period_a"), plan.get("period_b")
    if not raw_a or not raw_b:
        raw_a, raw_b, notes = _default_periods(known_days)
        assumptions.append("No clear periods were given, so the latest complete months in the data were compared.")
        assumptions.extend(notes)
    a_start, a_end = _parse_period(raw_a, "first")
    b_start, b_end = _parse_period(raw_b, "second")
    if a_start > b_start:   # always measure the change from the earlier period to the later one
        a_start, a_end, b_start, b_end = b_start, b_end, a_start, a_end
        assumptions.append("The periods were put in date order, so the change is measured from the earlier "
                           "period to the later one.")
    if a_end > b_start:
        raise RootCauseError("The two periods overlap, so they can't be compared.")

    a_df, b_df = _slice(frame, a_start, a_end), _slice(frame, b_start, b_end)
    for label, part, start, end in (("first", a_df, a_start, a_end), ("second", b_df, b_start, b_end)):
        if part.height == 0:
            raise RootCauseError(
                f"There is no data in the {label} period "
                f"({period_label({'start': start.isoformat(), 'end': end.isoformat()})}). "
                f"Your data covers {first_day} to {last_day}.")

    def describe(start: dt.date, end: dt.date) -> dict:
        period = {"start": start.isoformat(), "end": end.isoformat()}
        covered = max((min(end, last_day + dt.timedelta(days=1)) - max(start, first_day)).days, 1)
        return {**period, "label": period_label(period), "days": (end - start).days, "covered_days": covered}

    periods = {"a": describe(a_start, a_end), "b": describe(b_start, b_end)}
    for period in periods.values():
        if period["covered_days"] < period["days"]:
            assumptions.append(
                f"Your data covers only {period['covered_days']} of the {period['days']} days of "
                f"{period['label']}, so its total is not a full period. The per-day change is the fairer comparison.")

    # ---- totals
    expr = _metric_expr(metric_col)
    total_a, total_b = float(a_df.select(expr).item()), float(b_df.select(expr).item())
    change = total_b - total_a
    direction = "down" if change < 0 else "up" if change > 0 else "flat"
    per_day_a, per_day_b = total_a / periods["a"]["covered_days"], total_b / periods["b"]["covered_days"]
    change_pct = _pct(change, total_a)
    totals = {"a": _round(total_a), "b": _round(total_b), "change": _round(change), "change_pct": change_pct,
              "per_day_a": _round(per_day_a), "per_day_b": _round(per_day_b),
              "per_day_change_pct": _pct(per_day_b - per_day_a, per_day_a)}
    is_material = (abs(change_pct) >= SMALL_CHANGE_PCT) if change_pct is not None else change != 0
    if periods["a"]["covered_days"] != periods["b"]["covered_days"]:
        assumptions.append(
            f"The periods have different lengths ({periods['a']['covered_days']} and "
            f"{periods['b']['covered_days']} days), so the per-day change is shown as well.")
    if not is_material:
        assumptions.append(
            f"The change is small ({change_pct}%), so differences between segments may just be normal variation.")

    # ---- every dimension, ranked by how much of the change its biggest segment explains
    ranked = []
    for dim in dims:
        segments = _segments(a_df, b_df, [dim], expr, change)
        if len(segments) < 2:   # a column with one value explains nothing
            continue
        top = segments[0]["share_pct"] if segments[0]["share_pct"] is not None else 0.0
        ranked.append({"dimension": dim, "label": humanize(dim), "levels": len(segments),
                       "top_share_pct": top, "segments": segments[:TOP_SEGMENTS]})
    ranked.sort(key=lambda d: -d["top_share_pct"])

    # ---- drill down to the narrowest place that holds most of the change, e.g. Smartphone -> Delta
    steps, narrow_a, narrow_b = _drill(a_df, b_df, [r["dimension"] for r in ranked], expr, change)
    drill_down = None
    if steps:
        drill_down = {
            "steps": steps,
            "label": " in ".join(step["value"] for step in steps),
            "share_of_total_pct": steps[-1]["share_of_total_pct"],
            # how the narrowest place changed: its own orders, order size, customers...
            "factors": _factors(narrow_a, narrow_b, cols, detected, metric_col),
        }

    # ---- the biggest combinations of the two most informative columns
    pair = [s["dimension"] for s in steps[:2]] if len(steps) >= 2 else [r["dimension"] for r in ranked[:2]]
    top_combinations = None
    if len(pair) == 2 and change != 0:
        combos = _segments(a_df, b_df, pair, expr, change)[:TOP_SEGMENTS]
        top_combinations = {"dimensions": [humanize(p) for p in pair], "segments": combos}

    if steps:   # show the columns that explain the change first
        order = {step["dimension"]: i for i, step in enumerate(steps)}
        ranked.sort(key=lambda d: (order.get(d["dimension"], len(order)), -d["top_share_pct"]))

    factors = _factors(a_df, b_df, cols, detected, metric_col)
    assumptions.append("Shares can be above 100% or negative when other segments moved the opposite way.")
    assumptions.append("Outliers kept during cleaning are included in the totals.")

    method = "\n".join([
        f"1. Added up {metric_label.lower()} for {periods['a']['label']} ({a_start.isoformat()} up to, not including, "
        f"{a_end.isoformat()}) and for {periods['b']['label']} ({b_start.isoformat()} up to, not including, "
        f"{b_end.isoformat()}).",
        "2. For every category column, split both totals by segment and measured each segment's change.",
        "3. Share of the change = a segment's change divided by the total change.",
        "4. Took the narrowest segment holding at least half of the change and repeated the split inside it, to find "
        "where it is concentrated.",
        "5. Compared order count, average order value, customers, discount and units between the periods, both for "
        "all data and for that narrowest segment.",
        "All numbers come from calculations on your cleaned data; the AI only words the result.",
    ])

    return {
        "metric": {"column": metric_col, "label": metric_label},
        "date_column": date_col, "periods": periods, "totals": totals, "direction": direction,
        "is_material": is_material,
        "dimensions": ranked, "drill_down": drill_down, "top_combinations": top_combinations,
        "factors": factors, "assumptions": assumptions, "method": method,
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
    shown = None
    if dd and len(dd["steps"]) >= 2:
        last = dd["steps"][-1]
        shown = dd["label"].replace(" in ", " / ")
        rows.append(["Combination", shown, last["a"], last["b"], last["change"],
                     last["change_pct"], last["share_of_total_pct"]])
    combos = analysis.get("top_combinations")
    if combos:
        added = 0
        for seg in combos["segments"]:
            if seg["segment"] == shown or added == 3:
                continue
            rows.append(["Combination", seg["segment"], seg["a"], seg["b"], seg["change"],
                         seg["change_pct"], seg["share_pct"]])
            added += 1
    return {"columns": ["dimension", "segment", "before", "after", "change", "change_pct", "share_of_change_pct"],
            "rows": rows, "truncated": False}