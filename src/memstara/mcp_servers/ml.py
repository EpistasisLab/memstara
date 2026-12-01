"""MCP model evaluation with run-scoped policy and concurrent native ML jobs.

The synchronous function is also used by offline callers. The registered asynchronous
wrapper keeps the MCP event loop available while scikit-learn/XGBoost perform the fit.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from memstara.mcp_servers.debug_hook import quiet_child, wait_for_debugger
from memstara.paths import DEFAULT_OUTPUT_DIR

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("ml_agent/instructions/ml")

quiet_child()
wait_for_debugger("memstara-ml")
mcp = FastMCP("memstara-ml")
_DEFAULT_ENGINE = "xgboost"


@mcp.tool(name="list_models", description=_guidance_text("list_models"))
async def list_models() -> str:
    return json.dumps(
        [
            {"id": "xgboost", "label": "XGBoost", "library": "xgboost", "explainability": "TreeSHAP"},
            {
                "id": "random_forest",
                "label": "Random forest",
                "library": "scikit-learn",
                "explainability": "permutation importance",
            },
            {
                "id": "logistic_regression",
                "label": "Logistic regression",
                "library": "scikit-learn",
                "explainability": "permutation importance",
            },
        ]
    )


def _output_dir() -> Path:
    return Path(os.environ.get("MEMSTARA_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR).resolve()


def _make_model(engine: str, seed: int):
    from memstara.evaluation import model_for

    return model_for(engine, seed)


@mcp.tool(description=_guidance_text("get_ml_configuration"))
async def get_ml_configuration(path: str = "", y_column: str = "", task_id: int | None = None, worker: str = "") -> str:
    from memstara.evaluation import active_plan
    from memstara.data_allocation import load_effective
    from memstara.ml_configuration import context, enabled, for_dataset
    from memstara.ml_task_inputs import resolve, MLInputError

    try:
        snapshot = active_plan()
        path, y_column = await resolve(path, y_column, task_id, worker, snapshot, _output_dir())
        p = Path(path).resolve()
        p.relative_to(_output_dir())
        if snapshot is None or not enabled(snapshot):
            return json.dumps({"required": False, "instruction": _guidance_text("use_the_frozen_single_model_run")})
        if snapshot["y_column"] != y_column:
            raise ValueError(_guidance_text("target_differs_from_the_run_target"))
        plan, _ = load_effective(p, snapshot, snapshot["evaluation"])
        settings = context(for_dataset(snapshot, p), plan)
        handoff = json.loads(p.with_suffix(".comparison.json").read_text()) if snapshot.get("hybrid_policy") else {}
        if handoff.get("hybrid"):
            settings["hybrid_evaluation"] = {
                "minimum_training_cv_folds": 2,
                "instruction": _guidance_text("use_at_least_two_folds_baseline"),
            }
        return json.dumps(settings)
    except MLInputError as exc:
        return json.dumps(exc.response())
    except Exception as exc:
        return json.dumps({"error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__})


def train_and_score(
    path: str,
    y_column: str,
    test_size: float = 0.25,
    seed: int = 42,
    engine: str = "",
    folds: int = 0,
    replicates: int = 1,
    search_trials: int = 1,
    ml_plan: dict | None = None,
) -> str:
    """Evaluate with the frozen run policy, or explicit options for standalone calls.

    Frozen UI/CLI run settings take precedence over agent-provided options. CV and
    candidate selection use training folds; the hold-out is reserved for evaluation.
    """
    from memstara.evaluation import DataQualityError, active_plan, score, validate
    from memstara.ml_task_inputs import MLInputError
    import hashlib
    import tempfile

    try:
        p = Path(path).resolve()
        try:
            p.relative_to(_output_dir())
        except ValueError:
            return json.dumps({"error": _guidance_text("path_is_outside_the_allowed_directory")})
        snapshot = active_plan()
        if snapshot and y_column != snapshot["y_column"]:
            raise ValueError(_guidance_text("target_differs_from_the_run_s_fixed"))
        plan = (
            snapshot["evaluation"]
            if snapshot
            else {
                "engine": engine or os.environ.get("MEMSTARA_ML_ENGINE", "").strip() or _DEFAULT_ENGINE,
                "seed": seed,
                "test_size": test_size,
                "folds": folds,
                "replicates": replicates,
                "search_trials": search_trials,
            }
        )
        plan = validate(plan)
        from memstara.data_allocation import load_effective

        plan, allocation = load_effective(p, snapshot, plan)
        from memstara.ml_configuration import enabled, resolve as resolve_ml, for_dataset

        plan_resolution = None
        if enabled(snapshot):
            snapshot = for_dataset(snapshot, p)
            from memstara.pipeline.paused_recovery import saved_fit

            stopped_fit = saved_fit(p, snapshot)
            if stopped_fit:
                ml_plan = stopped_fit["proposal"]
            # Proposal errors are repairable and cannot start training or freeze a plan.
            ml_plan, plan_resolution = resolve_ml(ml_plan, snapshot, plan)
            if snapshot.get("ml_overrides"):
                snapshot = {**snapshot, "_ml_plan_resolution": plan_resolution}
        elif ml_plan is not None:
            raise ValueError(_guidance_text("this_frozen_run_does_not_support_agent"))
        try:
            if enabled(snapshot):
                from memstara.paired_ml import execute

                result = execute(p, y_column, plan, snapshot, ml_plan)
                if result.get("retryable"):
                    return json.dumps(result)
            elif (snapshot or {}).get("comparison_policy"):
                from memstara.comparisons import score_comparisons

                result = score_comparisons(p, y_column, plan, snapshot)
            else:
                result = score(p, y_column, plan)
        except Exception as exc:
            if enabled(snapshot) and isinstance(exc, ValueError):
                raise
            # Never send data values embedded in library exception messages to an LLM.
            detail = str(exc) if isinstance(exc, DataQualityError) else f"Evaluation failed ({type(exc).__name__})"
            result = {
                "status": "failed",
                "error": detail,
                "evaluation": {"dataset_sha256": hashlib.sha256(p.read_bytes()).hexdigest()},
            }

        if allocation:
            result["data_allocation"] = allocation
        if plan_resolution:
            result["ml_plan_resolution"] = plan_resolution
        result["config_hash"] = snapshot.get("config_hash") if snapshot else None
        result["y_column"] = y_column
        destination = p.with_suffix(".evaluation.json")
        with tempfile.NamedTemporaryFile(mode="w", dir=p.parent, suffix=".json", delete=False) as f:
            json.dump(result, f, allow_nan=False)
            temporary = Path(f.name)
        temporary.replace(destination)
        return json.dumps(result)
    except MLInputError as exc:
        return json.dumps(exc.response())
    except Exception as e:
        return json.dumps({"error": f"{type(e).__name__}: {e}"})


@mcp.tool(name="train_and_score", description=_guidance_text("train_and_score_async"))
async def train_and_score_async(
    path: str = "",
    y_column: str = "",
    test_size: float = 0.25,
    seed: int = 42,
    engine: str = "",
    folds: int = 0,
    replicates: int = 1,
    search_trials: int = 1,
    ml_plan: dict | None = None,
    task_id: int | None = None,
    worker: str = "",
) -> str:
    import asyncio
    from memstara.evaluation import active_plan
    from memstara.ml_task_inputs import resolve, MLInputError

    try:
        path, y_column = await resolve(path, y_column, task_id, worker, active_plan(), _output_dir())
    except MLInputError as exc:
        return json.dumps(exc.response())
    except Exception as exc:
        return json.dumps(
            {
                "error": _guidance_text("task_input_lookup_failed").format(error_type=type(exc).__name__),
                "code": "ml_task_lookup_failed",
            }
        )
    return await asyncio.to_thread(
        train_and_score,
        path,
        y_column,
        test_size,
        seed,
        engine,
        folds,
        replicates,
        search_trials,
        ml_plan,
    )


if __name__ == "__main__":
    mcp.run()
