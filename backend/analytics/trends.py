"""Monthly and weekly totals of the main number, growth, best and worst periods, seasonality (24+ months only)."""
import pandas as pd

from analytics.selection import humanize, pct, round_value

MAX_WEEKS = 156
MIN_MONTHS_FOR_SEASONALITY = 24


def _series(d: pd.DataFrame, date_col: str, metric_col: str | None, aggregation: str, kind: str) -> pd.Series:
    """One value per calendar month ("M") or Monday-to-Sunday week ("W"), with empty periods filled in."""
    start = d[date_col].dt.to_period(kind).dt.start_time
    grouped = d.groupby(start)
    if metric_col is None:
        values = grouped.size().astype(float)
    elif aggregation == "median":
        values = grouped[metric_col].median()
    elif aggregation == "mean":
        values = grouped[metric_col].mean()
    else:
        values = grouped[metric_col].sum(min_count=1)
    full = pd.date_range(values.index.min(), values.index.max(), freq="MS" if kind == "M" else "W-MON")
    values = values.reindex(full)
    if metric_col is None:
        values = values.fillna(0.0)
    elif aggregation == "sum":
        # Only periods absent from the grouped index are zero; preserve all-null groups as unknown.
        values.loc[~values.index.isin(grouped.groups.keys())] = 0.0
    return values


def _period_end(start: pd.Timestamp, kind: str) -> pd.Timestamp:
    return (start + pd.offsets.MonthEnd(0)).normalize() if kind == "M" else (start + pd.Timedelta(days=6)).normalize()


def _entries(values: pd.Series, first: pd.Timestamp, last: pd.Timestamp, kind: str) -> list[dict]:
    entries, previous = [], None
    for start, value in values.items():
        partial = (start == values.index[0] and first.normalize() > start.normalize()) or \
                  (start == values.index[-1] and last.normalize() < _period_end(start, kind))
        current = None if pd.isna(value) else float(value)
        change = pct(current - previous, previous) if current is not None and previous not in (None, 0) else None
        entries.append({"period": start.strftime("%Y-%m" if kind == "M" else "%Y-%m-%d"),
                        "label": start.strftime("%b %Y") if kind == "M" else start.strftime("%d %b %Y"),
                        "start": start.date().isoformat(), "value": round_value(current),
                        "change_pct": change, "partial": bool(partial)})
        previous = current
    return entries


def _highlights(monthly: list[dict]) -> dict | None:
    complete = [e for e in monthly if not e["partial"] and e["value"] is not None]
    if not complete:
        return None
    best = max(complete, key=lambda e: e["value"])
    worst = min(complete, key=lambda e: e["value"])

    moves = []        # month-over-month change, only between two complete months
    for before, after in zip(monthly, monthly[1:]):
        if not before["partial"] and not after["partial"] and after["change_pct"] is not None:
            moves.append(after)
    biggest_increase = max((m for m in moves if m["change_pct"] > 0), key=lambda m: m["change_pct"], default=None)
    biggest_drop = min((m for m in moves if m["change_pct"] < 0), key=lambda m: m["change_pct"], default=None)

    latest_i = max((i for i, e in enumerate(monthly) if not e["partial"]), default=None)
    latest = monthly[latest_i] if latest_i is not None else None
    # growth of the latest complete month is only meaningful when the month before it is complete too
    latest_move = latest if latest_i and latest["change_pct"] is not None and not monthly[latest_i - 1]["partial"] else None
    return {"best": best, "worst": worst, "biggest_increase": biggest_increase, "biggest_drop": biggest_drop,
            "latest_complete": latest, "latest_change": latest_move}


def _seasonality(monthly: list[dict]) -> tuple[dict | None, str | None]:
    complete = [e for e in monthly if not e["partial"] and e["value"] is not None]
    if len(complete) < MIN_MONTHS_FOR_SEASONALITY:
        return None, (f"Seasonality needs at least {MIN_MONTHS_FOR_SEASONALITY} complete months of data "
                      f"(this data has {len(complete)}).")
    frame = pd.DataFrame({"month": [int(e["period"][5:7]) for e in complete], "value": [e["value"] for e in complete]})
    overall = frame["value"].mean()
    if not overall:
        return None, "Seasonality cannot be measured because the average is zero."
    index = (frame.groupby("month")["value"].mean() / overall)
    return {"index_by_month": {str(m): round_value(v, 3) for m, v in index.items()},
            "meaning": "1.0 is an average month; 1.2 is 20% above average."}, None


def trends(df: pd.DataFrame, date_col: str | None, metric: dict) -> dict | None:
    """`metric`: {"column": name or None, "label": ..., "aggregation": "sum" | "mean" | "median" | "count"}."""
    if not date_col:
        return None
    columns = [date_col] + ([metric["column"]] if metric["column"] else [])
    d = df[columns].dropna(subset=[date_col])
    if d.empty:
        return None
    first, last = d[date_col].min(), d[date_col].max()

    monthly = _entries(_series(d, date_col, metric["column"], metric["aggregation"], "M"), first, last, "M")
    weekly_values = _series(d, date_col, metric["column"], metric["aggregation"], "W")
    weekly = _entries(weekly_values, first, last, "W")
    notes = ["A period is marked partial when the data does not reach its first or last day. Partial periods are "
             "left out of best, worst and growth highlights."]
    if len(weekly) > MAX_WEEKS:
        weekly = weekly[-MAX_WEEKS:]
        notes.append(f"Only the latest {MAX_WEEKS} weeks are shown.")
    seasonality, seasonality_note = _seasonality(monthly)
    return {"metric": {"column": metric["column"], "label": metric["label"], "aggregation": metric["aggregation"]},
            "date_column": date_col, "date_range": {"start": first.date().isoformat(), "end": last.date().isoformat()},
            "monthly": monthly, "weekly": weekly, "highlights": _highlights(monthly),
            "seasonality": seasonality, "seasonality_note": seasonality_note, "notes": notes}
