"""Build a formatted, multi-sheet report workbook from saved quality, cleaning and EDA results."""
import io
from datetime import date, datetime
from math import isfinite

import pandas as pd
import xlsxwriter

from cleaning.labels import ACTION_LABELS
from dashboards.columns import humanize

MAX_CELL_TEXT = 32_767
MAX_COLUMN_WIDTH = 58


def _cell_value(value):
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    if isinstance(value, float) and not isfinite(value):
        return None
    if isinstance(value, str):
        return value[:MAX_CELL_TEXT]
    return value


def _write_table(workbook, name, headers, rows, header_format, text_format, integer_format, decimal_format):
    sheet = workbook.add_worksheet(name)
    sheet.freeze_panes(1, 0)
    for column, heading in enumerate(headers):
        sheet.write_string(0, column, str(heading), header_format)
    normalized = []
    for row_index, row in enumerate(rows, start=1):
        row_values = []
        for column, value in enumerate(row):
            value = _cell_value(value)
            row_values.append(value)
            if value is None:
                sheet.write_blank(row_index, column, None)
            elif isinstance(value, bool):
                sheet.write_boolean(row_index, column, value)
            elif isinstance(value, int):
                sheet.write_number(row_index, column, value, integer_format)
            elif isinstance(value, float):
                sheet.write_number(row_index, column, value, decimal_format)
            else:
                # Always write strings literally; dataset values must never become formulas.
                sheet.write_string(row_index, column, str(value)[:MAX_CELL_TEXT], text_format)
        normalized.append(row_values)

    for column, heading in enumerate(headers):
        samples = [str(row[column]) for row in normalized[:500] if column < len(row) and row[column] is not None]
        longest = max([len(str(heading)), *(len(value) for value in samples)], default=len(str(heading)))
        sheet.set_column(column, column, min(max(longest + 2, 12), MAX_COLUMN_WIDTH))
    if headers and normalized:
        sheet.autofilter(0, 0, len(normalized), len(headers) - 1)
    return sheet


def _quality_counts(report):
    counts = {}
    for check in (report or {}).get("checks", []):
        column = check.get("column")
        if not column:
            continue
        row = counts.setdefault(column, {"passed": 0, "failed": 0})
        row["passed" if check.get("passed") else "failed"] += 1
    return counts


def _issues_by_column(report):
    grouped = {}
    for issue in (report or {}).get("issues", []):
        column = issue.get("column")
        if column:
            grouped.setdefault(column, []).append(f"{str(issue.get('severity', '')).title()}: {issue.get('title', '')}")
    return grouped


def _quality_rows(before_df, after_df, before_report, after_report):
    before_checks, after_checks = _quality_counts(before_report), _quality_counts(after_report)
    after_issues = _issues_by_column(after_report)
    names = list(dict.fromkeys([*before_df.columns, *after_df.columns]))
    rows = []
    for name in names:
        before = before_df[name] if name in before_df.columns else None
        after = after_df[name] if name in after_df.columns else None
        rows.append([
            str(name), str(before.dtype) if before is not None else None,
            str(after.dtype) if after is not None else None,
            int(before.isna().sum()) if before is not None else None,
            int(after.isna().sum()) if after is not None else None,
            int(before.nunique(dropna=True)) if before is not None else None,
            int(after.nunique(dropna=True)) if after is not None else None,
            before_checks.get(name, {}).get("passed", 0), before_checks.get(name, {}).get("failed", 0),
            after_checks.get(name, {}).get("passed", 0), after_checks.get(name, {}).get("failed", 0),
            "\n".join(after_issues.get(name, [])),
        ])
    return rows


def _eda_rows(eda):
    rows = []
    for item in eda.get("numeric", []):
        rows.append(["Number", item["label"], item.get("count"), item.get("missing"), item.get("missing_pct"),
                     item.get("distinct"), item.get("mean"), item.get("median"), item.get("mode"),
                     item.get("min"), item.get("max"), item.get("std"), item.get("skew"), None])
    for item in eda.get("categorical", []):
        top = "; ".join(f"{value['value']} ({value['count']}, {value['share_pct']}%)" for value in item.get("top", [])[:10])
        rows.append(["Category", item["label"], item.get("count"), item.get("missing"), item.get("missing_pct"),
                     item.get("distinct"), None, None, None, None, None, None, None, top])
    for item in eda.get("dates", []):
        rows.append(["Date", humanize(item["column"]), None, None, None, None, None, None, None,
                     item.get("start"), item.get("end"), None, None, None])
    return rows


def _summary_rows(dataset, before_df, after_df, before_report, after_report):
    before_score = (before_report or {}).get("score")
    after_score = (after_report or {}).get("score")
    before_rating = (before_report or {}).get("rating")
    after_rating = (after_report or {}).get("rating")
    return [
        ["Dataset", dataset.name],
        ["Rows before cleaning", len(before_df)],
        ["Rows after cleaning", len(after_df)],
        ["Columns before cleaning", len(before_df.columns)],
        ["Columns after cleaning", len(after_df.columns)],
        ["Quality score before cleaning", f"{before_score} ({before_rating})" if before_score is not None else "Not available"],
        ["Quality score after cleaning", f"{after_score} ({after_rating})" if after_score is not None else "Not available"],
    ]


def build_report_workbook(dataset, before_df, after_df, before_report, after_report, operations, eda) -> bytes:
    """Create Summary, Quality, Cleaning Log, EDA Statistics and Correlations sheets."""
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    workbook.set_properties({"title": f"DataPilot report - {dataset.name}", "author": "DataPilot"})
    header = workbook.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F6FEB", "border": 0, "text_wrap": True, "valign": "vcenter"})
    text = workbook.add_format({"text_wrap": True, "valign": "top"})
    integer = workbook.add_format({"num_format": "#,##0"})
    decimal = workbook.add_format({"num_format": "#,##0.00##"})

    _write_table(workbook, "Summary", ["Measure", "Value"],
                 _summary_rows(dataset, before_df, after_df, before_report, after_report), header, text, integer, decimal)
    _write_table(workbook, "Quality", ["Column", "Type before", "Type after", "Missing before", "Missing after",
                 "Unique before", "Unique after", "Checks passed before", "Checks failed before", "Checks passed after",
                 "Checks failed after", "Issues after"],
                 _quality_rows(before_df, after_df, before_report, after_report), header, text, integer, decimal)

    log_rows = [[op.step_order, op.executed_at, ACTION_LABELS.get(op.action, op.action), op.column_name or "Whole table", op.rows_affected]
                for op in operations]
    _write_table(workbook, "Cleaning Log", ["Step", "Completed at", "Action", "Column", "Rows affected"],
                 log_rows, header, text, integer, decimal)

    _write_table(workbook, "EDA Statistics", ["Type", "Column", "Values", "Missing", "Missing %", "Unique",
                 "Mean", "Median", "Mode", "Minimum", "Maximum", "Std. deviation", "Skewness", "Most frequent values"],
                 _eda_rows(eda), header, text, integer, decimal)

    correlations = (eda.get("correlations") or {}).get("top_pairs", [])
    corr_rows = [[humanize(pair["a"]), humanize(pair["b"]), pair.get("direction"), pair.get("strength"),
                  pair.get("pearson"), pair.get("spearman"), pair.get("text")] for pair in correlations]
    _write_table(workbook, "Correlations", ["Column A", "Column B", "Direction", "Strength", "Pearson", "Spearman", "Explanation"],
                 corr_rows, header, text, integer, decimal)

    workbook.close()
    return buffer.getvalue()
