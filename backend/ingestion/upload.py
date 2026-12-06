import shutil

import polars as pl
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from database import get_db
from ingestion.reader import read_file, save_parquet
from ingestion.validation import (
    MAX_FILE_BYTES,
    ValidationError,
    validate_dataframe,
    validate_filename,
    validate_size,
)
from models import Dataset, new_id
from storage import dataset_dir, original_file_path, raw_parquet_path
from utils import to_json_safe

router = APIRouter(prefix="/datasets", tags=["datasets"])


def _preview_rows(df: pl.DataFrame, limit: int = 20) -> list[dict]:
    return [
        {column: to_json_safe(value) for column, value in row.items()}
        for row in df.head(limit).to_dicts()
    ]


@router.post("/upload")
def upload_dataset(file: UploadFile = File(...), db: Session = Depends(get_db)):
    filename = file.filename or "dataset"

    # 1. Check the name and size before touching the disk.
    try:
        extension = validate_filename(filename)
        contents = file.file.read(MAX_FILE_BYTES + 1)  # read one byte past the limit to detect oversize
        validate_size(len(contents))
    except ValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    # 2. Save the original, exactly as received.
    dataset_id = new_id()
    folder = dataset_dir(dataset_id)
    folder.mkdir(parents=True, exist_ok=True)
    original_path = original_file_path(dataset_id, extension)
    original_path.write_bytes(contents)

    # 3. Read it, validate it, and store the working copy as Parquet.
    parquet_path = raw_parquet_path(dataset_id)
    try:
        df = read_file(original_path)
        validate_dataframe(df)
        save_parquet(df, parquet_path)
    except ValidationError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(
            status_code=400,
            detail="Could not read this file. Make sure it is a valid CSV or Excel (.xlsx) file with a header row.",
        ) from exc

    # 4. Remember it in the database.
    dataset = Dataset(
        id=dataset_id,
        name=filename,
        original_path=str(original_path),
        raw_parquet_path=str(parquet_path),
        n_rows=df.height,
        n_cols=df.width,
        status="uploaded",
    )
    db.add(dataset)
    db.commit()

    return {
        "dataset_id": dataset_id,
        "name": filename,
        "n_rows": df.height,
        "n_cols": df.width,
        "columns": [{"name": name, "dtype": str(dtype)} for name, dtype in df.schema.items()],
        "preview": _preview_rows(df),
    }