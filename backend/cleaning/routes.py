import os
import threading
from pathlib import Path
from typing import Literal

import polars as pl
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from cleaning.transformations import StepRefused, coerce_replacement_value
from cleaning.recommendations import build_recommendations, improve_reasons_with_llm
from database import get_db
from models import Dataset, QualityReport, Recommendation

router = APIRouter(tags=["cleaning"])

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# Two simultaneous GETs (React dev mode sends two) must not both rebuild the rows.
_regenerate_lock = threading.Lock()


def _ai_wording_enabled() -> bool:
    return os.getenv("RECOMMENDATIONS_USE_LLM", "true").strip().lower() in ("1", "true", "yes", "on")


def _load_raw_pandas(dataset: Dataset):
    path = Path(dataset.raw_parquet_path or "")
    if not path.exists():
        raise HTTPException(status_code=404, detail="The stored data file is missing.")
    return pl.read_parquet(path).to_pandas()  # same conversion the quality route uses


def _serialize(rec: Recommendation) -> dict:
    params = rec.params or {}
    return {
        "id": rec.id,
        "issue_id": params.get("issue_id"),
        "column": rec.column_name,
        "issue": rec.issue,
        "action": rec.action,
        "recommended_action": params.get("recommended_action", rec.action),
        "options": params.get("options", []),
        "settings": params.get("settings", {}),
        "risk": params.get("risk", "medium"),
        "reason": rec.reason,
        "severity": rec.severity,
        "status": rec.status,
    }


@router.get("/datasets/{dataset_id}/recommendations")
def get_recommendations(dataset_id: str, db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    quality = (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == "raw")
        .first()
    )
    if quality is None:
        raise HTTPException(status_code=409, detail="Run the quality check first, then ask for recommendations.")

    df = _load_raw_pandas(dataset)

    with _regenerate_lock:
        fresh, skipped = build_recommendations(quality.report, df)

        existing = db.query(Recommendation).filter(Recommendation.dataset_id == dataset_id).all()
        decided = {(r.params or {}).get("issue_id") for r in existing if r.status != "pending"}
        old_pending = {(r.params or {}).get("issue_id"): r for r in existing if r.status == "pending"}

        # Keep what the user already decided; rebuild only the pending ones.
        fresh = [rec for rec in fresh if rec["params"]["issue_id"] not in decided]

        # Reuse earlier AI wording when the facts have not changed, so a refresh costs no LLM call.
        needs_wording = []
        for rec in fresh:
            old = old_pending.get(rec["params"]["issue_id"])
            if old and (old.params or {}).get("template_reason") == rec["params"]["template_reason"]:
                rec["reason"] = old.reason
            else:
                needs_wording.append(rec)

        if needs_wording and _ai_wording_enabled():
            improve_reasons_with_llm(needs_wording)  # edits rec["reason"] in place; safe on failure

        db.query(Recommendation).filter(
            Recommendation.dataset_id == dataset_id, Recommendation.status == "pending"
        ).delete(synchronize_session=False)
        for rec in fresh:
            db.add(Recommendation(dataset_id=dataset_id, **rec))
        db.commit()

        rows = db.query(Recommendation).filter(Recommendation.dataset_id == dataset_id).all()

    rows.sort(key=lambda r: (SEVERITY_ORDER.get(r.severity, 3), r.column_name or ""))
    items = [_serialize(r) for r in rows]
    return {
        "dataset_id": dataset_id,
        "recommendations": items,
        "skipped": skipped,
        "summary": {
            "total": len(items),
            "pending": sum(i["status"] == "pending" for i in items),
            "approved": sum(i["status"] == "approved" for i in items),
            "rejected": sum(i["status"] == "rejected" for i in items),
        },
    }


class RecommendationUpdate(BaseModel):
    status: Literal["pending", "approved", "rejected"]
    action: str | None = None  # optional: pick one of the alternatives offered for this recommendation
    custom_value: str | None = None


@router.patch("/recommendations/{rec_id}")
def update_recommendation(rec_id: str, body: RecommendationUpdate, db: Session = Depends(get_db)):
    rec = db.get(Recommendation, rec_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Recommendation not found.")

    if body.action is not None:
        allowed = [option["action"] for option in (rec.params or {}).get("options", [])]
        if body.action not in allowed:
            raise HTTPException(status_code=422, detail=f"Action must be one of: {', '.join(allowed)}")
        rec.action = body.action
        if body.action == "replace_custom" and not (rec.params or {}).get("settings", {}).get("custom_value"):
            rec.status = "pending"

    if body.custom_value is not None:
        if rec.action != "replace_custom":
            raise HTTPException(status_code=422, detail="Select the custom replacement option first.")
        if len(body.custom_value) > 255 or not body.custom_value.strip():
            raise HTTPException(status_code=422, detail="Enter a replacement value of 1 to 255 characters.")
        # SQLAlchemy's JSON column does not track nested dict mutations. Copy the outer
        # object before assigning settings so the replacement is persisted to the DB.
        params = dict(rec.params or {})
        settings = dict(params.get("settings", {}))
        if settings.get("replace_kind") not in {
            "missing_values", "invalid_values", "outliers", "placeholder_values", "type_mismatch"
        }:
            raise HTTPException(status_code=422, detail="This issue does not support a custom replacement.")
        dataset = db.get(Dataset, rec.dataset_id)
        if dataset is None:
            raise HTTPException(status_code=404, detail="Dataset not found.")
        frame = _load_raw_pandas(dataset)
        if rec.column_name not in frame.columns:
            raise HTTPException(status_code=422, detail="The recommendation column is not in the dataset.")
        try:
            coerce_replacement_value(frame[rec.column_name], body.custom_value, settings)
        except StepRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        settings["custom_value"] = body.custom_value.strip()
        params["settings"] = settings
        rec.params = params

    rec.status = body.status
    db.commit()
    return _serialize(rec)
