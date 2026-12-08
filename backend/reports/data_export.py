"""Turns a cleaned dataframe into downloadable CSV or Excel bytes."""
import io
from pathlib import Path

import pandas as pd
import polars as pl

MAX_EXCEL_ROWS = 1_048_575


def load_cleaned_dataframe(path: Path) -> pd.DataFrame:
    """Read cleaned.parquet; whole-number columns come back as integers (35, not 35.0)."""
    frame = pl.read_parquet(path)
    df = frame.to_pandas()
    for name, dtype in frame.schema.items():
        if name in df.columns and dtype.is_integer() and pd.api.types.is_float_dtype(df[name]):
            try:
                df[name] = df[name].astype("Int64")
            except (TypeError, ValueError):
                pass
    return df


def prepare_for_export(df: pd.DataFrame) -> pd.DataFrame:
    """Dates without a time of day are exported as plain dates; time zones are dropped (Excel cannot store them)."""
    out = df.copy()
    for column in out.columns:
        series = out[column]
        if not pd.api.types.is_datetime64_any_dtype(series):
            continue
        if getattr(series.dt, "tz", None) is not None:
            series = series.dt.tz_localize(None)
        present = series.dropna()
        if not present.empty and bool((present == present.dt.normalize()).all()):
            series = series.dt.date.where(series.notna(), None)
        out[column] = series
    return out


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    """UTF-8 with a byte-order mark, so Excel shows Arabic text correctly."""
    return prepare_for_export(df).to_csv(index=False).encode("utf-8-sig")


def to_xlsx_bytes(df: pd.DataFrame) -> bytes:
    if len(df) > MAX_EXCEL_ROWS:
        raise ValueError("This dataset has more rows than an Excel sheet can hold. Download the CSV instead.")
    prepared = prepare_for_export(df)
    prepared.columns = [str(name) for name in prepared.columns]
    buffer = io.BytesIO()
    # Text that starts with "=" must stay text, never become a formula or a link.
    options = {"options": {"strings_to_formulas": False, "strings_to_urls": False}}
    with pd.ExcelWriter(buffer, engine="xlsxwriter", engine_kwargs=options) as writer:
        sheet_name = "Cleaned data"
        prepared.to_excel(writer, sheet_name=sheet_name, index=False)
        sheet = writer.sheets[sheet_name]
        header = writer.book.add_format({"bold": True, "bg_color": "#E8EEF7", "border": 1})
        for position, name in enumerate(prepared.columns):
            sheet.write(0, position, name, header)
            longest = prepared[name].head(1000).astype(str).str.len().max() if len(prepared) else 0
            sheet.set_column(position, position, min(max(len(name), int(longest or 0)) + 2, 50))
        sheet.freeze_panes(1, 0)
        if len(prepared.columns):
            sheet.autofilter(0, 0, len(prepared), len(prepared.columns) - 1)
    return buffer.getvalue()