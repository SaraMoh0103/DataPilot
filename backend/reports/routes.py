import re
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from database import get_db
from models import Dataset
from reports.data_export import load_cleaned_dataframe, to_csv_bytes, to_xlsx_bytes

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