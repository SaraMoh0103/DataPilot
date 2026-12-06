import io
from pathlib import Path

import polars as pl
import polars.selectors as cs


def _decode_csv(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _detect_separator(text: str) -> str:
    sample = text[:5000]
    candidates = {",": sample.count(","), ";": sample.count(";"), "\t": sample.count("\t")}
    return max(candidates, key=candidates.get)


def _read_csv(path: Path) -> pl.DataFrame:
    text = _decode_csv(path)
    separator = _detect_separator(text)
    return pl.read_csv(
        io.BytesIO(text.encode("utf-8")),
        separator=separator,
        infer_schema_length=None,  # look at every row before deciding column types
        try_parse_dates=True,
    )


def _standardize(df: pl.DataFrame) -> pl.DataFrame:
    # Trim spaces in column names (only when that doesn't create duplicates).
    trimmed = {name: name.strip() for name in df.columns}
    if len(set(trimmed.values())) == len(trimmed):
        df = df.rename(trimmed)

    # NaN and null both mean "missing", so keep only null.
    return df.with_columns(cs.float().fill_nan(None))


def read_file(path: Path) -> pl.DataFrame:
    extension = path.suffix.lower()
    if extension == ".csv":
        df = _read_csv(path)
    elif extension == ".xlsx":
        df = pl.read_excel(path)  # first sheet; needs the fastexcel package
    else:
        raise ValueError(f"Unsupported file type: {extension}")
    return _standardize(df)


def save_parquet(df: pl.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(path)