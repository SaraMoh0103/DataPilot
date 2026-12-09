from collections import OrderedDict
import json
from pathlib import Path

import polars as pl
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from analytics.ai_summary import ai_summary
from analytics.selection import humanize, select_columns
from analytics.service import cached_eda
from analytics.trends import trends
from database import get_db
from models import Dataset, QualityReport
from storage import dataset_dir

router = APIRouter(prefix="/datasets", tags=["explore"])
_TREND_CACHE = OrderedDict()
_TREND_CACHE_SIZE = 64


def _load(db: Session, dataset_id: str):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    path = Path(dataset.cleaned_parquet_path or "")
    if not dataset.cleaned_parquet_path or not path.exists():
        raise HTTPException(status_code=409, detail="Clean the dataset first, then explore it.")
    report = (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == "cleaned")
        .first()
    )
    roles = (report.report or {}).get("column_roles") if report else None
    return dataset, cached_eda(path, dataset_id, roles)


@router.get("/{dataset_id}/eda")
def get_eda(dataset_id: str, summary: bool = True, db: Session = Depends(get_db)):
    """
    Everything for the Explore page. summary=false skips the AI summary so the page opens instantly;
    the summary can then be loaded on its own from /eda/summary.
    """
    dataset, eda = _load(db, dataset_id)
    text = ai_summary(dataset_dir(dataset_id), eda) if summary else None
    return {"dataset_id": dataset_id, "name": dataset.name, **eda, "ai_summary": text}


@router.get("/{dataset_id}/eda/summary")
def get_eda_summary(dataset_id: str, db: Session = Depends(get_db)):
    """Only the AI summary (null when unavailable). Cached, so repeated calls do not call the model again."""
    _, eda = _load(db, dataset_id)
    return {"dataset_id": dataset_id, "ai_summary": ai_summary(dataset_dir(dataset_id), eda)}


@router.get("/{dataset_id}/eda/trends")
def get_eda_trend(dataset_id: str, date: str, metric: str | None = None,
                  aggregation: str = Query("sum", pattern="^(sum|mean|median)$"),
                  db: Session = Depends(get_db)):
    """Calculate a trend for a user-selected date and measure using the cleaned dataset."""
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    path = Path(dataset.cleaned_parquet_path or "")
    if not dataset.cleaned_parquet_path or not path.exists():
        raise HTTPException(status_code=409, detail="Clean the dataset first, then explore it.")
    report = (db.query(QualityReport).filter(QualityReport.dataset_id == dataset_id,
              QualityReport.stage == "cleaned").first())
    roles = (report.report or {}).get("column_roles") if report else None
    stat = path.stat()
    cache_key = (dataset_id, stat.st_mtime_ns, stat.st_size, date, metric, aggregation,
                 json.dumps(roles or {}, sort_keys=True, default=str))
    if cache_key in _TREND_CACHE:
        _TREND_CACHE.move_to_end(cache_key)
        return {"dataset_id": dataset_id, "trends": _TREND_CACHE[cache_key]}
    frame = pl.read_parquet(path)
    selection = select_columns(frame, roles)
    date_names = {c["name"] for c in selection["dates"]}
    numeric = {c["name"]: c for c in selection["numeric"]}
    if date not in date_names:
        raise HTTPException(status_code=422, detail="Choose a date column available in this dataset.")
    if metric and metric not in numeric:
        raise HTTPException(status_code=422, detail="Choose a numeric measure available in this dataset.")
    label = humanize(metric) if metric else "Records"
    result = trends(frame.to_pandas(), date, {"column": metric, "label": label,
                                               "aggregation": aggregation if metric else "count"})
    _TREND_CACHE[cache_key] = result
    while len(_TREND_CACHE) > _TREND_CACHE_SIZE:
        _TREND_CACHE.popitem(last=False)
    return {"dataset_id": dataset_id, "trends": result}
