"""Bind ML tools to a claimed board task; never infer a filename from similar paths."""

import json
from pathlib import Path

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("ml_agent/instructions/ml")


INSTRUCTIONS = _guidance_text("ml_task_input_binding_call_get")


class MLInputError(ValueError):
    def __init__(self, code, message, hint):
        super().__init__(message)
        self.code = code
        self.hint = hint

    def response(self):
        return {"error": str(self), "code": self.code, "hint": self.hint}


async def read_task(task_id, run_tag):
    import asyncpg
    from memstara.blackboard import dsn

    connection = await asyncpg.connect(dsn(), timeout=10, command_timeout=10)
    try:
        # Both predicates are required: an ID from another run must not disclose
        # that run's private paths, target or evaluation metadata.
        row = await connection.fetchrow(
            "SELECT task_id, run_tag, trial, task_type, status, claimed_by, "
            "subset_path, y_column, evaluation FROM memstara_blackboard "
            "WHERE task_id=$1 AND run_tag=$2",
            task_id,
            run_tag,
        )
        return dict(row) if row else None
    finally:
        await connection.close()


async def resolve(path, y_column, task_id, worker, snapshot, root):
    """Keep standalone path callers, but require task identity in UI pipelines.

    A task-bound request ignores legacy path/target strings: the database owns
    both. This also lets an older frozen prompt recover by adding task_id and
    worker without retyping a long filename correctly.
    """
    scoped = bool((snapshot or {}).get("pipeline_id"))
    if task_id is None:
        if scoped:
            raise MLInputError(
                "ml_task_id_required",
                _guidance_text("ml_pipeline_tools_require_the_claimed_task"),
                _guidance_text("use_task_id_from_claim_task"),
            )
        if not path or not y_column:
            raise MLInputError(
                "ml_input_required",
                _guidance_text("standalone_ml_requires_path_and_y_column"),
                _guidance_text("supply_both_fields_or_use_a"),
            )
        return str(path), y_column
    tag = (snapshot or {}).get("run_tag")
    if type(task_id) is not int or task_id <= 0 or not tag or not worker:
        raise MLInputError(
            "ml_task_identity_invalid",
            _guidance_text("a_run_positive_task_id_and_worker"),
            _guidance_text("use_the_exact_identity_of_the"),
        )
    task = await read_task(task_id, tag)
    if task is None:
        raise MLInputError(
            "ml_task_not_found",
            _guidance_text("task_was_not_found_in_this_pipeline"),
            _guidance_text("use_task_id_from_this_run"),
        )
    if task["task_type"] != "ml" or task["status"] != "in_progress" or task["claimed_by"] != worker:
        raise MLInputError(
            "ml_task_not_owned",
            _guidance_text("the_worker_does_not_hold_this_active"),
            _guidance_text("only_the_worker_holding_an_in"),
        )
    metadata = task.get("evaluation") or {}
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    if task["y_column"] != snapshot.get("y_column") or metadata.get("config_hash") != snapshot.get("config_hash"):
        raise MLInputError(
            "ml_task_contract_mismatch",
            _guidance_text("task_target_or_configuration_differs_from_this"),
            _guidance_text("restore_the_matching_run_configuration_do"),
        )
    if not task.get("subset_path"):
        raise MLInputError(
            "ml_task_handoff_missing",
            _guidance_text("the_claimed_task_has_no_saved_data"),
            _guidance_text("the_data_stage_must_publish_its"),
        )
    subset = Path(task["subset_path"]).resolve()
    try:
        subset.relative_to(Path(root).resolve())
    except ValueError:
        raise MLInputError(
            "ml_task_path_outside_root",
            _guidance_text("recorded_subset_is_outside_the_allowed_directory"),
            _guidance_text("restore_the_run_s_output_mount"),
        ) from None
    if not subset.is_file():
        raise MLInputError(
            "ml_subset_missing",
            _guidance_text("the_task_s_recorded_csv_file_is"),
            _guidance_text("restore_the_original_artifact_changing_the"),
        )
    if snapshot.get("data_allocation_policy"):
        sidecar = subset.with_suffix(".comparison.json")
        if not sidecar.is_file():
            raise MLInputError(
                "ml_handoff_missing",
                _guidance_text("the_csv_exists_but_its_data_allocation"),
                _guidance_text("restore_the_original_verified_handoff_do"),
            )
        handoff = json.loads(sidecar.read_text())
        allocation = handoff.get("data_allocation") or {}
        if (
            handoff.get("trial") != task["trial"]
            or allocation.get("task_id") != task_id
            or allocation.get("run_tag") != tag
            or allocation.get("trial") != task["trial"]
            or allocation != metadata.get("data_allocation")
        ):
            raise MLInputError(
                "ml_handoff_identity_mismatch",
                _guidance_text("data_receipt_does_not_match_the_claimed"),
                _guidance_text("restore_the_matching_receipt_another_task"),
            )
    # load_effective still verifies hashes and reconstructs the accepted split.
    return str(subset), task["y_column"]
