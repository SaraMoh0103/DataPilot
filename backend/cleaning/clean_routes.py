import os
import threading
from pathlib import Path

import polars as pl
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from cleaning.executor import restore_integer_columns, run_cleaning
from cleaning.labels import ACTION_LABELS
from database import get_db
from models import CleaningOperation, Dataset, QualityReport, Recommendation, now
from profiling.profiler import profile_dataset
from profiling.quality_checks import build_quality_report
from storage import cleaned_parquet_path
from utils import deep_json_safe

router = APIRouter(tags=["cleaning"])

# Two cleaning runs on the same dataset must never write the same file at the same time.
_clean_lock = threading.Lock()


def _summary(report: dict) -> dict:
    s = report["summary"]
    return {
        "score": report["score"],
        "rating": report["rating"],
        "sub_scores": report["sub_scores"],
        "rows": s["n_rows"],
        "columns": s["n_cols"],
        "missing_cells": s["missing_cells"],
        "duplicate_rows": s["duplicate_rows"],
        "invalid_cells": s["invalid_cells"],
        "rows_with_invalid_or_extreme_values": s["rows_with_invalid_or_extreme_values"],
        "issue_count": s["issue_count"],
    }


def _stored_report(db: Session, dataset_id: str, stage: str) -> QualityReport | None:
    return (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == stage)
        .first()
    )


@router.post("/datasets/{dataset_id}/clean")
def clean_dataset(dataset_id: str, db: Session = Depends(get_db)):
    """Apply ONLY the recommendations the user approved. Reads raw.parquet, writes cleaned.parquet, nothing else."""
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    raw_report = _stored_report(db, dataset_id, "raw")
    if raw_report is None:
        raise HTTPException(status_code=409, detail="Run the quality check and review the recommendations first.")

    raw_path = Path(dataset.raw_parquet_path or "")
    if not raw_path.exists():
        raise HTTPException(status_code=404, detail="The stored data file is missing.")

    recommendations = db.query(Recommendation).filter(Recommendation.dataset_id == dataset_id).all()
    approved = [
        {"id": r.id, "action": r.action, "column": r.column_name, "params": r.params or {}}
        for r in recommendations
        if r.status == "approved"
    ]
    counts = {
        "approved": len(approved),
        "pending": sum(r.status == "pending" for r in recommendations),
        "rejected": sum(r.status == "rejected" for r in recommendations),
    }

    final_path = cleaned_parquet_path(dataset_id)
    temp_path = final_path.with_name("cleaned.tmp.parquet")

    with _clean_lock:
        raw_pl = pl.read_parquet(raw_path)
        cleaned, applied, skipped, left_as_is = run_cleaning(raw_pl.to_pandas(), approved)
        cleaned = restore_integer_columns(cleaned, raw_pl.schema)

        try:
            pl.from_pandas(cleaned).write_parquet(temp_path)  # a temporary file first: no half-written result
            cleaned_pl = pl.read_parquet(temp_path)
            # Same path as the raw report (Polars profile, then Pandas), with the same saved AI hints: no new AI call.
            after_report = build_quality_report(
                cleaned_pl.to_pandas(), profile_dataset(cleaned_pl), (raw_report.report or {}).get("llm_hints")
            )
            os.replace(temp_path, final_path)
        except Exception as exc:
            temp_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"The cleaned data could not be saved: {exc}") from exc

        # The audit trail describes the file that is on disk now, so it replaces the previous run's.
        db.query(CleaningOperation).filter(CleaningOperation.dataset_id == dataset_id).delete()
        for step in applied:
            db.add(CleaningOperation(
                dataset_id=dataset_id, step_order=step["step"], action=step["action"],
                column_name=step["column"], rows_affected=step["rows_affected"],
            ))

        existing = _stored_report(db, dataset_id, "cleaned")
        if existing:
            existing.score, existing.report, existing.created_at = after_report["score"], after_report, now()
        else:
            db.add(QualityReport(dataset_id=dataset_id, stage="cleaned", score=after_report["score"], report=after_report))

        dataset.cleaned_parquet_path = str(final_path)
        dataset.status = "cleaned"
        db.commit()

    return deep_json_safe({
        "dataset_id": dataset_id,
        "status": "cleaned",
        "applied": applied,
        "skipped": skipped,
        "left_as_is": left_as_is,
        "recommendations": counts,
        "rows": {"before": raw_report.report["summary"]["n_rows"], "after": after_report["summary"]["n_rows"]},
        "before": _summary(raw_report.report),
        "after": _summary(after_report),
        "remaining_issues": [
            {"id": i["id"], "title": i["title"], "severity": i["severity"]} for i in after_report["issues"]
        ],
    })


@router.get("/datasets/{dataset_id}/cleaning-history")
def cleaning_history(dataset_id: str, db: Session = Depends(get_db)):
    if db.get(Dataset, dataset_id) is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    operations = (
        db.query(CleaningOperation)
        .filter(CleaningOperation.dataset_id == dataset_id)
        .order_by(CleaningOperation.step_order)
        .all()
    )
    raw_report, cleaned_report = _stored_report(db, dataset_id, "raw"), _stored_report(db, dataset_id, "cleaned")
    return deep_json_safe({
        "dataset_id": dataset_id,
        "cleaned": cleaned_report is not None,
        "operations": [
            {
                "step": op.step_order, "action": op.action, "label": ACTION_LABELS.get(op.action, op.action),
                "column": op.column_name, "rows_affected": op.rows_affected, "executed_at": op.executed_at,
            }
            for op in operations
        ],
        "before": _summary(raw_report.report) if raw_report and cleaned_report else None,
        "after": _summary(cleaned_report.report) if cleaned_report else None,
    })