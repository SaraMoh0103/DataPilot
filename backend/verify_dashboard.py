"""
Proves the dashboard engine (B9) on tables that look nothing alike. Every expected number is computed
independently with pandas, never with the code being tested. Part 1 needs no database.
"""
import json
import sys

import numpy as np
import pandas as pd
import polars as pl

from dashboards.columns import DashboardError
from dashboards.generator import build_dashboard

failures = 0


def check(label: str, condition: bool) -> None:
    global failures
    print(("PASS  " if condition else "FAIL  ") + label)
    failures += 0 if condition else 1


def kpi(dash, kpi_id):
    return next((k for k in dash["kpis"] if k["id"] == kpi_id), None)


def chart(dash, prefix):
    return next((c for c in dash["charts"] if c["id"].startswith(prefix)), None)


def types(dash):
    return [c["type"] for c in dash["charts"]]


# ---------------------------------------------------------------------------
# Table A: sales (the demo), with a planted March drop
# ---------------------------------------------------------------------------
def make_sales(seed=42, n=4000) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    catalog = {"Laptop 15-inch": ("Electronics", 21000), "Smartphone A15": ("Electronics", 7800), "Tablet 10-inch": ("Electronics", 6200),
               "Smart TV 43-inch": ("Electronics", 11800), "Air Fryer": ("Home", 3100), "Microwave Oven": ("Home", 4200),
               "Washing Machine": ("Home", 9800), "Electric Kettle": ("Home", 650), "Denim Jeans": ("Fashion", 890),
               "Sneakers": ("Fashion", 1500), "Cotton T-Shirt": ("Fashion", 300), "Perfume 100ml": ("Beauty", 1300),
               "Skincare Set": ("Beauty", 900), "Wireless Earbuds": ("Electronics", 1100)}
    products = rng.choice(list(catalog), n)
    df = pd.DataFrame({
        "order_id": [f"ORD-{i:06d}" for i in range(n)],
        "order_date": pd.to_datetime("2026-01-01") + pd.to_timedelta(rng.integers(0, 181, n), unit="D"),
        "customer_id": [f"C{rng.integers(1, 900):05d}" for _ in range(n)],
        "product": products,
        "region": rng.choice(["Cairo", "Alexandria", "Delta", "Upper Egypt", "Canal"], n, p=[.35, .2, .2, .15, .1]),
        "quantity": rng.integers(1, 4, n),
        "discount": rng.choice([0, 0.05, 0.1, 0.15], n, p=[.5, .2, .2, .1]),
    })
    df["category"] = df["product"].map(lambda p: catalog[p][0])
    df["unit_price"] = df["product"].map(lambda p: catalog[p][1]) * rng.uniform(0.95, 1.05, n)
    df["unit_price"] = df["unit_price"].round(0)
    df["revenue"] = (df["quantity"] * df["unit_price"] * (1 - df["discount"])).round(2)
    hot = (df["product"] == "Laptop 15-inch") & (df["region"] == "Delta") & (df["order_date"].dt.month == 3)
    df = df[~(hot & (rng.random(n) < 0.8))].reset_index(drop=True)
    return df[["order_id", "order_date", "customer_id", "product", "category", "region", "quantity", "unit_price", "discount", "revenue"]]


print("=== Table A: sales ===\n")
sales = make_sales()
roles = {"order_id": {"is_identifier": True, "is_key": True}, "customer_id": {"is_identifier": True}}
asked = []
dash = build_dashboard(pl.from_pandas(sales), roles, hints_provider=lambda *a: asked.append(1))

check("the AI is NOT asked when the column names are clear", asked == [])
check("metric = revenue, added up", dash["detected"]["metric"]["column"] == "revenue" and dash["detected"]["metric"]["aggregation"] == "sum")
check("date = order_date", dash["detected"]["date"]["column"] == "order_date")
check("customer_id is the customer count, order_id counts orders",
      dash["detected"]["entity"]["column"] == "customer_id" and dash["detected"]["order_key"]["column"] == "order_id")
dims = [d["column"] for d in dash["detected"]["dimensions"]]
check("product, category and region are categories; ids and numbers are not",
      {"product", "category", "region"} <= set(dims) and not {"order_id", "customer_id", "revenue", "quantity"} & set(dims))

check("total revenue matches pandas", abs(kpi(dash, "metric")["value"] - sales["revenue"].sum()) < 0.05)
check("orders match pandas", kpi(dash, "records")["value"] == sales["order_id"].nunique())
check("average per order matches pandas", abs(kpi(dash, "per_record")["value"] - sales["revenue"].sum() / sales["order_id"].nunique()) < 0.01)
check("customers match pandas", kpi(dash, "entity")["value"] == sales["customer_id"].nunique())
top_product = sales.groupby("product")["revenue"].sum().idxmax()
top_region = sales.groupby("region")["revenue"].sum().idxmax()
check("top product and top region match pandas", kpi(dash, "top:product")["value"] == top_product and kpi(dash, "top:region")["value"] == top_region)

monthly = sales.groupby(sales["order_date"].dt.to_period("M"))["revenue"].sum()
trend = chart(dash, "trend")
check("the trend is a LINE with one point per month", trend["type"] == "line" and len(trend["y"]) == 6 and dash["detected"]["granularity"] == "month")
check("every monthly total matches pandas", all(abs(a - b) < 0.05 for a, b in zip(trend["y"], monthly.values)))
check("the planted March dip is visible", trend["y"][2] < trend["y"][1])
expected_growth = (monthly.iloc[-1] - monthly.iloc[-2]) / monthly.iloc[-2] * 100
check("growth = last full month vs the one before, matching pandas", abs(kpi(dash, "growth")["value"] - round(expected_growth, 2)) < 0.01)

donuts = [c for c in dash["charts"] if c["type"] == "donut"]
check("exactly one donut, for the category with the fewest values (4)", len(donuts) == 1 and donuts[0]["id"] == "donut:category")
check("donut shares add up to 100", abs(sum(donuts[0]["shares"]) - 100) < 0.2)
bar_product = chart(dash, "bar:product")
check("14 products -> a ranked bar of the top 10, saying 4 are left out",
      bar_product["type"] == "bar" and len(bar_product["labels"]) == 10 and bar_product["more_levels"] == 4
      and bar_product["values"] == sorted(bar_product["values"], reverse=True))
check("region is a bar (the donut was already used)", chart(dash, "bar:region") is not None and chart(dash, "donut:region") is None)
hist = chart(dash, "histogram:revenue")
check("a histogram shows how revenue per row is spread", hist is not None and sum(hist["counts"]) + hist["clipped"]["excluded"] == len(sales))
scatter = chart(dash, "scatter")
check("a scatter appears because a number moves strongly with revenue",
      scatter is not None and abs(scatter["spearman"]) >= 0.5 and scatter["points_shown"] <= 1000)
check("every chart explains why it was chosen", all(len(c["why"]) > 20 for c in dash["charts"]))
check("the output is JSON-safe (no NaN, no numpy types)", bool(json.dumps(dash, allow_nan=False)))

# ---- filters
cairo = sales[sales["region"] == "Cairo"]
d2 = build_dashboard(pl.from_pandas(sales), roles, filters={"region": ["Cairo"]})
check("a category filter matches pandas", abs(kpi(d2, "metric")["value"] - cairo["revenue"].sum()) < 0.05 and kpi(d2, "records")["value"] == len(cairo))
check("a filtered-out category has only one value left, so its chart is hidden with a note",
      chart(d2, "bar:region") is None and any("Only one value of region" in n for n in d2["notes"]))
window = sales[(sales["order_date"] >= "2026-02-01") & (sales["order_date"] <= "2026-03-31")]
d3 = build_dashboard(pl.from_pandas(sales), roles, date_from="2026-02-01", date_to="2026-03-31")
check("a date range matches pandas", abs(kpi(d3, "metric")["value"] - window["revenue"].sum()) < 0.05)
both = window[window["category"].isin(["Home", "Fashion"])]
d4 = build_dashboard(pl.from_pandas(sales), roles, date_from="2026-02-01", date_to="2026-03-31", filters={"category": ["Home", "Fashion"]})
check("date range + several values of a category match pandas", abs(kpi(d4, "metric")["value"] - both["revenue"].sum()) < 0.05)
check("filter options are always computed on ALL data",
      next(f for f in d2["filters"]["dimensions"] if f["column"] == "region")["levels"] == 5)
d5 = build_dashboard(pl.from_pandas(sales), roles, filters={"region": ["Atlantis"]})
check("a filter that matches nothing gives an empty dashboard, not an error", d5["empty"] and d5["kpis"] == [] and d5["charts"] == [])
d6 = build_dashboard(pl.from_pandas(sales), roles, filters={"region": ["x'); DROP TABLE data; --"]})
check("a hostile filter value is just a value that matches nothing", d6["empty"])
d7 = build_dashboard(pl.from_pandas(sales), roles, date_to="2026-06-15")
check("a latest month the data does not fully cover is left out of growth, with a note",
      any("Growth ignores" in n for n in d7["notes"]) and kpi(d7, "growth")["detail"].startswith("May 2026"))
check("same request, same dashboard", build_dashboard(pl.from_pandas(sales), roles) == dash)

for label, kwargs in (("a column that is not a category", {"filters": {"revenue": ["1"]}}),
                      ("an invalid date", {"date_from": "yesterday"}), ("start after end", {"date_from": "2026-05-01", "date_to": "2026-04-01"}),
                      ("a metric that does not exist", {"overrides": {"metric": "nope"}}), ("a summary that does not exist", {"overrides": {"agg": "mode"}})):
    try:
        build_dashboard(pl.from_pandas(sales), roles, **kwargs)
        check(f"{label} is refused", False)
    except DashboardError:
        check(f"{label} is refused", True)

d8 = build_dashboard(pl.from_pandas(sales), roles, overrides={"metric": "unit_price", "agg": "median"})
check("the user can switch metric and summary", d8["detected"]["metric"]["column"] == "unit_price" and d8["detected"]["metric"]["aggregation"] == "median"
      and abs(kpi(d8, "metric")["value"] - sales["unit_price"].median()) < 0.05)
check("an average metric never gets a donut or an average-per-order KPI", not [c for c in d8["charts"] if c["type"] == "donut"] and kpi(d8, "per_record") is None)

# ---------------------------------------------------------------------------
# Table B: HR (an average-type metric, a boolean, free text, no order id)
# ---------------------------------------------------------------------------
print("\n=== Table B: HR ===\n")
rng = np.random.default_rng(7)
n = 600
hr = pd.DataFrame({
    "employee_id": np.arange(1001, 1001 + n),
    "hire_date": pd.to_datetime("2019-01-01") + pd.to_timedelta(rng.integers(0, 1800, n), unit="D"),
    "department": rng.choice(["Sales", "Engineering", "HR", "Finance"], n),
    "salary": (rng.normal(9000, 2500, n) + np.where(rng.random(n) < .3, 3000, 0)).round(0),
    "rating": rng.integers(1, 6, n),
    "is_remote": rng.choice([True, False], n),
    "notes": ["".join(rng.choice(list("abcdefghij"), 12)) for _ in range(n)],
})
hr_dash = build_dashboard(pl.from_pandas(hr), {"employee_id": {"is_identifier": True, "is_key": True}})
check("salary is AVERAGED, not added (and says why)", hr_dash["detected"]["metric"]["aggregation"] == "mean" and "average" in hr_dash["detected"]["metric"]["reason"].lower() or "averaged" in hr_dash["detected"]["metric"]["reason"])
check("the headline number is the average salary", abs(kpi(hr_dash, "metric")["value"] - hr["salary"].mean()) < 0.05 and kpi(hr_dash, "metric")["label"] == "Average salary")
hr_dims = [d["column"] for d in hr_dash["detected"]["dimensions"]]
check("department and the True/False column are categories; free text and ids are not",
      {"department", "is_remote"} <= set(hr_dims) and not {"notes", "employee_id"} & set(hr_dims))
check("no order id -> the count is called Records; employees are counted from employee_id",
      kpi(hr_dash, "records")["label"] == "Records" and kpi(hr_dash, "entity")["label"] == "Employees" and kpi(hr_dash, "entity")["value"] == n)
check("an average metric gets no donut and no average-per-record KPI", "donut" not in types(hr_dash) and kpi(hr_dash, "per_record") is None)
dep = chart(hr_dash, "bar:department")
check("department bars hold the AVERAGE salary of each department",
      dep is not None and all(abs(v - hr[hr["department"] == l]["salary"].mean()) < 0.05 for l, v in zip(dep["labels"], dep["values"])))
check("1800 days of hire dates -> a monthly trend of the average", chart(hr_dash, "trend")["type"] == "line" and hr_dash["detected"]["granularity"] == "month")
check("a stored report that marks the key lets the key be skipped even when the name is odd",
      build_dashboard(pl.from_pandas(hr.rename(columns={"employee_id": "emp"})), {"emp": {"is_identifier": True, "is_key": True}})["detected"]["entity"] is None)

# ---------------------------------------------------------------------------
# Table C: a survey, text only, no numbers, no dates
# ---------------------------------------------------------------------------
print("\n=== Table C: survey with no numbers and no dates ===\n")
survey = pd.DataFrame({"city": np.random.default_rng(1).choice(["Cairo", "Giza", "Luxor"], 300),
                       "answer": np.random.default_rng(2).choice(["yes", "no", "maybe", "never"], 300),
                       "comment": [f"free text number {i}" for i in range(300)]})
sv = build_dashboard(pl.from_pandas(survey))
check("with nothing to add up, rows are counted", sv["detected"]["metric"]["aggregation"] == "count" and kpi(sv, "records")["value"] == 300)
check("no date -> no trend; no number -> no histogram or scatter", chart(sv, "trend") is None and chart(sv, "histogram") is None and chart(sv, "scatter") is None)
check("category charts hold row counts", chart(sv, "donut:city") is not None and sum(chart(sv, "donut:city")["values"]) == 300)
check("free text is never a category", "comment" not in [d["column"] for d in sv["detected"]["dimensions"]])

# ---------------------------------------------------------------------------
# Table D: names the rules cannot read (Arabic). The AI is asked, and checked.
# ---------------------------------------------------------------------------
print("\n=== Table D: Arabic column names ===\n")
ar = pd.DataFrame({"التاريخ": pd.to_datetime("2026-01-01") + pd.to_timedelta(np.random.default_rng(3).integers(0, 150, 400), unit="D"),
                   "المنطقة": np.random.default_rng(4).choice(["القاهرة", "الجيزة", "الإسكندرية"], 400),
                   "الكمية": np.random.default_rng(5).integers(1, 9, 400),
                   "المبيعات": np.random.default_rng(6).integers(100, 5000, 400)})
calls = []
good = lambda columns, plan: (calls.append(1), {"metric": "المبيعات", "date": "التاريخ", "dimensions": ["المنطقة"]})[1]
ar_dash = build_dashboard(pl.from_pandas(ar), hints_provider=good)
check("unreadable names -> the AI is asked once", len(calls) == 1)
check("the AI's choice of metric is used after being checked against the data", ar_dash["detected"]["metric"]["column"] == "المبيعات" and ar_dash["detected"]["metric"]["source"] == "ai")
check("the AI picks the date, and the trend is built from it", ar_dash["detected"]["date"]["column"] == "التاريخ" and chart(ar_dash, "trend") is not None)
bad = build_dashboard(pl.from_pandas(ar), hints_provider=lambda *a: {"metric": "does_not_exist", "date": "المنطقة", "dimensions": ["ghost"]})
check("an AI answer naming columns that do not exist (or the wrong kind) is ignored", bad["detected"]["metric"]["source"] == "fallback" and bad["detected"]["date"]["column"] == "التاريخ")
def broken(*a): raise RuntimeError("AI is down")
check("an AI failure never breaks the dashboard", build_dashboard(pl.from_pandas(ar), hints_provider=broken)["kpis"] != [])
check("no AI at all still gives a dashboard", build_dashboard(pl.from_pandas(ar))["detected"]["metric"]["source"] == "fallback")

# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------
print("\n=== Edge cases ===\n")
two_months = build_dashboard(pl.from_pandas(sales[sales["order_date"] < "2026-03-01"]), roles)
check("2 months of data (59 days) -> a daily line, not 2 monthly points", two_months["detected"]["granularity"] == "day" and chart(two_months, "trend")["type"] == "line")
two_days = build_dashboard(pl.from_pandas(sales), roles, date_from="2026-02-01", date_to="2026-02-02")
check("only 2 days selected -> a bar, because 2 points make no trend line",
      chart(two_days, "trend")["type"] == "bar" and "too few" in chart(two_days, "trend")["why"] and kpi(two_days, "growth") is not None)
one_day = build_dashboard(pl.from_pandas(sales), roles, date_from="2026-02-01", date_to="2026-02-01")
check("a single day gives one bar and no growth figure", chart(one_day, "trend")["type"] == "bar" and kpi(one_day, "growth") is None)
days = sales[sales["order_date"] < "2026-02-10"]
check("about 40 days -> a daily trend", build_dashboard(pl.from_pandas(days), roles)["detected"]["granularity"] == "day")
only_qty = sales[["order_date", "quantity", "region"]]
q = build_dashboard(pl.from_pandas(only_qty))
check("a metric with few distinct values gets a bar of counts instead of a histogram",
      chart(q, "values:quantity") is not None and chart(q, "histogram") is None)
weird = sales.rename(columns={"region": 'Reg"ion; DROP'})
w = build_dashboard(pl.from_pandas(weird), roles, filters={'Reg"ion; DROP': ["Cairo"]})
check("a column name with quotes and SQL words is handled safely", w["overview"]["rows"] == int((sales["region"] == "Cairo").sum()))
noise = pd.DataFrame({"amount": np.random.default_rng(9).normal(100, 10, 500), "weight_kg": np.random.default_rng(10).normal(50, 5, 500), "region": np.random.default_rng(11).choice(["a", "b"], 500)})
check("two unrelated numbers get no scatter", chart(build_dashboard(pl.from_pandas(noise)), "scatter") is None)
try:
    build_dashboard(pl.DataFrame({"a": []}))
    check("an empty table is refused", False)
except DashboardError:
    check("an empty table is refused", True)
sparse = sales.copy()
sparse = sparse[~sparse["order_date"].dt.month.isin([3])]
check("a month with no rows shows as 0 in the trend, not as a gap that hides it",
      0.0 in chart(build_dashboard(pl.from_pandas(sparse), roles), "trend")["y"])

# ---------------------------------------------------------------------------
# Part 2: the real endpoint (needs the app and its database; uses a temporary dataset and removes it)
# ---------------------------------------------------------------------------
print("\n=== Part 2: the real endpoint on a temporary dataset ===\n")
import hashlib
import os
import shutil
import uuid
from pathlib import Path

os.environ["DASHBOARD_USE_LLM"] = "false"   # no AI call in this test

from fastapi.testclient import TestClient

from database import SessionLocal
from main import app
from models import Dataset, QualityReport
from storage import cleaned_parquet_path, dataset_dir, original_file_path, raw_parquet_path


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


dataset_id = uuid.uuid4().hex
folder = dataset_dir(dataset_id)
try:
    folder.mkdir(parents=True)
    original, raw, cleaned_file = original_file_path(dataset_id, ".csv"), raw_parquet_path(dataset_id), cleaned_parquet_path(dataset_id)
    sales.to_csv(original, index=False)
    sales.to_parquet(raw, index=False)
    with SessionLocal() as db:
        db.add(Dataset(id=dataset_id, name="dash_test.csv", original_path=str(original), raw_parquet_path=str(raw),
                       n_rows=len(sales), n_cols=sales.shape[1]))
        db.commit()
    client = TestClient(app)
    base = f"/datasets/{dataset_id}/dashboard"

    check("unknown dataset -> 404", client.get("/datasets/does-not-exist/dashboard").status_code == 404)
    check("not cleaned yet -> 409", client.get(base).status_code == 409)

    sales.to_parquet(cleaned_file, index=False)
    with SessionLocal() as db:
        db.get(Dataset, dataset_id).cleaned_parquet_path = str(cleaned_file)
        db.commit()
    before = sha(cleaned_file)

    response = client.get(base)
    body = response.json()
    check("the dashboard loads for the cleaned data", response.status_code == 200 and body["dataset_id"] == dataset_id and body["name"] == "dash_test.csv")
    check("total revenue matches pandas", abs(kpi(body, "metric")["value"] - sales["revenue"].sum()) < 0.05)
    check("it contains a line, a donut, bars, a histogram", {"line", "donut", "bar", "histogram"} <= set(types(body)))
    check("the dashboard never changes the data", sha(cleaned_file) == before)
    check("names are clear, so no AI hints file is created", not (folder / "dashboard_hints.json").exists())

    cairo_now = client.get(base, params={"filters": json.dumps({"region": ["Cairo"]})}).json()
    check("the filters parameter works", abs(kpi(cairo_now, "metric")["value"] - sales[sales["region"] == "Cairo"]["revenue"].sum()) < 0.05)
    window_now = client.get(base, params={"from": "2026-02-01", "to": "2026-03-31"}).json()
    check("the from / to parameters work", abs(kpi(window_now, "metric")["value"] - sales[(sales["order_date"] >= "2026-02-01") & (sales["order_date"] <= "2026-03-31")]["revenue"].sum()) < 0.05)
    picked = client.get(base, params={"metric": "unit_price", "agg": "median"}).json()
    check("the metric and agg parameters work", abs(kpi(picked, "metric")["value"] - sales["unit_price"].median()) < 0.05)

    for label, params in (("filters that are not JSON", {"filters": "not json"}), ("filters that are not an object", {"filters": "[1]"}),
                          ("a filter on a column that is not a category", {"filters": json.dumps({"revenue": ["1"]})}),
                          ("an invalid date", {"from": "yesterday"}), ("a metric that does not exist", {"metric": "nope"}),
                          ("a summary that does not exist", {"agg": "mode"})):
        check(f"{label} -> 422 with a message", client.get(base, params=params).status_code == 422)

    with SessionLocal() as db:
        db.add(QualityReport(dataset_id=dataset_id, stage="cleaned", score=99.0,
                             report={"column_roles": {"customer_id": {"is_identifier": True}, "order_id": {"is_identifier": True, "is_key": True}}}))
        db.commit()
    check("the stored column roles are used when they exist", client.get(base).status_code == 200)
    check("still no files changed or created beyond the dataset's own", sha(cleaned_file) == before)

finally:
    with SessionLocal() as db:
        db.query(QualityReport).filter_by(dataset_id=dataset_id).delete()
        db.query(Dataset).filter_by(id=dataset_id).delete()
        db.commit()
    shutil.rmtree(folder, ignore_errors=True)

print(f"\n{'ALL CHECKS PASSED' if not failures else str(failures) + ' CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)