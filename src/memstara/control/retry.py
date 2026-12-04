# To trace how this module is used, follow its import in workspace.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_selective_retry.py and
# ../../../tests/test_failed_loop_retry.py.
"""Prepare a new attempt from the failed ordinal, never rewrite old evidence."""

import copy
import json
from pathlib import Path
from typing import Any


# A retry needs the original run identity as well as the requested changes. Keep the link to the
# earlier execution when tracing a recovered replicate.
# For a worked input to configuration_for_retry(), see
# test_retry_preserves_frozen_explanation_length in ../../../tests/test_failed_loop_retry.py.
def configuration_for_retry(record, configuration, pipeline_id, *, incomplete=False, updated_skills=False, updated_data_skills=False, updated_feature_selection=False, graph_recovery=False, source_extraction=False):
    if updated_data_skills and (not incomplete or updated_skills):
        raise ValueError("Updated data skills require a selective data-only retry")
    root = Path(record["run_dir"])
    try:
        saved, frozen, outcomes = [
            json.loads((root / name).read_text())
            for name in ("resume_arguments.json", "config.json", "iteration_outcomes.json")
        ]
        if not (root / "pipeline_status.json").exists() and (root / "pause.request").exists():
            # A stopped durable-pause attempt keeps its checkpoint open. The
            # workspace has already verified that its driver is no longer live.
            progress = json.loads((root / "progress.json").read_text())
            if progress.get("exploration", {}).get("outcome") != "interrupted":
                raise ValueError("The paused execution has not stopped")
            failure = {"status": "interrupted"}
        else:
            failure = json.loads((root / "pipeline_status.json").read_text())
    except (OSError, ValueError) as exc:
        raise ValueError("Retry source records are unavailable or invalid") from exc
    if not all(isinstance(value, dict) for value in (failure, saved, frozen, outcomes)):
        raise ValueError("Retry source records are invalid")
    if saved.get("proposal_only"):
        raise ValueError("Proposal-only executions require a new execution")
    tag = record["run_tag"]
    if saved.get("pipeline_id") != pipeline_id or saved.get("run_tag") != tag:
        raise ValueError("Retry source does not belong to this pipeline")
    end = saved.get("waves")
    selection = None
    if incomplete:
        if (failure.get("status") not in ("failed", "interrupted", "cancelled", "incomplete", "completed_with_skips")
                and not (updated_feature_selection and failure.get("status") == "completed")):
            raise ValueError("No unfinished execution is available for selective retry")
        if not frozen.get("combination_plan") or frozen["combination_plan"]["total_loops"] != end:
            raise ValueError("Selective retry requires the original complete combination schedule")
        from memstara.pipeline.retry_selection import pending_loops

        selection = pending_loops(outcomes, end, saved)
        if updated_feature_selection:
            from memstara.pipeline.exploration import report_block_reason
            selection = [i for i in selection if report_block_reason(
                outcomes.get(str(i), {}), i, saved.get("trials", 1)
            ) == "no_features_selected"]
            if not selection:
                raise ValueError("No recorded empty feature selection is available for retry")
        loop = selection[0]
    else:
        loop = failure.get("loop")
        interrupted = failure.get("status") == "interrupted"
        if interrupted:
            candidates = [
                int(key) for key, value in outcomes.items() if key.isdigit() and value.get("outcome") == "interrupted"
            ]
            if len(candidates) != 1:
                raise ValueError("A unique interrupted Loop is required for retry")
            loop = candidates[0]
        start = saved.get("start_loop", 1)
        end = saved.get("waves")
        if (
            failure.get("status") not in ("failed", "interrupted")
            or type(loop) is not int
            or type(end) is not int
            or type(start) is not int
            or not 1 <= start <= loop <= end
        ):
            raise ValueError("No failed Loop is available for retry")
        if any(outcomes.get(str(i), {}).get("outcome") != "completed" for i in range(start, loop)):
            raise ValueError("Earlier unfinished Loops require review before retry")
        if outcomes.get(str(loop), {}).get("outcome") != ("interrupted" if interrupted else "blocked"):
            raise ValueError("The failed Loop outcome is not confirmed")
    if configuration.get("research_input_id", "") != saved.get("research_input_id", ""):
        raise ValueError("Research source changed; use a separate new execution")
    result = copy.deepcopy(configuration)
    result["model_connection_id"] = saved.get("model_connection_id", "")
    # Preserve original experimental settings; new attempt gets new artifacts and
    # a separate attempt identity, not a pretend continuation of trained models.
    for key in tuple(result):
        if key in saved:
            result[key] = copy.deepcopy(saved[key])
    if "explanation_words" in frozen:
        result["explanation_words"] = frozen["explanation_words"]
    # CLI snapshots encode structured flags as JSON strings; restore HTTP types.
    defaults: dict[str, Any] = {
        "evaluation": {},
        "ml_overrides": {},
        "controlled_comparison": {},
        "baseline_columns": [],
        "stage_models": {},
    }
    for key, default in defaults.items():
        value = result.get(key, default)
        if isinstance(value, str):
            try:
                result[key] = json.loads(value) if value.strip() else copy.deepcopy(default)
            except ValueError as exc:
                raise ValueError(f"Invalid saved {key} for retry") from exc
    result.update(waves=end, continuous=False, _retry_from_loop=loop, _retry_source_run=tag)
    if selection is not None:
        result["_retry_loops"] = selection
    result["_retry_experiment_policy"] = {
        key: copy.deepcopy(frozen[key])
        for key in ("experiment_policy", "hypothesis_policy", "dataset_sha256", "y_column")
        if key in frozen
    }
    if graph_recovery:
        from memstara.pipeline.source_discovery import GRAPH_COMPARISON

        policy = result["_retry_experiment_policy"].get("hypothesis_policy", {})
        if not incomplete or policy.get("existing_graph_review") != GRAPH_COMPARISON:
            raise ValueError("Graph recovery requires an incomplete schedule with existing graph comparison")
        policy["recover_graph_alternative"] = True
        if source_extraction:
            from memstara.pipeline.source_extraction import VERSION

            policy["source_candidate_extraction"] = VERSION
    if updated_feature_selection:
        from memstara.pipeline.prompts import load_prompt
        from memstara.pipeline.experiment_policy import final_selection_record

        selection = final_selection_record(result["_retry_experiment_policy"].get("hypothesis_policy", {}))
        if not isinstance(selection, dict) or selection.get("version") != "hypothesis_agent_v1":
            raise ValueError("This execution has no compatible final feature selection")
        selection["prompt"] = load_prompt("board/final_feature_selection")["system_prompt"]
    plan = frozen.get("combination_plan")
    if plan:
        from memstara.combinations import validate_plan

        if updated_skills or updated_data_skills:
            stage = "data" if updated_data_skills else "hypothesis"
            plan, changes = update_retry_skills(plan, loop, stage)
            result["_retry_skill_updates"] = changes
        result["_retry_combination_plan"] = validate_plan(plan)
        result["combination_skills"] = {
            stage: [entry["id"] for entry in entries] for stage, entries in plan["skills"].items()
        }
    elif updated_skills:
        raise ValueError("Updated-skill retry requires an original combination schedule")
    from memstara.seed_schedule import VERSION as seed_version

    if frozen.get("seed_policy") == seed_version and not frozen.get("seed_schedule"):
        raise ValueError("Original seed schedule is missing; restore it before retry")
    from memstara.pipeline.manual_split import POLICY
    if frozen.get("data_execution_policy") == POLICY:
        result["_retry_manual_split_backend"] = True
    if frozen.get("seed_schedule"):
        result["_retry_seed_schedule"] = {
            key: copy.deepcopy(frozen[key]) for key in ("seed_schedule", "dataset_sha256", "y_column")
        }
    return result


def update_retry_skills(plan, first_loop, allowed_stage):
    """Update one stage in a separate retry attempt and retain both version records."""
    from memstara.combinations import loop_flavors, validate_plan
    from memstara.control.catalog import resolve

    revised = copy.deepcopy(plan)
    changes = []
    for stage, entries in revised["skills"].items():
        for index, old in enumerate(entries):
            current = resolve(old["id"])
            if not current or current.get("stage") != stage:
                raise ValueError("A recorded skill is unavailable")
            new = {key: current[key] for key in ("id", "title", "hash")}
            if old == new:
                continue
            if stage != allowed_stage or old["id"] != new["id"]:
                raise ValueError(f"Only pending {allowed_stage} skill versions may change")
            if stage == "hypothesis" and any(
                agent["stage"] == stage and agent["id"] == old["id"]
                for loop in range(1, first_loop)
                for agent in loop_flavors(plan, loop)["agents"]
            ):
                raise ValueError("This skill was scheduled before the retry boundary; use a new experiment")
            entries[index] = new
            changes.append({"stage": stage, "id": old["id"], "before": old, "after": new})
    if not changes:
        raise ValueError(f"No pending {allowed_stage} skill version changed; use ordinary retry")
    return validate_plan(revised), changes
