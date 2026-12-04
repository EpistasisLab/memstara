# This test imports local code from ../src/memstara/mcp_servers/blackboard.py and
# ../src/memstara/pipeline/stage_contracts.py.
# Cases include "deduplicates concepts and separates coverage from prediction use" and "metric is
# not an agent tool".
import asyncio

from memstara.knowledge_sources.okf.link_prediction_concept_ratio import get_link_prediction_concept_ratio
from memstara.mcp_servers.blackboard import mcp
from memstara.pipeline.stage_contracts import STAGES


def measure(features):
    return get_link_prediction_concept_ratio(dict(run_tag="demo", trial=0, result_id=1, task_id=2, features=features))


def test_deduplicates_concepts_and_separates_coverage_from_prediction_use():
    cite = {"source_id": "addiction-kb/predictions/edge", "status": "predicted", "path_id": "line-4",
            "validation": "source_validated_declared_use", "row": {"consensus": "0.12"}}
    predicted = {"concept_id": 1, "concept": "alpha", "path_citations": [cite]}
    observed = {"concept_id": 2, "concept": "beta", "source_id": "paper/test",
                "evidence_quote": "quoted passage", "evidence_unit": "literature_passage"}
    mixed = {**observed, "concept_id": 3, "path_citations": [cite]}
    unknown = {"concept": "unknown", "path_citations": [{**cite, "validation": None}]}
    report = measure({"one": [predicted, mixed], "two": [predicted, observed, unknown], "three": []})
    assert report["link_prediction_concept_ratio"]["numerator"] == 2
    assert report["link_prediction_concept_ratio"]["denominator"] == 3
    assert report["evidence_coverage"]["percent"] == 75
    assert [c["category"] for c in report["concepts"]] == [
        "link_prediction_only", "mixed", "existing_only", "unconfirmed",
    ]
    assert report["concepts"][0]["path_citations"] == [cite]
    assert report["features_without_identified_concept"] == ["three"]


def test_unknown_is_distinct_from_zero_prediction_use():
    assert measure({})["evidence_coverage"]["percent"] is None
    only = measure({"x": [{"concept": "x", "source_id": "addiction-kb/predictions/doc"}]})
    assert only["link_prediction_concept_ratio"]["percent"] is None
    assert only["evidence_coverage"]["percent"] == 0
    known = measure({"x": [{"concept": "x", "source_id": "paper", "evidence_unit": "literature_passage",
                             "evidence_quote": "passage"}]})
    assert known["link_prediction_concept_ratio"]["percent"] == 0


def test_metric_is_not_an_agent_tool():
    name = get_link_prediction_concept_ratio.__name__
    assert all(name not in stage.tools for stage in STAGES)
    assert name not in {tool.name for tool in asyncio.run(mcp.list_tools())}
