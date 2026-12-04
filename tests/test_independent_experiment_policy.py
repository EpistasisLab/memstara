# This test imports local code from ../src/memstara/evaluation.py and
# ../src/memstara/mcp_servers/blackboard.py.
# Cases include "same policy for single and combination launches" and "model selected graph
# alternative keeps its actor".
# Some cases replace evaluation.active_plan with test doubles; follow those substitutions when
# interpreting the assertions.
"""No prior outcome channel for new experiments; old snapshots retain their meaning."""
import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from memstara.pipeline import experiment_policy as policy, iteration_learning as learning
from memstara.pipeline.combination_questions import enabled as independent_questions
from memstara.pipeline.question_contract import make_contract
from memstara.pipeline.scientific_policy import check_primary_tools


def state():
    return {'mode': 'pipeline', 'dataset_sha256': 'input-hash', 'y_column': 'outcome',
            'hypothesis_policy': {'version': learning.VERSION, 'question_contract': 'fixed_target_v1'}}


@pytest.mark.parametrize('plan', [None, {'execution_order': 'all_pipelines_first'},
                                {'execution_order': 'pipeline_replicates_first'}])
def test_same_policy_for_single_and_combination_launches(plan):
    value = {**state(), 'combination_plan': plan}
    policy.freeze(value, SimpleNamespace())
    assert policy.enabled(value) and independent_questions(value)
    assert not learning.enabled(value)
    assert not value['hypothesis_policy']['prior_ml_feedback']
    with pytest.raises(ValueError, match='Prior replicate outcomes'):
        learning.read_feedback(value, 1)


@pytest.mark.parametrize('flag', ['continuous', 'no_curator'])
def test_conflicting_new_options_fail_before_agents(flag):
    with pytest.raises(ValueError):
        policy.freeze(state(), SimpleNamespace(**{flag: True}))


@pytest.mark.parametrize('resumed', [True, False])
def test_historical_feedback_policy_preserved_on_resume_and_retry(resumed):
    original = state()
    original['hypothesis_policy']['prior_ml_feedback'] = True
    before = copy.deepcopy(original)
    value = state()
    args = SimpleNamespace(retry_source_run='old', retry_experiment_policy=json.dumps(original))
    policy.freeze(value, args, previous=original if resumed else None)
    assert learning.enabled(value) and not policy.enabled(value)
    assert original == before and value['hypothesis_policy'] == original['hypothesis_policy']


def test_retry_cannot_silently_change_policy_or_inputs():
    with pytest.raises(ValueError, match='original experiment policy'):
        policy.freeze(state(), SimpleNamespace(retry_source_run='old'))
    original = {**state(), 'dataset_sha256': 'different'}
    with pytest.raises(ValueError, match='different inputs'):
        policy.freeze(state(), SimpleNamespace(retry_source_run='old',
                                               retry_experiment_policy=json.dumps(original)))


def test_independent_contract_rejects_lineage_and_feedback_tools():
    value = state()
    policy.freeze(value, SimpleNamespace())
    item = {'predictor_concepts': ['age'], 'source_ids': ['source'], 'source_tags': ['cardiac'],
            'rationale': 'The supplied source describes the measured predictor.', 'parent_task_ids': [7]}
    with pytest.raises(ValueError, match='prior task outcomes'):
        make_contract(item, value)
    for stage in ['question0-1', 'hypothesis0']:
        with pytest.raises(ValueError, match='tool boundary'):
            check_primary_tools(stage, [{'tool_name': 'read_board'}])


def test_catalog_never_reads_historical_questions_or_scores(monkeypatch):
    from memstara import evaluation
    from memstara.mcp_servers import blackboard
    value = state()
    policy.freeze(value, SimpleNamespace())
    monkeypatch.setattr(evaluation, 'active_plan', lambda: value)
    def forbidden(*args, **kwargs):
        raise AssertionError('No historical rows may reach primary generation')
    monkeypatch.setattr(blackboard.asyncpg, 'connect', forbidden)
    result = json.loads(asyncio.run(blackboard.read_question_catalog()))
    assert result['questions'] == [] and result['duplicate_scope'] == 'current_replicate'


def test_discovery_runs_with_first_draw_and_stays_available_alongside_source_tools():
    from memstara.knowledge_sources.okf import okf_exploration as exploration, source_discovery as discovery

    plan = {**state(), "knowledge_hashes": {"addiction-kb/predictions/edges/example.md": "digest"}}
    policy.freeze(plan, SimpleNamespace())
    plan.update(_discovery_group="all", _draw_number=0, _read_items=[])
    calls = []

    async def read(name, args):
        calls.append((name, args))
        if name == "okf_read_random":
            return {"packet_id": "original", "documents": []}
        return {"candidates": [{"selection_basis": "exploratory_no_term_overlap"}]}

    run = {"pipeline_number": 2, "replicate": 1}
    draw = asyncio.run(exploration.dispatch(None, run, plan, 1, "okf_read_random", {}, read))
    assert [name for name, _ in calls] == ["okf_read_random", discovery.DISCOVER_LEADS]
    assert draw["packet_id"] == "original" and draw["prediction_leads"]["candidates"]
    plan["_draw_number"] = 1
    names = {tool["function"]["name"] for tool in exploration.exploration_tools(plan)}
    assert names >= {*discovery.SEARCH.values(), *discovery.READ.values(), discovery.DISCOVER_LEADS}
    asyncio.run(exploration.dispatch(None, run, plan, 1, discovery.DISCOVER_LEADS,
                                     {"focus": "seed from literature", "offset": 8}, read))
    assert calls[-1][1] == {"origin_wave": 1, "focus": "seed from literature", "offset": 8}
    plan["no_knowledge_condition"] = True
    assert asyncio.run(exploration.dispatch(None, run, plan, 1, discovery.DISCOVER_LEADS, {}, read))["error"]


def test_recommended_row_requires_a_matching_read_and_an_explicit_decision():
    from memstara.knowledge_sources.okf import okf_exploration as exploration, source_discovery as discovery

    plan = {**state(), "knowledge_hashes": {"addiction-kb/predictions/edges/example.md": "digest"}}
    policy.freeze(plan, SimpleNamespace())
    assert plan["hypothesis_policy"]["prediction_lead_review"] == "selected_row_v1"
    rows = [{"source_id": "a", "path_id": "line-3"}, {"source_id": "b", "path_id": "line-7"}]
    plan.update(_discovery_group="all", _draw_number=1, _lead_review={"status": "choose_row", "rows": rows})
    assert [t["function"]["name"] for t in exploration.exploration_tools(plan)] == ["okf_read_predicted_edge"]
    async def read(name, args):
        return {"source": args["source_id"]}
    async def call(name, args):
        return await exploration.dispatch(None, {}, plan, 0, name, args, read)
    assert asyncio.run(call("okf_read_predicted_edge", {**rows[0], "path_id": "line-7"}))["error"]
    assert asyncio.run(call("okf_read_predicted_edge", rows[0])) == {"source": "a"}
    plan["_lead_review"].update(status="opened", packet_id="packet-a", **rows[0])
    plan["_review_rows"] = {"packet-a": rows[0]}
    plan["_registration_gaps"] = [{"collection": "literature"}]
    assert discovery.SEARCH["literature"] in {t["function"]["name"] for t in exploration.exploration_tools(plan)}
    plan["_registration_gaps"] = []
    tools = exploration.exploration_tools(plan)
    assert {t["function"]["name"] for t in tools} == {"register_concepts", "record_unused_row"}
    assert asyncio.run(call("register_concepts", {"proposals": [{"packet_id": "paper"}]}))["error"]
    assert asyncio.run(call("record_unused_row", {"packet_id": "packet-a", "reason": "Duplicate exposure",
                                                  "reason_code": "already_registered"}))["unused_reason"]
    plan["_lead_review"]["status"] = "unused"
    assert discovery.SEARCH["literature"] in {t["function"]["name"] for t in exploration.exploration_tools(plan)}
    assert exploration.TEXT == {"type": "string"}


def test_pending_decision_packet_is_delivered_without_marking_a_new_read():
    from contextlib import nullcontext
    from unittest.mock import AsyncMock, Mock
    from memstara.knowledge_sources.okf import okf_exploration as exploration

    review = {"status": "opened", "packet_id": "earlier-packet"}
    plan = {"hypothesis_policy": {"prediction_lead_review": "selected_row_v1"},
            "_lead_review": review, "_review_rows": {"earlier-packet": {}}}
    call = {"id": "read-2", "function": {"name": "okf_read_predicted_edge", "arguments": "{}"}}
    state = {"messages": [], "pending": [call], "prediction_lead_review": review,
             "source_followup": {}, "draw_number": 1, "read_items": ["first-row"]}
    conn = Mock(transaction=nullcontext, execute=AsyncMock())
    reader = AsyncMock()
    from functools import partial
    from memstara.pipeline.exploration_session import process_tool
    asyncio.run(process_tool(conn, {"exploration_id": 1}, state, plan, 0,
                             partial(exploration.dispatch, read_okf=reader), exploration.record_observation))
    assert json.loads(state["messages"][0]["content"]) == {
        "error": "prediction_lead_decision_pending", "packet_id": "earlier-packet"}
    assert state["pending"] == [] and state["read_items"] == ["first-row"]
    assert state["prediction_lead_review"]["status"] == "opened"
    reader.assert_not_awaited()
    conn.execute.assert_awaited_once()


def test_existing_graph_compares_distinct_evidence_only_after_an_exclusion():
    from memstara.knowledge_sources.okf import source_discovery as discovery

    a = {"source_id": "addiction-kb/mechanisms/a", "schema_id": "s1"}
    b = {"source_id": "addiction-kb/mechanisms/b", "schema_id": "s2"}
    def hit(source, number, bridge):
        return {**source, "path_id": f"line-{number}", "row": {"bridge": bridge}}

    first, same, other_bridge, other_schema = (
        hit(a, 3, "X"), hit(a, 4, "X"), hit(a, 5, "Y"), hit(b, 3, "X"))
    entry = {"read_order": [], "row_reviews": {}}
    progress = {"existing_graph": entry}
    def search(rows):
        discovery.record_followup(progress, discovery.SEARCH["existing_graph"],
                                  {"row_results": [{"hits": rows, "total": len(rows)}]})
    def opened(row, packet):
        discovery.record_followup(progress, discovery.READ["existing_graph"], {
            "packet_id": packet, "documents": [{"id": row["source_id"], "schema_id": row["schema_id"],
                "visible_paths": [row], "text_offset": 0, "text": "example"}]})

    search([first, same])
    assert discovery.graph_comparison(entry)["status"] == "choose_row"
    opened(first, "p1")
    assert discovery.graph_comparison(entry)["packet_id"] == "p1"
    entry["row_reviews"]["p1"]["unused_reason"] = "Outside the study scope"
    assert discovery.graph_comparison(entry)["status"] == "no_alternative_returned"
    search([other_bridge, other_schema])
    result = discovery.graph_comparison(entry)
    assert [(r["source_id"], r["differs_by"]) for r in result["rows"]] == [
        (b["source_id"], "schema_id"), (a["source_id"], "bridge")]
    opened(other_schema, "p2")
    entry["row_reviews"]["p2"]["concept_ids"] = [17]
    reopened = json.loads(json.dumps(entry, sort_keys=True))
    assert discovery.graph_comparison(reopened) == {
        "status": "registered", "first_packet_id": "p1", "alternative_packet_id": "p2",
        "differs_by": "schema_id", "packet_id": "p2", "source_id": b["source_id"], "path_id": "line-3"}


@pytest.mark.parametrize("wrong_tool", [False, True])
def test_graph_alternative_recovery_after_exp40_response(wrong_tool):
    from unittest.mock import AsyncMock
    from memstara.knowledge_sources.okf import okf_exploration as ex, source_discovery as sd
    from memstara.knowledge_sources.okf.graph_path_assessment import offered_paths

    plan = {**state(), "knowledge_hashes": {"addiction-kb/mechanisms/a.md": "h"}}
    policy.freeze(plan, SimpleNamespace())
    src = "addiction-kb/mechanisms/a"
    alternative = {"source_id": src, "path_id": "line-4", "schema_id": "b"}
    entry = {"read_order": ["p1"], "row_reviews": {"p1": {"source_id": src, "path_id": "line-3",
             "schema_id": "a", "unused_reason": "Outside scope"}}, "targets": [alternative]}
    s = {"source_followup": {"existing_graph": entry}, "read_items": [], "messages": [], "finished": False}
    plan.update(_discovery_group="all", _draw_number=1, _graph_review=sd.graph_comparison(entry))
    doc = {"id": src, "text_offset": 0, "text": "verified row", "schema_id": "b",
           "visible_paths": [{"path_id": "line-4", "row": {"bridge": "different"}}]}
    reader = AsyncMock(return_value={"documents": [doc], "packet_id": "p2"})
    conn = AsyncMock()
    def recover(turn):
        return asyncio.run(ex.recover_graph_alternative(conn, 1, s, plan, turn, 0, reader))

    assert not recover(12)
    if wrong_tool:
        assert asyncio.run(ex.dispatch(conn, {}, plan, 0, "record_unused_row", {}, reader))["error"] == "existing_graph_read_pending"
    else:
        s["finished"] = True
    assert recover(13)
    reader.assert_awaited_once_with("okf_read_graph_path", {"origin_wave": 0, "source_id": src, "path_id": "line-4"})
    assert not s["finished"] and entry["row_reviews"]["p2"]["selected_by"] == "controller"
    assert offered_paths([*s["messages"], {"role": "assistant"}]) == {"p2": {(src, "line-4")}}
    plan["_graph_review"] = sd.graph_comparison(entry)
    assert not recover(13)
    assert plan["_graph_review"]["status"] == "opened"
    assert entry["row_reviews"]["p2"]["selected_by"] == "controller"


def test_separate_graph_decision_preserves_exploration_turn_count():
    from unittest.mock import AsyncMock
    from memstara.knowledge_sources.okf import okf_exploration as ex
    conn = AsyncMock()
    s = {"messages": [{"role": "user", "content": "{}"}], "model_calls": {"15": {"old": True}}}
    ask = AsyncMock(return_value={"role": "assistant", "content": "", "usage_record": {"new": True}})
    assert asyncio.run(ex.request_graph_path_decision(conn, 1, s, 15, {}, ask)) == 15
    conn.fetchval.assert_not_awaited()
    assert s["graph_decision_requested"] and s["graph_decision_usage"] == {"new": True}
    assert s["model_calls"] == {"15": {"old": True}} and s["finished"]


def test_model_selected_graph_alternative_keeps_its_actor():
    from unittest.mock import AsyncMock
    from memstara.knowledge_sources.okf import okf_exploration as ex
    s = {"source_followup": {"existing_graph": {"row_reviews": {"p2": {}}}}}
    plan = {"_graph_review": {"first_packet_id": "p1", "alternative_packet_id": "p2",
                              "status": "registered"}}
    reader = AsyncMock()
    assert not asyncio.run(ex.recover_graph_alternative(None, 1, s, plan, 13, 0, reader))
    assert s["source_followup"]["existing_graph"]["row_reviews"]["p2"]["selected_by"] == "model"
    reader.assert_not_awaited()
