"""
Proves the cleaning step (B7): only approved recommendations run, in a fixed order, the original data is never
touched, every step is logged, and the downloads reopen correctly. Part 1 needs no database. Part 2 uses a
temporary dataset and removes it at the end.
"""
import os

os.environ["QUALITY_USE_LLM"] = "false"          # no LLM calls anywhere in this test
os.environ["RECOMMENDATIONS_USE_LLM"] = "false"

import hashlib
import io
import shutil
import sys
import uuid
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
import polars as pl
from fastapi.testclient import TestClient

from cleaning.executor import ACTION_ORDER, restore_integer_columns, run_cleaning
from cleaning.transformations import TRANSFORMS, StepRefused
from database import SessionLocal
from main import app
from models import CleaningOperation, Dataset, QualityReport, Recommendation
from reports.data_export import to_csv_bytes, to_xlsx_bytes
from storage import cleaned_parquet_path, dataset_dir, original_file_path, raw_parquet_path

failures = 0


def check(label: str, condition: bool) -> None:
    global failures
    print(("PASS  " if condition else "FAIL  ") + label)
    failures += 0 if condition else 1


def item(action, column, settings=None, options=None):
    return {"id": f"t-{action}-{column}", "action": action, "column": column,
            "params": {"options": [{"action": a} for a in (options or [action, "keep"])], "settings": settings or {}}}


print("=== Part 1: the cleaning engine on small tables ===\n")
# ---- order, and the input is never modified
df = pd.DataFrame({"qty": [1, -1, 1, 5], "age": [30.0, np.nan, 30.0, 50.0]})
snapshot = df.copy()
approved = [item("impute_mean", "age"), item("set_null", "qty", {"min_value": 0}), item("drop_duplicates", None)]
cleaned, applied, skipped, left = run_cleaning(df, approved)
check("steps run in the fixed order, whatever order they arrive in",
      [a["action"] for a in applied] == ["drop_duplicates", "set_null", "impute_mean"])
check("the dataframe passed in is never modified", df.equals(snapshot))
check("duplicates are removed BEFORE bad values are counted (1 duplicate, 1 negative)",
      applied[0]["rows_affected"] == 1 and applied[1]["rows_affected"] == 1)
check("whole-number column stays integer after set_null", str(cleaned["qty"].dtype) == "Int64" and cleaned["qty"].isna().sum() == 1)
check("gaps are filled and counted", cleaned["age"].notna().all() and applied[2]["rows_affected"] == 1)
check("every step reports before/after empty cells and a readable sentence",
      applied[2]["empty_before"] == 1 and applied[2]["empty_after"] == 0 and "Filled 1 empty cells" in applied[2]["detail"])

# ---- guards
_, a, s, _ = run_cleaning(df, [item("drop_column", "qty", options=["keep"])])
check("an action that was never offered is skipped, not run", not a and "not one of the options" in s[0]["reason"])
_, a, s, _ = run_cleaning(df, [item("format_disk", "qty", options=["format_disk"])])
check("an unknown action is skipped, not run", not a and "not a cleaning action" in s[0]["reason"])
c, a, s, _ = run_cleaning(df, [item("drop_column", "age"), item("impute_mean", "age")])
check("a step on a column that is being removed is skipped",
      [x["action"] for x in a] == ["drop_column"] and "age" not in c.columns and "being removed" in s[0]["reason"])
text_df = pd.DataFrame({"city": ["Cairo", "Giza", None]})
_, a, s, _ = run_cleaning(text_df, [item("impute_mean", "city")])
check("imputing a mean into a text column is refused", not a and "does not hold numbers" in s[0]["reason"])
c, a, s, left = run_cleaning(df, [item("keep", "qty")])
check("'keep' changes nothing and is reported as left as is", c.equals(df) and not a and len(left) == 1)
c, a, s, _ = run_cleaning(df, [item("standardize_text", "nope")])
check("a missing column is skipped, not a crash", not a and "not in the data" in s[0]["reason"])

# ---- transformations
t = pd.DataFrame({"city": ["Cairo", "cairo ", " CAIRO", "Cairo", "Giza", None, 5]})
c, n = TRANSFORMS["standardize_text"](t, "city", {})
check("spelling is standardized to the most common form; non-text and gaps untouched",
      list(c["city"][:5]) == ["Cairo"] * 4 + ["Giza"] and pd.isna(c["city"][5]) and c["city"][6] == 5 and n == 2)
c, n = TRANSFORMS["convert_type"](pd.DataFrame({"p": ["1,200", "900", None, "x"]}), "p", {"target_type": "numeric"})
check("numbers with thousands separators are converted", list(c["p"].dropna()) == [1200, 900] and n == 2)
def dates(values, **settings):
    return TRANSFORMS["convert_type"](pd.DataFrame({"d": values}), "d", {"target_type": "datetime", **settings})

c, n = dates(["13/04/2026", "01/05/2026"])
check("a date that can only be day-first settles the whole column", c["d"][0] == pd.Timestamp("2026-04-13") and c["d"][1] == pd.Timestamp("2026-05-01"))
c, n = dates(["04/13/2026", "05/01/2026"])
check("a date that can only be month-first settles the whole column", c["d"][0] == pd.Timestamp("2026-04-13") and c["d"][1] == pd.Timestamp("2026-05-01"))
c, n = dates(["2026-03-14", "2026-04-02"])
check("ISO dates need no decision", c["d"][0] == pd.Timestamp("2026-03-14") and c["d"][1] == pd.Timestamp("2026-04-02"))
c, n = dates(["03/04/2026", "05/06/2026"], date_order="day_first")
check("an explicit date order is obeyed (day first)", c["d"][0] == pd.Timestamp("2026-04-03"))
c, n = dates(["03/04/2026", "05/06/2026"], date_order="month_first")
check("an explicit date order is obeyed (month first)", c["d"][0] == pd.Timestamp("2026-03-04"))
for label, values in (("ambiguous", ["03/04/2026", "05/06/2026"]), ("contradictory", ["13/04/2026", "04/13/2026"])):
    try:
        dates(values)
        check(f"{label} dates are refused, never guessed", False)
    except StepRefused:
        check(f"{label} dates are refused, never guessed", True)
amb = pd.DataFrame({"d": ["03/04/2026", "05/06/2026"]})
c, a_, s_, _ = run_cleaning(amb, [item("convert_type", "d", {"target_type": "datetime"})])
check("in a cleaning run an ambiguous date column is left as text, with a clear reason",
      not a_ and c.equals(amb) and "ambiguous" in s_[0]["reason"] and not s_[0]["reason"].startswith("The step failed"))
c, n = TRANSFORMS["replace_placeholders"](pd.DataFrame({"s": ["ok", "N/A", " - ", "unknown", None, "fine"]}), "s", {})
check("placeholders become empty, real values stay", n == 3 and list(c["s"].dropna()) == ["ok", "fine"])
d = pd.DataFrame({"v": [1.0, 2.0, 100.0, -50.0]})
c, n = TRANSFORMS["cap_iqr"](d, "v", {"lower_bound": 0.0, "upper_bound": 10.0})
check("cap limits both ends and counts them", list(c["v"]) == [1.0, 2.0, 10.0, 0.0] and n == 2)
c, n = TRANSFORMS["remove"](d, "v", {"lower_bound": 0.0, "upper_bound": 10.0})
check("remove drops the rows outside the limits", list(c["v"]) == [1.0, 2.0] and n == 2)
c, n = TRANSFORMS["flag"](pd.DataFrame({"q": [1, -2, 3]}), "q", {"min_value": 0, "flag_column": "q_needs_review"})
check("flag adds a review column and changes no value", list(c["q"]) == [1, -2, 3] and list(c["q_needs_review"]) == [False, True, False])
c, n = TRANSFORMS["flag"](pd.DataFrame({"id": ["a", "b", "a", None]}), "id", {})
check("flag marks repeated keys", list(c["id_needs_review"]) == [True, False, True, False] and n == 2)
c, n = TRANSFORMS["drop_column"](pd.DataFrame({"a": [1, None], "b": [1, 2]}), "a", {})
check("drop_column removes only that column", list(c.columns) == ["b"] and n == 1)
r = restore_integer_columns(pd.DataFrame({"a": [1.0, 2.0, None], "b": [1.5, 2.0, None]}), {"a": pl.Int64, "b": pl.Int64})
check("integer columns are restored only when every value is whole", str(r["a"].dtype) == "Int64" and str(r["b"].dtype) == "float64")

# ---- export
ex = pd.DataFrame({"city_ar": ["القاهرة", "الإسكندرية", "=1+1"], "n": pd.array([1, None, 3], dtype="Int64"),
                   "when": pd.to_datetime(["2026-01-02", None, "2026-01-04"])})
csv = to_csv_bytes(ex)
check("CSV starts with a UTF-8 byte-order mark", csv[:3] == b"\xef\xbb\xbf")
back = pd.read_csv(io.BytesIO(csv), encoding="utf-8-sig")
check("CSV keeps Arabic text, integers and plain dates",
      list(back["city_ar"][:2]) == ["القاهرة", "الإسكندرية"] and "1.0" not in csv.decode("utf-8-sig") and "2026-01-02 00" not in csv.decode("utf-8-sig"))
wb = openpyxl.load_workbook(io.BytesIO(to_xlsx_bytes(ex)))
ws = wb["Cleaned data"]
check("Excel file reopens with the same number of rows and Arabic text", ws.max_row == 4 and ws["A2"].value == "القاهرة")
check("a text cell starting with '=' stays text in Excel", ws["A4"].value == "=1+1" and ws["A4"].data_type == "s")


print("\n=== Part 2: the real endpoints on a temporary dataset ===\n")


def make_table() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    n = 600
    frame = pd.DataFrame({
        "order_id": [f"ORD-{i:06d}" for i in range(n)],
        "region": rng.choice(["Cairo", "Alexandria", "Delta"], n, p=[0.5, 0.3, 0.2]),
        "city_ar": rng.choice(["القاهرة", "الإسكندرية", "المنصورة"], n),
        "quantity": rng.integers(1, 10, n),
        "unit_price": rng.normal(100, 15, n).round(2),
        "customer_age": rng.integers(18, 70, n).astype(float),
        "discount": rng.exponential(0.05, n).round(3),
    })
    frame.loc[rng.choice(n, 48, replace=False), "customer_age"] = np.nan
    frame.loc[rng.choice(n, 30, replace=False), "discount"] = np.nan
    frame.loc[[5, 6], "quantity"] = -1
    frame.loc[[10, 11, 12], "unit_price"] = 50000.0
    frame.loc[20:29, "region"] = "cairo"
    return pd.concat([frame, frame.iloc[:20]], ignore_index=True)   # 20 exact duplicate rows


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


dataset_id = uuid.uuid4().hex
folder = dataset_dir(dataset_id)
try:
    folder.mkdir(parents=True)
    table = make_table()
    original, raw = original_file_path(dataset_id, ".csv"), raw_parquet_path(dataset_id)
    cleaned_file = cleaned_parquet_path(dataset_id)
    table.to_csv(original, index=False, encoding="utf-8-sig")
    table.to_parquet(raw, index=False)
    with SessionLocal() as db:
        db.add(Dataset(id=dataset_id, name="clean_test.csv", original_path=str(original),
                       raw_parquet_path=str(raw), n_rows=len(table), n_cols=table.shape[1]))
        db.commit()
    hashes = {"original": sha(original), "raw": sha(raw)}
    client = TestClient(app)
    base = f"/datasets/{dataset_id}"

    check("quality report works", client.get(f"{base}/quality").status_code == 200)
    recs = client.get(f"{base}/recommendations").json()["recommendations"]
    by_issue = {r["issue_id"]: r for r in recs}
    check("recommendations exist for the planted problems",
          {"duplicate_rows", "missing:customer_age", "missing:discount", "invalid:quantity", "text:region"} <= set(by_issue))

    # ---- nothing is cleaned until the user asks
    check("before cleaning: no cleaned file, download refused with 409",
          not cleaned_file.exists() and client.get(f"{base}/download?format=csv").status_code == 409)
    history = client.get(f"{base}/cleaning-history").json()
    check("before cleaning: history is empty and says not cleaned", history["operations"] == [] and history["cleaned"] is False)

    # ---- run 1: nothing approved -> nothing changes
    response = client.post(f"{base}/clean")
    body = response.json()
    check("cleaning with nothing approved succeeds", response.status_code == 200)
    check("nothing approved -> nothing applied, all recommendations still pending",
          body["applied"] == [] and body["recommendations"]["approved"] == 0 and body["recommendations"]["pending"] == len(recs))
    raw_frame, first = pd.read_parquet(raw), pd.read_parquet(cleaned_file)
    check("... and the cleaned data equals the raw data",
          first.shape == raw_frame.shape and first.isna().sum().equals(raw_frame.isna().sum()))

    # ---- run 2: approve some, reject one, leave one pending
    for issue_id in ("duplicate_rows", "missing:customer_age", "missing:discount"):
        client.patch(f"/recommendations/{by_issue[issue_id]['id']}", json={"status": "approved"})
    quantity_rec = by_issue["invalid:quantity"]
    selected = client.patch(f"/recommendations/{quantity_rec['id']}",
                            json={"status": "pending", "action": "replace_custom"})
    check("custom replacement option is saved on the recommendation",
          selected.status_code == 200 and selected.json()["action"] == "replace_custom")
    invalid_value = client.patch(f"/recommendations/{quantity_rec['id']}",
                                 json={"status": "pending", "action": "replace_custom", "custom_value": "not-a-number"})
    check("custom replacement rejects values that do not match a numeric column", invalid_value.status_code == 422)
    saved_value = client.patch(f"/recommendations/{quantity_rec['id']}",
                               json={"status": "pending", "action": "replace_custom", "custom_value": "0"})
    check("custom numeric value is persisted before approval",
          saved_value.status_code == 200 and saved_value.json()["settings"].get("custom_value") == "0")
    approved_value = client.patch(f"/recommendations/{quantity_rec['id']}", json={"status": "approved"})
    check("approval retains the selected action and custom value",
          approved_value.status_code == 200 and approved_value.json()["action"] == "replace_custom"
          and approved_value.json()["settings"].get("custom_value") == "0"
          and approved_value.json()["status"] == "approved")
    client.patch(f"/recommendations/{by_issue['text:region']['id']}", json={"status": "rejected"})
    check("an outlier recommendation is left pending", by_issue["outliers:unit_price"]["status"] == "pending")

    response = client.post(f"{base}/clean")
    body = response.json()
    check("cleaning with approvals succeeds", response.status_code == 200)
    applied = body["applied"]
    pairs = {(a["action"], a["column"]) for a in applied}
    check("exactly the approved steps ran",
          ("drop_duplicates", None) in pairs and ("replace_custom", "quantity") in pairs
          and {c for a, c in pairs if a.startswith("impute")} == {"customer_age", "discount"} and len(applied) == 4)
    orders = [ACTION_ORDER[a["action"]] for a in applied]
    check("steps ran in the fixed order", orders == sorted(orders) and [a["step"] for a in applied] == [1, 2, 3, 4])
    by_action = {a["action"]: a for a in applied}
    check("duplicates removed first, then both remaining negative quantities were replaced",
          by_action["drop_duplicates"]["rows_affected"] == 20
          and by_action["replace_custom"]["rows_affected"] == 2
          and "with 0" in by_action["replace_custom"]["detail"])
    check("nothing was skipped", body["skipped"] == [])

    cleaned = pd.read_parquet(cleaned_file)
    deduped = raw_frame.drop_duplicates().reset_index(drop=True)
    check("600 rows remain (620 minus 20 duplicates)", len(cleaned) == 600 and body["rows"] == {"before": 620, "after": 600})
    check("approved fills left no gaps", cleaned["customer_age"].notna().all() and cleaned["discount"].notna().all())
    check("the saved custom value replaced both invalid quantities in cleaned.parquet",
          int(cleaned["quantity"].isna().sum()) == 0 and list(cleaned.loc[[5, 6], "quantity"]) == [0, 0])
    check("a REJECTED recommendation changed nothing (region variants remain)", "cairo" in set(cleaned["region"]))
    check("a PENDING recommendation changed nothing (extreme prices remain)", float(cleaned["unit_price"].max()) == 50000.0)
    check("columns nobody touched are identical to the raw data",
          all(cleaned[c].equals(deduped[c]) for c in ("order_id", "region", "unit_price", "city_ar")))
    check("original.csv and raw.parquet are byte-for-byte unchanged",
          sha(original) == hashes["original"] and sha(raw) == hashes["raw"])
    check("quality score rose after cleaning", body["after"]["score"] > body["before"]["score"])
    check("duplicate rows dropped to zero in the after-report", body["after"]["duplicate_rows"] == 0)

    with SessionLocal() as db:
        operations = db.query(CleaningOperation).filter_by(dataset_id=dataset_id).order_by(CleaningOperation.step_order).all()
        statuses = {r.params["issue_id"]: r.status for r in db.query(Recommendation).filter_by(dataset_id=dataset_id).all()}
        dataset = db.get(Dataset, dataset_id)
        check("one logged operation per applied step, numbered 1..n",
              [o.step_order for o in operations] == [1, 2, 3, 4] and sum(o.rows_affected for o in operations) == sum(a["rows_affected"] for a in applied))
        check("cleaning did not change any approval status",
              statuses["text:region"] == "rejected" and statuses["outliers:unit_price"] == "pending"
              and statuses["duplicate_rows"] == "approved")
        check("dataset is marked cleaned and a cleaned quality report is stored",
              dataset.status == "cleaned" and db.query(QualityReport).filter_by(dataset_id=dataset_id, stage="cleaned").count() == 1)

    history = client.get(f"{base}/cleaning-history").json()
    check("history lists the same steps with readable labels",
          len(history["operations"]) == 4 and history["cleaned"] and history["after"]["score"] == body["after"]["score"]
          and all(op["label"] != op["action"] for op in history["operations"]))

    again = client.post(f"{base}/clean").json()
    with SessionLocal() as db:
        check("cleaning again replaces the log instead of doubling it",
              len(again["applied"]) == 4 and db.query(CleaningOperation).filter_by(dataset_id=dataset_id).count() == 4)

    # ---- downloads
    response = client.get(f"{base}/download?format=csv")
    back = pd.read_csv(io.BytesIO(response.content), encoding="utf-8-sig")
    check("CSV download: starts with a byte-order mark, same rows, Arabic intact",
          response.status_code == 200 and response.content[:3] == b"\xef\xbb\xbf" and len(back) == 600
          and "القاهرة" in set(back["city_ar"]) and "attachment" in response.headers["content-disposition"])
    as_text = pd.read_csv(io.BytesIO(response.content), encoding="utf-8-sig", dtype=str)
    check("CSV download contains the applied whole-number replacements",
          not as_text["quantity"].dropna().str.contains(".", regex=False).any()
          and back.loc[[5, 6], "quantity"].tolist() == [0, 0] and back["quantity"].isna().sum() == 0)
    response = client.get(f"{base}/download?format=xlsx")
    sheet = openpyxl.load_workbook(io.BytesIO(response.content)).active
    check("Excel download: reopens with the same rows, Arabic intact",
          response.status_code == 200 and sheet.max_row == 601 and any(c.value == "القاهرة" for c in sheet["C"]))
    check("an unknown download format is refused", client.get(f"{base}/download?format=pdf").status_code == 422)

    # ---- a tampered database row must not be executed
    with SessionLocal() as db:
        rec = db.get(Recommendation, by_issue["outliers:unit_price"]["id"])
        rec.action, rec.status = "drop_column", "approved"   # an action that was never offered for this row
        db.commit()
    tampered = client.post(f"{base}/clean").json()
    after_tamper = pd.read_parquet(cleaned_file)
    check("an approved action that was never offered is skipped with a reason",
          any(s["action"] == "drop_column" and "not one of the options" in s["reason"] for s in tampered["skipped"]))
    check("... and the column it targeted is still there", "unit_price" in after_tamper.columns and len(after_tamper) == 600)
    check("original.csv and raw.parquet are STILL unchanged after every run",
          sha(original) == hashes["original"] and sha(raw) == hashes["raw"])

finally:
    with SessionLocal() as db:
        db.query(CleaningOperation).filter_by(dataset_id=dataset_id).delete()
        db.query(Recommendation).filter_by(dataset_id=dataset_id).delete()
        db.query(QualityReport).filter_by(dataset_id=dataset_id).delete()
        db.query(Dataset).filter_by(id=dataset_id).delete()
        db.commit()
    shutil.rmtree(folder, ignore_errors=True)

print(f"\n{'ALL CHECKS PASSED' if not failures else str(failures) + ' CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)
