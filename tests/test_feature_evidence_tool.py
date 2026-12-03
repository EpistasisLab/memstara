# This test imports local code from ../src/memstara/report_inputs.py and
# ../src/memstara/mcp_servers/blackboard.py.
# Cases include "report can read only its saved feature mapping".
import asyncio
import json
from unittest.mock import AsyncMock


from memstara.mcp_servers.blackboard import get_feature_evidence
from memstara.report_inputs import execute


def test_report_can_read_only_its_saved_feature_mapping(tmp_path, monkeypatch):
    plan = {"pipeline_id": "pipeline", "run_tag": "run"}
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    citation = {"status": "predicted", "path_id": "line-11", "row": {"consensus": "0.00104"}}
    row = {
        "trial": 0, "result_id": 7, "task_id": 8, "run_tag": "run", "y_column": "outcome",
        "columns": ["selected"], "columns_used": ["selected", "outcome"], "evaluation": {
            "feature_mapping": [
                {"column": "selected", "concept": "one", "similarity_score": .93,
                 "concept_origin": {"evidence_unit": "predicted_edge", "path_citations": [citation]}},
                {"column": "selected", "concept": "two", "concept_origin": {"evidence_unit": "literature_passage"}},
                {"column": "unselected", "concept": "three"},
            ]
        }
    }
    tool = {"server": "memstara-blackboard", "tool_name": "get_feature_evidence"}
    invoke = AsyncMock(return_value=("report", {"status": "completed"}))
    read = AsyncMock(return_value={"results": [row]})
    async def report():
        await execute(plan, 1, tmp_path, ("agent",), {"registry": None, "tools": [tool, "read_results"]}, invoke, read)
        return json.loads(invoke.call_args.args[1])
    ref = asyncio.run(report())["feature_evidence_reference"]
    assert invoke.call_args.kwargs["tools"] == [tool]
    groups = json.loads(get_feature_evidence(ref))["features"]
    assert list(groups) == ["selected"]
    first, second = groups["selected"]
    assert first["match_similarity"] == .93 and first["path_citations"] == [citation]
    assert second["path_citations"] == []
    assert json.loads(get_feature_evidence(ref, "selected"))["features"] == groups
    for invalid in ("unselected", "outcome"):
        assert "error" in json.loads(get_feature_evidence(ref, invalid))
    config.write_text(json.dumps({**plan, "run_tag": "other"}))
    assert "error" in json.loads(get_feature_evidence(ref))
    plan["knowledge_policy"] = {"mode": "no_okf"}
    assert "feature_evidence_reference" not in asyncio.run(report())
    assert invoke.call_args.kwargs["tools"] == []
