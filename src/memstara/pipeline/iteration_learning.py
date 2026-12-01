"""Frozen, run-local experimental feedback for iterative discovery."""

import json
import os
from pathlib import Path

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")

VERSION = "iterative_discovery_v1"


def enabled(plan):
    from memstara.pipeline.experiment_policy import enabled as independent_replicates

    if independent_replicates(plan):
        return False
    return (plan or {}).get("hypothesis_policy", {}).get("version") == VERSION


def feedback_path(wave):
    config = os.environ.get("MEMSTARA_RUN_CONFIG")
    if not config:
        raise ValueError("Iteration learning requires a frozen run configuration")
    return Path(config).parent / f"iteration_feedback_{wave}.json"


def summarize(tasks, plan, wave):
    """Only prior terminal tasks from this run; never other pipelines or future work."""
    prior = [
        t
        for t in tasks
        if t.get("run_tag") == plan["run_tag"]
        and t.get("status") in ("done", "failed")
        and 0 <= t.get("trial", -1) < wave * plan["trials"]
    ]
    entries = []
    for t in sorted(prior, key=lambda t: (t["trial"], t["task_id"]))[-12:]:
        evaluation = t.get("evaluation") or {}
        if isinstance(evaluation, str):
            evaluation = json.loads(evaluation)
        entries.append(
            {
                "task_id": t["task_id"],
                "question_id": t.get("question_id"),
                "source_ids": (evaluation.get("question_contract") or {}).get("source_ids", []),
                "iteration": t["trial"] // plan["trials"] + 1,
                "status": t["status"],
                "question": t.get("perspective", ""),
                "hypothesis": t.get("hypothesis", ""),
                "features": [c for c in (t.get("columns_used") or t.get("columns") or []) if c != plan.get("y_column")],
                "comparison": comparison_feedback(evaluation.get("comparison")),
                "auc": t.get("auc") if t["status"] == "done" else None,
                "feature_importance": t.get("feature_importance") if t["status"] == "done" else {},
                "interpretation": str(t.get("interpretation") or "")[:6000],
                "error": str(t.get("error") or "")[:1000],
                "operating_point": evaluation.get("explanation", {}).get("operating_point"),
                "warnings": evaluation.get("data_quality", {}).get("warnings", []),
            }
        )
    return {
        "run_tag": plan["run_tag"],
        "wave": wave,
        "config_hash": plan["config_hash"],
        "evidence": entries,
        "validation_status": "exploratory_feedback_not_independent_validation",
    }


def save_feedback(context):
    path = feedback_path(context["wave"])
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, suffix=".tmp", delete=False) as stream:
        json.dump(context, stream, allow_nan=False)
        temporary = Path(stream.name)
    temporary.replace(path)


def read_feedback(plan, wave):
    from memstara.pipeline.experiment_policy import enabled as independent_replicates

    if independent_replicates(plan):
        raise ValueError("Prior replicate outcomes are unavailable under the independent experiment policy")
    try:
        context = json.loads(feedback_path(wave).read_text())
    except (OSError, ValueError) as exc:
        raise ValueError("Frozen feedback is unavailable for this iteration") from exc
    if (context.get("run_tag"), context.get("wave"), context.get("config_hash")) != (
        plan["run_tag"],
        wave,
        plan["config_hash"],
    ):
        raise ValueError("Feedback belongs to a different run, iteration or configuration")
    return context


def instructions(context):
    return (
        ("\n" + _guidance_text("iterative_discovery_use_the_following_frozen") + "\n")
        + ("\n" + _guidance_text("allowed_parent_task_ids_not_question") + " ")
        + json.dumps([entry["task_id"] for entry in context["evidence"]])
        + "\n"
        + json.dumps(context, ensure_ascii=False)
    )


def comparison_feedback(comparison):
    """Compact aggregates only: do not send repeated model parameters in feedback."""
    if not comparison:
        return None
    return {
        **{
            k: comparison.get(k)
            for k in (
                "status",
                "baseline_configured",
                "baseline_columns",
                "scope",
                "timing_status",
                "interpretation_limit",
            )
        },
        "variants": [
            {
                k: v[k]
                for k in (
                    "id",
                    "label",
                    "status",
                    "features",
                    "removed_features",
                    "auc",
                    "delta_from_full",
                    "delta_from_baseline",
                    "reason",
                )
                if k in v
            }
            for v in comparison.get("variants", [])
        ],
    }
