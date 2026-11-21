"""Frozen predictor metadata, with safe eligibility for selected-model combinations."""

import csv
from pathlib import Path

from memstara.matcher.catalog import build_catalog


def minimum_predictors(mode, hypothesis_skills=(), knowledge_mode="okf"):
    from memstara.pipeline.no_knowledge import SKILL

    if mode == "matcher_no_feedback" and knowledge_mode != "llm_only" and SKILL not in hypothesis_skills:
        return 1
    return 4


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


def instructions(snapshot: dict | None) -> str:
    if snapshot is None:
        return ""
    context = snapshot.get("feature_context")
    if context is None:
        return ""  # Historical snapshots retain their original experimental conditions.
    features = context.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("Frozen feature context is empty; cannot generate data-grounded questions")
    target = snapshot.get("y_column")
    if any(row.get("column") == target for row in features):
        raise ValueError("Outcome leaked into predictor context")
    return (
        "\nGenerate concepts from the fixed research contract and the skill's permitted knowledge. "
        "Variable availability is not evidence of association. Do not use a predictor catalog "
        "to originate or replace question concepts. A later mapping stage uses semantic matcher "
        "results for exact column names and measurement descriptions; these are not a validated "
        "clinical data dictionary. Report unsupported mappings and unknown timing, units or coding "
        "without inventing measurements. Preserve the driver's assigned stage and output schema.\n"
    )
