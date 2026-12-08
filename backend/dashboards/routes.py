import json
from pathlib import Path

import polars as pl
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from dashboards.ai_hints import ai_enabled, cached_hints
from dashboards.columns import DashboardError
from dashboards.generator import build_dashboard
from database import get_db
from models import Dataset, QualityReport
from storage import dataset_dir
from utils import deep_json_safe

router = APIRouter(prefix="/datasets", tags=["dashboard"])


@router.get("/{dataset_id}/dashboard")
def get_dashboard(
    dataset_id: str,
    metric: str | None = None,
    date: str | None = None,
    agg: str | None = None,
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    filters: str | None = None,
    db: Session = Depends(get_db),
):
    """
    The dashboard for the CLEANED data. Optional: metric / date / agg (sum, mean, median) pick what to summarize;
    from / to (YYYY-MM-DD) limit the dates; filters is JSON such as {"region": ["Cairo", "Delta"]}.
    """
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    path = Path(dataset.cleaned_parquet_path or "")
    if not dataset.cleaned_parquet_path or not path.exists():
        raise HTTPException(status_code=409, detail="Clean the dataset first, then open the dashboard.")

    parsed_filters = None
    if filters:
        try:
            parsed_filters = json.loads(filters)
        except ValueError:
            raise HTTPException(status_code=422, detail="filters must be JSON, for example {\"region\": [\"Cairo\"]}.") from None
        if not isinstance(parsed_filters, dict):
            raise HTTPException(status_code=422, detail="filters must be a JSON object of column -> list of values.")

    cleaned_report = (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == "cleaned")
        .first()
    )
    roles = (cleaned_report.report or {}).get("column_roles") if cleaned_report else None

    provider = (lambda columns, plan: cached_hints(dataset_dir(dataset_id), columns)) if ai_enabled() else None
    try:
        dashboard = build_dashboard(
            pl.read_parquet(path), roles, provider,
            overrides={"metric": metric, "date": date, "agg": agg},
            date_from=date_from, date_to=date_to, filters=parsed_filters,
        )
    except DashboardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return deep_json_safe({"dataset_id": dataset_id, "name": dataset.name, **dashboard})