import re
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from database import get_db
from models import CleaningOperation, Dataset, QualityReport
from reports.data_export import load_cleaned_dataframe, to_csv_bytes, to_xlsx_bytes
from reports.report_workbook import build_report_workbook
from analytics.service import cached_eda

router = APIRouter(prefix="/datasets", tags=["export"])

MEDIA_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@router.get("/{dataset_id}/download")
def download_cleaned(
    dataset_id: str,
    file_format: Literal["csv", "xlsx"] = Query("csv", alias="format"),
    db: Session = Depends(get_db),
):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    path = Path(dataset.cleaned_parquet_path or "")
    if not dataset.cleaned_parquet_path or not path.exists():
        raise HTTPException(status_code=409, detail="Clean the dataset first, then download it.")

    df = load_cleaned_dataframe(path)
    try:
        content = to_csv_bytes(df) if file_format == "csv" else to_xlsx_bytes(df)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc

    stem = Path(dataset.name).stem or "dataset"
    ascii_name = (re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "dataset") + f"_cleaned.{file_format}"
    full_name = quote(f"{stem}_cleaned.{file_format}")
    return Response(
        content=content,
        media_type=MEDIA_TYPES[file_format],
        headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{full_name}"},
    )


@router.get("/{dataset_id}/report.xlsx")
def download_report_workbook(dataset_id: str, db: Session = Depends(get_db)):
    """Download a workbook combining quality, cleaning history and calculated EDA."""
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    raw_path = Path(dataset.raw_parquet_path or "")
    cleaned_path = Path(dataset.cleaned_parquet_path or "")
    if not raw_path.is_file():
        raise HTTPException(status_code=404, detail="The original dataset file is missing.")
    if not cleaned_path.is_file():
        raise HTTPException(status_code=409, detail="Clean the dataset first, then download the report.")

    before_row = (db.query(QualityReport).filter(QualityReport.dataset_id == dataset_id,
                   QualityReport.stage == "raw").order_by(QualityReport.created_at.desc()).first())
    after_row = (db.query(QualityReport).filter(QualityReport.dataset_id == dataset_id,
                  QualityReport.stage == "cleaned").order_by(QualityReport.created_at.desc()).first())
    before_report = before_row.report if before_row else None
    after_report = after_row.report if after_row else None
    roles = (after_report or {}).get("column_roles") or (before_report or {}).get("column_roles")

    before_df = load_cleaned_dataframe(raw_path)
    after_df = load_cleaned_dataframe(cleaned_path)
    eda = cached_eda(cleaned_path, dataset_id, roles, use_hints=False)
    operations = (db.query(CleaningOperation).filter(CleaningOperation.dataset_id == dataset_id)
                  .order_by(CleaningOperation.step_order).all())
    content = build_report_workbook(dataset, before_df, after_df, before_report, after_report, operations, eda)

    stem = Path(dataset.name).stem or "dataset"
    ascii_name = (re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "dataset") + "_report.xlsx"
    full_name = quote(f"{stem}_report.xlsx")
    return Response(content=content, media_type=MEDIA_TYPES["xlsx"],
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{full_name}"})
