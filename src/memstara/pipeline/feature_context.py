# To trace how this module is used, follow its import in snapshot.py and ../control/service.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_feature_context.py and
# ../../../tests/test_research_inputs.py.
"""Frozen predictor metadata, with safe eligibility for selected-model combinations."""

import csv
from pathlib import Path

from memstara.matcher.catalog import build_catalog


def minimum_predictors(mode):
    return 1 if mode == "matcher_no_feedback" else 4


# For a worked input to freeze_feature_context(), see
# test_missing_target_and_empty_predictors_fail_closed in ../../../tests/test_feature_context.py.
def freeze_feature_context(
    dataset: Path, target: str, *, require_complete: bool = False, missing_policy=None, require_numeric=None, minimum=4
) -> dict:
    """Expose label meanings and eligibility metadata, never patient values or outcomes."""
    with dataset.open(newline="", encoding="utf-8-sig") as stream:
        columns = next(csv.reader(stream), [])
    if not target or target not in columns:
        raise ValueError("Feature context requires the configured target in the dataset header")
    entries = build_catalog(columns, target)
    eligibility = None
    if require_complete:
        from memstara.evaluation import validate_clean_dataset

        frame = validate_clean_dataset(dataset, target, missing_policy=missing_policy, require_numeric=require_numeric)
        excluded = [
            entry.feature_name
            for entry in entries
            if frame[entry.feature_name].isna().any() and missing_policy != "impute_train_v1"
        ]
        excluded_set = set(excluded)
        entries = [entry for entry in entries if entry.feature_name not in excluded_set]
        eligibility = {
            "version": "complete_predictors_v1",
            "rule": (
                "User-approved training-only imputation"
                if missing_policy == "impute_train_v1"
                else "Complete predictors required without imputation"
            ),
            "excluded_columns": excluded,
            "excluded_count": len(excluded),
            "eligible_count": len(entries),
            "rows_changed": False,
            "values_changed": False,
            "outcome_associations_used": False,
        }
        if minimum == 4 and len(entries) < minimum:
            raise ValueError(
                "The selected Logistic Regression combination requires at least four complete eligible predictors; "
                "no model calls were made and no rows or values were changed"
            )
    if not entries:
        raise ValueError("No predictors available for question generation")
    return {
        "version": "complete_catalog_v1" if require_complete else "header_catalog_v1",
        **({"eligibility": eligibility} if eligibility else {}),
        "meaning_source": "matcher catalog derived from column labels; not a validated clinical data dictionary",
        "features": [
            {"column": entry.feature_name, "meaning": entry.match_text, "kind": entry.feature_type} for entry in entries
        ],
    }
