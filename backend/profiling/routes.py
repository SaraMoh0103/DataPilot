import os
from pathlib import Path

import polars as pl
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import Dataset, QualityReport, now
from profiling.column_semantics import request_llm_hints
from profiling.profiler import profile_dataset
from profiling.quality_checks import build_quality_report

router = APIRouter(prefix="/datasets", tags=["profiling"])


def _load_raw_dataframe(dataset: Dataset) -> pl.DataFrame:
    parquet_path = Path(dataset.raw_parquet_path)
    if not parquet_path.exists():
        raise HTTPException(status_code=404, detail="The stored data file is missing.")
    return pl.read_parquet(parquet_path)


def _cached_profile(dataset: Dataset, frame: pl.DataFrame | None = None) -> tuple[dict, bool]:
    if dataset.profile is not None:
        return dataset.profile, False
    dataset.profile = profile_dataset(frame if frame is not None else _load_raw_dataframe(dataset))
    return dataset.profile, True


def _ai_hints_enabled() -> bool:
    return os.getenv("QUALITY_USE_LLM", "true").strip().lower() in ("1", "true", "yes", "on")


@router.get("/{dataset_id}/profile")
def get_profile(dataset_id: str, db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    profile, changed = _cached_profile(dataset)

    if dataset.status == "uploaded":
        dataset.status = "profiled"
        changed = True

    if changed:
        db.commit()

    return {"dataset_id": dataset.id, "name": dataset.name, "profile": profile}


@router.get("/{dataset_id}/quality")
def get_quality(dataset_id: str, refresh_hints: bool = False, db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    df_polars = _load_raw_dataframe(dataset)
    profile, _ = _cached_profile(dataset, df_polars)

    # Polars hands over to Pandas here: GX and the detectors work on Pandas.
    df = df_polars.to_pandas()

    existing = (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == "raw")
        .first()
    )

    # Reuse the AI hints saved with the previous report, so the same data always gets the same rules.
    llm_hints = None if refresh_hints or not existing else (existing.report or {}).get("llm_hints")
    if llm_hints is None and _ai_hints_enabled():
        llm_hints = request_llm_hints(df, profile)  # None if the AI is unavailable: data evidence still works

    report = build_quality_report(df, profile, llm_hints)

    if existing:
        existing.score = report["score"]
        existing.report = report
        existing.created_at = now()
    else:
        db.add(QualityReport(dataset_id=dataset_id, stage="raw", score=report["score"], report=report))

    if dataset.status in ("uploaded", "profiled"):
        dataset.status = "profiled"
    db.commit()

    return {"dataset_id": dataset.id, "name": dataset.name, "report": report}
