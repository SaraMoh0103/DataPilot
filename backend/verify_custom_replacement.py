"""Verify custom replacements survive recommendation updates and reach the cleaned parquet file."""
import shutil
import uuid
from unittest.mock import patch

import pandas as pd
import polars as pl
from fastapi import HTTPException

from cleaning.recommendations import build_recommendations
from cleaning.executor import run_cleaning
from cleaning.clean_routes import clean_dataset
from cleaning.routes import RecommendationUpdate, update_recommendation
from database import SessionLocal
from models import CleaningOperation, Dataset, QualityReport, Recommendation
from storage import cleaned_parquet_path, dataset_dir, raw_parquet_path


def require(condition, message):
    if not condition:
        raise AssertionError(message)
    print(f"PASS  {message}")


text_frame = pd.DataFrame({"category": ["North", None, "South"]})
text_cleaned, text_applied, text_skipped, _ = run_cleaning(text_frame, [{
    "id": "missing-category",
    "action": "replace_custom",
    "column": "category",
    "params": {
        "options": [{"action": "replace_custom"}],
        "settings": {"replace_kind": "missing_values", "custom_value": "Not provided"},
    },
}])
require(
    text_cleaned["category"].tolist() == ["North", "Not provided", "South"]
    and text_applied[0]["rows_affected"] == 1 and not text_skipped,
    "custom string replacement fills only missing categorical cells",
)

outlier_frame = pd.DataFrame({"amount": [10.0, 20.0, 999.0]})
outlier_cleaned, outlier_applied, outlier_skipped, _ = run_cleaning(outlier_frame, [{
    "id": "outlier-amount",
    "action": "replace_custom",
    "column": "amount",
    "params": {
        "options": [{"action": "replace_custom"}],
        "settings": {
            "replace_kind": "outliers", "lower_bound": 0.0, "upper_bound": 100.0,
            "custom_value": "0.5",
        },
    },
}])
require(
    outlier_cleaned["amount"].tolist() == [10.0, 20.0, 0.5]
    and outlier_applied[0]["rows_affected"] == 1 and not outlier_skipped,
    "custom float replacement targets only outlier rows",
)


dataset_id = uuid.uuid4().hex
recommendation_id = uuid.uuid4().hex
folder = dataset_dir(dataset_id)
folder.mkdir(parents=True)
raw_path = raw_parquet_path(dataset_id)
clean_path = cleaned_parquet_path(dataset_id)
table = pd.DataFrame({"quantity": [10, -5, 20, -3, 15]})
generated, _ = build_recommendations({
    "issues": [{
        "id": "invalid:quantity", "type": "invalid_values", "column": "quantity",
        "title": "Negative quantity values", "count": 2, "severity": "medium",
    }],
    "checks": [{
        "check": "invalid_negative", "column": "quantity", "min_value": 0, "confidence": "high",
    }],
    "column_roles": {}, "llm_hints": {}, "details": {},
}, table)
require(
    "replace_custom" in [option["action"] for option in generated[0]["params"]["options"]],
    "invalid-value recommendations offer custom replacement",
)
pl.from_pandas(table).write_parquet(raw_path)

raw_report = {
    "score": 70.0,
    "rating": "Fair",
    "sub_scores": {},
    "summary": {
        "n_rows": 5, "n_cols": 1, "missing_cells": 0, "duplicate_rows": 0,
        "invalid_cells": 2, "rows_with_invalid_or_extreme_values": 2, "issue_count": 1,
    },
    "llm_hints": {},
}
after_report = {
    "score": 95.0,
    "rating": "Excellent",
    "sub_scores": {},
    "summary": {
        "n_rows": 5, "n_cols": 1, "missing_cells": 0, "duplicate_rows": 0,
        "invalid_cells": 0, "rows_with_invalid_or_extreme_values": 0, "issue_count": 0,
    },
    "issues": [],
}

try:
    with SessionLocal() as db:
        db.add(Dataset(
            id=dataset_id, name="custom_replacement.csv", original_path=str(folder / "original.csv"),
            raw_parquet_path=str(raw_path), n_rows=len(table), n_cols=1,
        ))
        db.add(QualityReport(dataset_id=dataset_id, stage="raw", score=70.0, report=raw_report))
        db.add(Recommendation(
            id=recommendation_id,
            dataset_id=dataset_id,
            column_name="quantity",
            issue="2 values in quantity are below 0",
            action="set_null",
            status="pending",
            reason="Negative quantities are invalid.",
            severity="medium",
            params={
                "issue_id": "invalid:quantity",
                "recommended_action": "set_null",
                "risk": "medium",
                "options": [
                    {"action": "set_null", "label": "Replace with null"},
                    {"action": "replace_custom", "label": "Replace with a specific value"},
                    {"action": "keep", "label": "Leave as is"},
                ],
                "settings": {"replace_kind": "invalid_values", "min_value": 0},
            },
        ))
        db.commit()

        selected = update_recommendation(
            recommendation_id, RecommendationUpdate(status="pending", action="replace_custom"), db
        )
        require(selected["action"] == "replace_custom", "selected replacement action persists")

        try:
            update_recommendation(
                recommendation_id,
                RecommendationUpdate(status="pending", custom_value="not-a-number"), db,
            )
            raise AssertionError("Non-numeric replacement should be rejected")
        except HTTPException as exc:
            require(exc.status_code == 422, "backend rejects a text value for a numeric column")
            db.rollback()

        saved = update_recommendation(
            recommendation_id, RecommendationUpdate(status="pending", custom_value="0"), db
        )
        require(saved["settings"]["custom_value"] == "0", "zero is saved as a valid replacement value")

        approved = update_recommendation(
            recommendation_id, RecommendationUpdate(status="approved"), db
        )
        require(
            approved["status"] == "approved"
            and approved["action"] == "replace_custom"
            and approved["settings"]["custom_value"] == "0",
            "approval preserves the selected action and saved zero",
        )

        with patch("cleaning.clean_routes.profile_dataset", return_value={}), patch(
            "cleaning.clean_routes.build_quality_report", return_value=after_report
        ):
            result = clean_dataset(dataset_id, db)

        cleaned = pl.read_parquet(clean_path).to_pandas()
        require(
            cleaned["quantity"].tolist() == [10, 0, 20, 0, 15],
            "clean endpoint writes both replacements into cleaned.parquet",
        )
        require(
            result["applied"][0]["rows_affected"] == 2
            and "with 0" in result["applied"][0]["detail"]
            and result["skipped"] == [],
            "cleaning result confirms two affected values and no skipped step",
        )
        require(
            db.query(CleaningOperation).filter_by(dataset_id=dataset_id).one().action == "replace_custom",
            "custom replacement is included in cleaning history",
        )
finally:
    with SessionLocal() as db:
        db.query(CleaningOperation).filter_by(dataset_id=dataset_id).delete()
        db.query(Recommendation).filter_by(dataset_id=dataset_id).delete()
        db.query(QualityReport).filter_by(dataset_id=dataset_id).delete()
        db.query(Dataset).filter_by(id=dataset_id).delete()
        db.commit()
    shutil.rmtree(folder, ignore_errors=True)
