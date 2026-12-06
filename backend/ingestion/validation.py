from pathlib import Path

import polars as pl

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_ROWS = 200_000
MIN_COLUMNS = 2


class ValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def validate_filename(filename: str) -> str:
    """Return the lower-case extension, or raise ValidationError."""
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValidationError(f"Unsupported file type '{extension}'. Please upload one of: {allowed}.")
    return extension


def validate_size(size_in_bytes: int) -> None:
    if size_in_bytes == 0:
        raise ValidationError("The uploaded file is empty.")
    if size_in_bytes > MAX_FILE_BYTES:
        limit_mb = MAX_FILE_BYTES // (1024 * 1024)
        raise ValidationError(f"The file is too large. The limit is {limit_mb} MB.", status_code=413)


def validate_dataframe(df: pl.DataFrame) -> None:
    if df.height == 0:
        raise ValidationError("The file has a header but no data rows.")
    if df.width < MIN_COLUMNS:
        raise ValidationError(f"The file needs at least {MIN_COLUMNS} columns. Is the delimiter correct?")
    if df.height > MAX_ROWS:
        raise ValidationError(
            f"The file has {df.height:,} rows. The limit for this version is {MAX_ROWS:,}.",
            status_code=413,
        )