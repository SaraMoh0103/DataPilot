from datetime import timezone
from pathlib import Path

import polars as pl
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import Dataset, QualityReport
from utils import to_json_safe

router = APIRouter(prefix="/datasets", tags=["datasets"])


def _iso_utc(moment):
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat()


def _summary(dataset: Dataset, report: QualityReport | None) -> dict:
    return {
        "dataset_id": dataset.id,
        "name": dataset.name,
        "n_rows": dataset.n_rows,
        "n_cols": dataset.n_cols,
        "status": dataset.status,
        "created_at": _iso_utc(dataset.created_at),
        "available": bool(dataset.raw_parquet_path) and Path(dataset.raw_parquet_path).exists(),
        "quality_score": report.score if report else None,
        "quality_rating": (report.report or {}).get("rating") if report else None,
    }


def _preview_rows(df: pl.DataFrame, limit: int = 20) -> list[dict]:
    return [
        {column: to_json_safe(value) for column, value in row.items()}
        for row in df.head(limit).to_dicts()
    ]


@router.get("")
def list_datasets(db: Session = Depends(get_db)):
    datasets = db.query(Dataset).order_by(Dataset.created_at.desc()).all()
    reports = {
        report.dataset_id: report
        for report in db.query(QualityReport).filter(QualityReport.stage == "raw").all()
    }
    return {"datasets": [_summary(dataset, reports.get(dataset.id)) for dataset in datasets]}


@router.get("/{dataset_id}")
def get_dataset(dataset_id: str, db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    parquet_path = Path(dataset.raw_parquet_path or "")
    if not parquet_path.exists():
        raise HTTPException(status_code=404, detail="The stored data file is missing.")

    preview = pl.read_parquet(parquet_path, n_rows=20)  # only the first 20 rows are read
    report = (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == "raw")
        .first()
    )

    return {
        **_summary(dataset, report),
        "columns": [{"name": name, "dtype": str(dtype)} for name, dtype in preview.schema.items()],
        "preview": _preview_rows(preview),
    }