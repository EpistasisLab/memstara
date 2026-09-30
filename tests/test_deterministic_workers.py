"""Data/ML handoffs must not require a model, including failures and empty queues."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline.deterministic import run_worker


@pytest.mark.parametrize("stage", ["data", "ml"])
def test_empty_queue_does_not_compute(stage):
    invoke = AsyncMock(return_value={"task_id": None})
    result = asyncio.run(run_worker(stage, "run", f"{stage}#1", invoke=invoke,
                                    check_ownership=lambda: None))
    assert result == {"status": "idle"}
    invoke.assert_awaited_once_with("memstara-blackboard", "claim_task",
                                  {"task_type": stage, "run_tag": "run", "worker": f"{stage}#1"})


def test_missing_predictor_fails_without_training_or_guessing():
    invoke = AsyncMock(side_effect=[
        {"task_id": 12, "columns": ["missing", "LAB, result"], "y_column": "target"},
        {"path": "/unused.csv", "columns_used": ["LAB, result", "target"],
         "columns_missing": ["missing"]},
        {"ok": True, "status": "failed"},
    ])
    result = asyncio.run(run_worker("data", "run", "data#2", invoke=invoke,
                                    check_ownership=lambda: None))
    assert result["status"] == "failed"
    assert invoke.await_args_list[1].args[2]["columns"] == ["missing", "LAB, result"]
    submitted = invoke.await_args_list[-1].args[2]
    assert submitted["worker"] == "data#2" and submitted["task_id"] == 12
    assert "error" in submitted and "subset_path" not in submitted


def test_transport_failure_is_not_misreported_as_a_computation_failure():
    invoke = AsyncMock(side_effect=[{"task_id": 3, "subset_path": "x.csv", "y_column": "target"},
                                   RuntimeError("connection unavailable")])
    with pytest.raises(RuntimeError, match="connection unavailable"):
        asyncio.run(run_worker("ml", "run", "ml#1", invoke=invoke, check_ownership=lambda: None))
    assert invoke.await_count == 2


def test_measured_ml_failure_is_submitted_for_board_artifact_validation():
    invoke = AsyncMock(side_effect=[
        {"task_id": 3, "subset_path": "x.csv", "y_column": "target"},
        {"status": "failed", "error": "Target labels are missing"},
        {"ok": True, "status": "failed", "task_id": 3},
    ])
    result = asyncio.run(run_worker("ml", "run", "ml#1", invoke=invoke, check_ownership=lambda: None))
    assert result["status"] == "failed"
    invoke.assert_awaited_with("memstara-blackboard", "submit_result", {"task_id": 3, "worker": "ml#1"})


def test_lost_ownership_stops_before_submission():
    checks = 0

    def ownership():
        nonlocal checks
        checks += 1
        if checks == 3:
            raise RuntimeError("ownership lost")

    invoke = AsyncMock(side_effect=[{"task_id": 3, "subset_path": "x.csv", "y_column": "target"},
                                   {"status": "completed"}])
    with pytest.raises(RuntimeError, match="ownership lost"):
        asyncio.run(run_worker("ml", "run", "ml#1", invoke=invoke, check_ownership=ownership))
    assert invoke.await_count == 2


def test_synthetic_data_and_ml_reproduce_frozen_splits_and_predictions(tmp_path, monkeypatch):
    import numpy as np
    import pandas as pd
    from memstara.pipeline.snapshot import freeze
    from memstara.mcp_servers import data, ml

    rng = np.random.default_rng(8)
    cohort = tmp_path / "cohort.csv"
    pd.DataFrame({"LAB, result": rng.normal(size=100), "age": rng.normal(size=100),
                  "target": [0, 1] * 50}).to_csv(cohort, index=False)
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(cohort))
    monkeypatch.setenv("MEMSTARA_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", "")
    monkeypatch.setenv("MEMSTARA_OUTCOME_COLUMN", "")
    args = SimpleNamespace(run_tag="synthetic", question="", hypothesis_agents=1,
                           y_column="target", evaluation=json.dumps({"engine": "logistic_regression",
                           "seed": 17, "folds": 2}), trials=1, waves=1)
    config = freeze(args, tmp_path, {"ml": ["unavailable-legacy-skill"]})
    assert "ml" not in config["books"]
    assert not any(name.startswith(("board/data", "board/ml")) for name in config["prompts"])
    task = {"task_id": 9, "columns": ["LAB, result", "age"], "y_column": "target"}
    evaluations = []

    async def invoke(server, tool, arguments):
        if tool == "claim_task":
            return dict(task)
        if tool == "slice_columns":
            return json.loads(data.slice_columns(**arguments))
        if tool == "train_and_score":
            assert set(arguments) == {"path", "y_column"}
            result = json.loads(ml.train_and_score(**arguments))
            assert not result.get("error"), result
            evaluations.append(result)
            return result
        assert tool == "submit_result"
        assert arguments["worker"] in ("data#1", "ml#1")
        if "subset_path" in arguments:
            task.update(subset_path=arguments["subset_path"])
            from memstara.comparisons import write_context
            write_context(task["subset_path"], task, config)
        return {"ok": True, "status": "ready"}

    for stage in ("data", "ml", "ml"):
        asyncio.run(run_worker(stage, "synthetic", f"{stage}#1", invoke=invoke,
                                check_ownership=lambda: None))
    first, second = evaluations
    assert first["evaluation"]["replicates"] == second["evaluation"]["replicates"]
    assert first["evaluation"]["plan"] == second["evaluation"]["plan"]
    assert first["auc"] == second["auc"]
    assert first["config_hash"] == config["config_hash"]


def test_board_dispatch_records_zero_llm_calls(tmp_path, monkeypatch):
    pytest.importorskip("motoro")
    from memstara.pipeline import board, deterministic
    monkeypatch.setattr(board, "_EXECUTION_GATE", None)
    monkeypatch.setattr(board, "_TRACE_DIR", tmp_path / "trace")
    monkeypatch.setattr(board, "_CALLS", [])
    monkeypatch.setattr(board, "require_ownership", lambda: None)
    monkeypatch.setattr("memstara.evaluation.active_plan", lambda: {"computation_policy": {"version": "test"}})
    model = AsyncMock(side_effect=AssertionError("Data/ML must never call an LLM"))
    monkeypatch.setattr(board, "execute_run", model)
    monkeypatch.setattr(board, "create_run", model)
    monkeypatch.setattr(deterministic, "call_tool", AsyncMock(return_value={"task_id": None}))
    for stage in ("data", "ml"):
        asyncio.run(board.call_computation(stage, 1, registry=object(), run_tag="test"))
    model.assert_not_awaited()
    calls = json.loads((tmp_path / "calls_checkpoint.json").read_text())
    assert all(c["execution_kind"] == "deterministic" and c["run_id"] is None and
               c["llm_requests"] == 0 and c["status"] == "completed" for c in calls)
    assert all(c['tool_calls'][0]['response'] == {'task_id': None} for c in calls)
    from memstara.pipeline.io_audit import audit
    assert audit(tmp_path)['complete']
    journal = [json.loads(line) for line in (tmp_path / 'io/events.jsonl').read_text().splitlines()]
    assert len([r for r in journal if r['event'] == 'tool_output']) == 2
    assert all(r['payload'] == {'task_id': None} for r in journal if r['event'] == 'tool_output')
    for stage in ("data#1", "ml#1"):
        with pytest.raises(ValueError, match="deterministic workers"):
            asyncio.run(board.call_agent("unused", "unused", tools=[], registry=None, stage=stage))
    from memstara.pipeline.core import board_workers
    assert set(board_workers()) == {"hypothesis", "interpreter", "report"}


def test_historical_five_stage_schedule_keeps_original_flavors():
    from memstara.combinations import loop_flavors

    stages = ["hypothesis", "data", "ml", "interpreter", "report"]
    skills = {stage: [{"id": f"{stage}-{i}"} for i in range(2)] for stage in stages}
    plan = {"stages": stages, "skills": skills, "total_loops": 32, "combinations": 32}
    assert [a["id"] for a in loop_flavors(plan, 9)["agents"]] == [
        "hypothesis-0", "data-1", "ml-0", "interpreter-0", "report-0"]
