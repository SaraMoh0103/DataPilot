from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def dataset_dir(dataset_id: str) -> Path:
    return DATA_DIR / dataset_id


def original_file_path(dataset_id: str, extension: str) -> Path:
    # We never use the visitor's filename on disk (it could contain "../" tricks).
    return dataset_dir(dataset_id) / f"original{extension}"


def raw_parquet_path(dataset_id: str) -> Path:
    return dataset_dir(dataset_id) / "raw.parquet"


def cleaned_parquet_path(dataset_id: str) -> Path:
    return dataset_dir(dataset_id) / "cleaned.parquet"