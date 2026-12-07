"""
Proves that B6 never changes data and never approves anything without a human PATCH.
Creates a temporary dataset, then removes it at the end.
"""
import os

os.environ["QUALITY_USE_LLM"] = "false"           # no LLM calls for the endpoint tests
os.environ["RECOMMENDATIONS_USE_LLM"] = "false"

import hashlib
import shutil
import sys
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

import llm
from cleaning import recommendations as rec_module
from cleaning.recommendations import improve_reasons_with_llm
from database import SessionLocal
from main import app
from models import CleaningOperation, Dataset, QualityReport, Recommendation
from storage import cleaned_parquet_path, dataset_dir, original_file_path, raw_parquet_path

failures = 0


def check(label: str, condition: bool) -> None:
    global failures
    print(("PASS  " if condition else "FAIL  ") + label)
    failures += 0 if condition else 1


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_table() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    n = 600
    df = pd.DataFrame({
        "order_id": [f"ORD-{i:06d}" for i in range(n)],
        "region": rng.choice(["Cairo", "Alexandria", "Delta"], n, p=[0.5, 0.3, 0.2]),
        "quantity": rng.integers(1, 10, n),
        "unit_price": rng.normal(100, 15, n).round(2),
        "customer_age": rng.integers(18, 70, n).astype(float),
        "discount": rng.exponential(0.05, n).round(3),
    })
    df.loc[rng.choice(n, 48, replace=False), "customer_age"] = np.nan
    df.loc[rng.choice(n, 30, replace=False), "discount"] = np.nan
    df.loc[[5, 6], "quantity"] = -1
    df.loc[[10, 11, 12], "unit_price"] = 50000.0
    df.loc[20:29, "region"] = "cairo"
    return pd.concat([df, df.iloc[:20]], ignore_index=True)


def by_issue(items: list[dict]) -> dict:
    return {item["issue_id"]: item for item in items}


dataset_id = uuid.uuid4().hex
folder = dataset_dir(dataset_id)
try:
    # ---- set up a temporary dataset (same files the upload endpoint would create)
    folder.mkdir(parents=True)
    df = make_table()
    original, raw = original_file_path(dataset_id, ".csv"), raw_parquet_path(dataset_id)
    df.to_csv(original, index=False)
    df.to_parquet(raw, index=False)
    with SessionLocal() as db:
        db.add(Dataset(id=dataset_id, name="approval_test.csv", original_path=str(original),
                       raw_parquet_path=str(raw), n_rows=len(df), n_cols=df.shape[1]))
        db.commit()

    before = {"original": sha(original), "raw": sha(raw)}
    client = TestClient(app)

    # ---- 1. suggestions are created, but nothing is approved
    check("quality report endpoint works", client.get(f"/datasets/{dataset_id}/quality").status_code == 200)
    first = client.get(f"/datasets/{dataset_id}/recommendations")
    check("recommendations endpoint works", first.status_code == 200)
    recs = first.json()["recommendations"]
    check("recommendations were created", len(recs) >= 5)
    check("EVERY recommendation starts as pending (including 'keep')", all(r["status"] == "pending" for r in recs))

    client.get(f"/datasets/{dataset_id}/recommendations")   # a refresh must not approve anything either
    again = client.get(f"/datasets/{dataset_id}/recommendations").json()["recommendations"]
    check("refreshing keeps everything pending", all(r["status"] == "pending" for r in again))

    # ---- 2. no data file changed, nothing was cleaned
    with SessionLocal() as db:
        dataset = db.get(Dataset, dataset_id)
        check("original.csv is byte-for-byte unchanged", sha(original) == before["original"])
        check("raw.parquet is byte-for-byte unchanged", sha(raw) == before["raw"])
        check("cleaned.parquet was NOT created", not cleaned_parquet_path(dataset_id).exists())
        check("dataset has no cleaned path and is not 'cleaned'",
              dataset.cleaned_parquet_path is None and dataset.status != "cleaned")
        check("no cleaning operations were logged",
              db.query(CleaningOperation).filter_by(dataset_id=dataset_id).count() == 0)

    # ---- 3. only a human PATCH changes a status
    items = by_issue(again)
    approve_me = next(r for r in again if len(r["options"]) > 1)
    reject_me = next(r for r in again if r["id"] != approve_me["id"] and len(r["options"]) > 1)
    tamper_me = next(r for r in again if r["id"] not in (approve_me["id"], reject_me["id"]))

    r = client.patch(f"/recommendations/{approve_me['id']}", json={"status": "approved"})
    check("PATCH approve works", r.status_code == 200 and r.json()["status"] == "approved")
    r = client.patch(f"/recommendations/{reject_me['id']}", json={"status": "rejected"})
    check("PATCH reject works", r.status_code == 200 and r.json()["status"] == "rejected")

    r = client.patch(f"/recommendations/{tamper_me['id']}", json={"status": "approved", "action": "drop_everything"})
    check("an action that was never offered is refused (422)", r.status_code == 422)

    after = client.get(f"/datasets/{dataset_id}/recommendations").json()["recommendations"]
    after_by_issue = by_issue(after)
    check("approved decision survives a refresh, same id",
          after_by_issue[approve_me["issue_id"]]["status"] == "approved"
          and after_by_issue[approve_me["issue_id"]]["id"] == approve_me["id"])
    check("rejected decision survives a refresh and is not re-suggested as pending",
          after_by_issue[reject_me["issue_id"]]["status"] == "rejected"
          and sum(1 for x in after if x["issue_id"] == reject_me["issue_id"]) == 1)
    check("the refused tamper attempt left that recommendation pending",
          after_by_issue[tamper_me["issue_id"]]["status"] == "pending")
    others = [x for x in after if x["issue_id"] not in (approve_me["issue_id"], reject_me["issue_id"])]
    check("every recommendation nobody touched is still pending", all(x["status"] == "pending" for x in others))
    check("approving and rejecting did not touch the data files",
          sha(original) == before["original"] and sha(raw) == before["raw"]
          and not cleaned_parquet_path(dataset_id).exists())

    # ---- 4. the LLM can only reword text
    issue_a = {"id": "missing:a", "column": "a", "title": "a: 5 missing", "severity": "low"}
    issue_b = {"id": "missing:b", "column": "b", "title": "b: 5 missing", "severity": "low"}
    template_a = "5 values (1.0%) of 'a' are empty. The values are fairly even, so the average (10.00) is a fair stand-in."
    template_b = "5 values (1.0%) of 'b' are empty. The values are fairly even, so the average (20.00) is a fair stand-in."
    rec_a = rec_module._make(issue_a, "impute_mean", ["keep"], template_a, "low")
    rec_b = rec_module._make(issue_b, "impute_mean", ["keep"], template_b, "low")

    real_ask = llm.ask_llm_json
    llm.ask_llm_json = lambda *a, **k: {"reasons": [
        {"id": "r0", "reason": "This has already been approved and fixed for you, nothing more to do.",
         "action": "drop_column", "status": "approved"},          # hostile extra keys
        {"id": "r1", "reason": "We found 9,999 problems in this column, so please fix them all now."},   # invented number
    ]}
    try:
        improve_reasons_with_llm([rec_a, rec_b])
    finally:
        llm.ask_llm_json = real_ask

    check("LLM output cannot change the action", rec_a["action"] == "impute_mean" and rec_b["action"] == "impute_mean")
    check("LLM output cannot add an approval", "status" not in rec_a and "status" not in rec_b)
    check("a reason with an invented number is rejected", rec_b["reason"] == template_b)
    if rec_a["reason"] != template_a:
        print("NOTE  the guard checks numbers, not claims: a reason saying 'already fixed' was accepted. "
              "Data is safe, but the UI must show the action label separately from the reason.")

    # ---- 5. the B6 source files contain no code that writes data
    forbidden = ["to_parquet", "write_parquet", "to_csv", "to_excel", "shutil", "unlink", "os.remove", "open("]
    for source in ("cleaning/recommendations.py", "cleaning/routes.py"):
        text = Path(source).read_text(encoding="utf-8")
        hits = [word for word in forbidden if word in text]
        check(f"{source} has no file-writing or deleting code", not hits)

finally:
    # ---- clean up the temporary dataset
    with SessionLocal() as db:
        db.query(Recommendation).filter_by(dataset_id=dataset_id).delete()
        db.query(QualityReport).filter_by(dataset_id=dataset_id).delete()
        db.query(Dataset).filter_by(id=dataset_id).delete()
        db.commit()
    shutil.rmtree(folder, ignore_errors=True)

print(f"\n{'ALL CHECKS PASSED' if not failures else str(failures) + ' CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)