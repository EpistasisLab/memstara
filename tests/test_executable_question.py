"""Test the report completion gate and explicit feature mapping contract."""
import asyncio
import json

import pytest

from memstara.pipeline.executable_question import require_analysis
from memstara.pipeline.failures import PipelineExecutionFailure


@pytest.mark.parametrize("tasks", [[], [{"trial": 0, "status": "failed"}], [{"trial": 1, "status": "done"}],
                                   [{"trial": 0, "status": "ready"}], [{"trial": 0, "status": "done"}] * 2])
def test_incomplete_or_duplicate_analysis_blocks_explanation(tmp_path, tasks):
    with pytest.raises(PipelineExecutionFailure):
        require_analysis(tasks, [0], tmp_path, 1)
    assert json.loads((tmp_path / "pipeline_failure.json").read_text())["code"] == "analysis_required_before_report"


def test_completed_analysis_can_enter_explanation(tmp_path):
    require_analysis([{"trial": 0, "status": "done"}], [0], tmp_path, 1)
    assert not (tmp_path / "pipeline_failure.json").exists()


def test_full_catalog_lookup_includes_columns_omitted_from_preview(monkeypatch):
    from memstara.mcp_servers.blackboard import lookup_predictor_catalog
    features = [{"column": f"CAT__OTHER__{i}", "meaning": "other"} for i in range(100)]
    features += [{"column": "CURRENT_AGE", "meaning": "age in years"}, {"column": "Y", "meaning": "outcome"}]
    monkeypatch.setattr("memstara.evaluation.active_plan", lambda: {
        "question_feasibility_policy": "explicit_columns_v1", "y_column": "Y", "feature_context": {"features": features}})
    value = json.loads(asyncio.run(lookup_predictor_catalog(["age"])))
    assert value["matches"] == [{"column": "CURRENT_AGE", "meaning": "age in years"}]
    assert json.loads(asyncio.run(lookup_predictor_catalog(["housing", "homeless", "Z59"]))) ["total"] == 0
    page = json.loads(asyncio.run(lookup_predictor_catalog([], offset=100)))
    assert page["total"] == 101 and len(page["matches"]) == 1 and page["next_offset"] is None


def test_new_question_requires_explicit_mapping_even_when_similarity_returns_candidates():
    from memstara.pipeline.question_contract import make_contract
    plan = {"y_column": "Y", "question_feasibility_policy": "explicit_columns_v1",
            "feature_context": {"features": [{"column": "CURRENT_AGE"}]}}
    item = {"predictor_concepts": ["Age"], "rationale": "Knowledge-supported age association", "source_ids": ["paper"]}
    with pytest.raises(ValueError, match="proposed_mapping"):
        make_contract(item, plan)
    item["proposed_mapping"] = [{"concept": "Age", "column": "CURRENT_AGE", "source_id": "paper", "rationale": "Direct age measurement"}]
    assert make_contract(item, plan)["proposed_mapping"] == item["proposed_mapping"]
    item["proposed_mapping"][0]["column"] = "HOUSING"
    with pytest.raises(ValueError, match="unavailable"):
        make_contract(item, plan)
