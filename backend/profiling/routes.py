from pathlib import Path

import polars as pl
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import Dataset
from profiling.profiler import profile_dataset

router = APIRouter(prefix="/datasets", tags=["profiling"])


@router.get("/{dataset_id}/profile")
def get_profile(dataset_id: str, db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    parquet_path = Path(dataset.raw_parquet_path)
    if not parquet_path.exists():
        raise HTTPException(status_code=404, detail="The stored data file is missing.")

    profile = profile_dataset(pl.read_parquet(parquet_path))

    if dataset.status == "uploaded":
        dataset.status = "profiled"
        db.commit()

    return {"dataset_id": dataset.id, "name": dataset.name, "profile": profile}