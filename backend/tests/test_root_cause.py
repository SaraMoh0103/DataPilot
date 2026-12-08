import polars as pl
import pytest

from ai_assistant.root_cause import RootCauseError, analysis_table, root_cause
from demo_data import build_demo_frame

FRAME = build_demo_frame()
FEB = {"start": "2026-02-01", "end": "2026-03-01"}
MAR = {"start": "2026-03-01", "end": "2026-04-01"}
PLAN = {"metric": "revenue", "date_column": "order_date", "period_a": FEB, "period_b": MAR, "dimensions": []}


def _month(m):
    return FRAME.filter(pl.col("order_date").dt.month() == m)


def test_totals_match_independent_calculation():
    a = root_cause(FRAME, PLAN)
    feb, mar = _month(2)["revenue"].sum(), _month(3)["revenue"].sum()
    assert a["totals"]["a"] == pytest.approx(feb, abs=0.01)
    assert a["totals"]["b"] == pytest.approx(mar, abs=0.01)
    assert a["totals"]["change_pct"] == pytest.approx((mar - feb) / feb * 100, abs=0.06)
    assert a["direction"] == "down"


def test_planted_product_and_region_are_found_first():
    a = root_cause(FRAME, PLAN)
    by_dim = {d["dimension"]: d for d in a["dimensions"]}
    assert by_dim["product"]["segments"][0]["segment"] == "Smartphone"
    assert by_dim["region"]["segments"][0]["segment"] == "Delta"
    steps = a["drill_down"]["steps"]
    assert [(s["dimension"], s["value"]) for s in steps] == [("product", "Smartphone"), ("region", "Delta")]
    assert a["drill_down"]["label"] == "Smartphone in Delta"
    assert a["dimensions"][0]["dimension"] == "product"


def test_segment_changes_add_up_to_total_change():
    a = root_cause(FRAME, PLAN)
    by_product = lambda m: _month(m).group_by("product").agg(pl.col("revenue").sum())["revenue"].sum()
    assert by_product(3) - by_product(2) == pytest.approx(a["totals"]["change"], abs=0.01)


def test_share_matches_manual_number():
    a = root_cause(FRAME, PLAN)
    sm = lambda m: _month(m).filter((pl.col("product") == "Smartphone") & (pl.col("region") == "Delta"))["revenue"].sum()
    combo = a["drill_down"]["steps"][-1]
    assert combo["change"] == pytest.approx(sm(3) - sm(2), abs=0.01)
    total_change = _month(3)["revenue"].sum() - _month(2)["revenue"].sum()
    assert combo["share_of_total_pct"] == pytest.approx((sm(3) - sm(2)) / total_change * 100, abs=0.06)


def test_supporting_factors():
    a = root_cause(FRAME, PLAN)
    orders = next(f for f in a["factors"] if f["key"] == "orders")
    assert orders["a"] == _month(2)["order_id"].n_unique() and orders["change"] < 0


def test_defaults_to_latest_month_vs_previous():
    a = root_cause(FRAME, {"period_a": None, "period_b": None})
    assert a["periods"]["b"]["label"] == "Jun 2026" and a["periods"]["a"]["label"] == "May 2026"
    assert any("latest month" in s for s in a["assumptions"])


def test_friendly_errors():
    with pytest.raises(RootCauseError):       # no data in that period
        root_cause(FRAME, {**PLAN, "period_a": {"start": "2025-01-01", "end": "2025-02-01"}})
    with pytest.raises(RootCauseError):       # periods overlap
        root_cause(FRAME, {**PLAN, "period_b": {"start": "2026-02-15", "end": "2026-03-15"}})
    with pytest.raises(RootCauseError):       # an average cannot be split between segments
        root_cause(FRAME, {**PLAN, "metric": "unit_price"})
    with pytest.raises(RootCauseError):       # no date column at all
        root_cause(FRAME.drop("order_date"), PLAN)


def test_works_without_category_columns():
    only_numbers = FRAME.select("order_date", "revenue")
    a = root_cause(only_numbers, PLAN)
    assert a["dimensions"] == [] and a["drill_down"] is None and a["totals"]["change"] < 0


def test_table_shape():
    t = analysis_table(root_cause(FRAME, PLAN))
    assert all(len(r) == len(t["columns"]) for r in t["rows"])
    assert t["rows"][-1][:2] == ["Combination", "Smartphone / Delta"]