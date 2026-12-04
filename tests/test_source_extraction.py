# This test imports local code from ../src/memstara/pipeline/concept_feature_matching.py and
# ../src/memstara/knowledge_sources/okf/source_discovery.py.
# Cases include "collect every source and replay without reregistering" and "graph decision 400 is
# audited and allows source extraction".
# Some cases replace extraction.register_proposals and asyncio.to_thread with test doubles; follow
# those substitutions when interpreting the assertions.
import asyncio
import json
from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock

from memstara.pipeline import concept_feature_matching
from memstara.knowledge_sources.okf import source_extraction as extraction
from memstara.pipeline.exploration_session import tool


def test_collect_every_source_and_replay_without_reregistering(monkeypatch):
    messages = [{"role": "system", "content": "frozen skill"}]
    names = ["paper", "addiction-kb/mechanisms/test", "addiction-kb/predictions/edges/test"]
    for i, (group, name) in enumerate(zip(extraction.source_discovery.SEARCH, names)):
        reader = extraction.source_discovery.READ[group]
        messages.extend([{"role": "assistant", "tool_calls": [{"id": str(i), "function": {"name": reader}}]},
                         {"role": "tool", "tool_call_id": str(i), "content": json.dumps({
                             "packet_id": str(i), "documents": [{"id": name, "document_type": "Literature Evidence",
                             "text": "common example", "visible_paths": []}]})}])
    s = {"source_start": 0, "messages": messages}
    def answer(plan, history, *, tools):
        assert history[0] == messages[0] and len(tools) == 1
        group = json.loads(history[1]["content"])["collection"]
        candidates = [] if group == "predicted_edges" else [
            {"evidence_index": 0, "concept": label, "rationale": "example"} for label in ("shared", group)]
        return {"tool_calls": [{"function": {"name": extraction.TOOL, "arguments": json.dumps({
                "all_candidates": candidates, "no_candidate_reason": "" if candidates else "no predictor"})}}]}
    ask = AsyncMock(side_effect=answer)
    captured = []
    async def register(conn, plan, wave, writer, proposals):
        ids = []
        for proposal in proposals:
            captured.append(proposal)
            ids.append({"concept_ids": [len(captured)]})
        return {"registered": ids, "rejected": []}
    monkeypatch.setattr("memstara.pipeline.candidate_extraction.register_proposals", register)
    conn = Mock(transaction=nullcontext)
    args = (conn, {"exploration_id": 1, "registration_writer": "x"}, s, {"y_column": "Y"},
            0, ask, AsyncMock(), tool, None)
    assert asyncio.run(extraction.collect(*args)) == [1, 2, 3, 4]
    assert asyncio.run(extraction.collect(*args)) == [1, 2, 3, 4]
    assert ask.await_count == 3
    assert [p["source_ids"] for p in captured] == [[names[0]], [names[0]], [names[1]], [names[1]]]
    assert s["source_candidate_extraction"]["predicted_edges"]["no_candidate_reason"] == "no predictor"


def test_one_concept_can_cite_all_used_sources(monkeypatch):
    docs = ["paper", "addiction-kb/mechanisms/test", "addiction-kb/predictions/edges/test", "other-paper"]
    messages = [{"role": "system", "content": "assigned guidance"}]
    for i, doc in enumerate(docs):
        messages.append({"role": "user", "name": "controller_source_read", "content": json.dumps({
            "packet_id": str(i), "documents": [{"id": doc, "text": f"passage {i}", "document_type": "Literature Evidence"}]})})
    def answer(plan, history, *, tools):
        evidence = json.loads(history[1]["content"])["evidence"]
        refs = [r["source_ref"] for r in evidence if r["source_id"] in docs[:3]]
        assert len(refs) == 3
        candidate = {"concept": "shared", "rationale": "from three readings", "sources": [*refs, refs[0]]}
        return {"tool_calls": [{"function": {"name": extraction.TOOL, "arguments": json.dumps({"all_candidates": [candidate]})}}]}
    ask = AsyncMock(side_effect=answer)
    register = AsyncMock(return_value={"registered": [{"concept_ids": [1]}], "rejected": []})
    monkeypatch.setattr("memstara.pipeline.candidate_extraction.register_proposals", register)
    args = (Mock(transaction=nullcontext), {"exploration_id": 1, "registration_writer": "x"},
            {"source_start": 0, "messages": messages},
            {"y_column": "Y", "hypothesis_policy": {"source_candidate_extraction": extraction.VERSION}},
            0, ask, AsyncMock(), tool, None)
    assert asyncio.run(extraction.collect(*args)) == asyncio.run(extraction.collect(*args)) == [1]
    register.assert_awaited_once()
    ask.assert_awaited_once()
    proposal, = register.await_args.args[-1]
    assert proposal["source_ids"] == docs[:3]
    origin, = proposal["concept_origins"]
    assert [r["evidence_quote"] for r in [origin, *origin["additional_sources"]]] == ["passage 0", "passage 1", "passage 2"]


def test_same_label_two_origins_scored_once_both_receive_matches(monkeypatch):
    conn = AsyncMock()
    conn.fetch.return_value = [dict(concept_id=i, concept_name="shared", status="pending", attempts=0) for i in (1, 2)]
    async def inline(fn, *args):
        return fn(*args)
    monkeypatch.setattr(asyncio, "to_thread", inline)
    score = Mock(return_value={"feature": 0.91})
    save = AsyncMock()
    monkeypatch.setattr(concept_feature_matching, "complete_matches", save)
    assert asyncio.run(concept_feature_matching.process_pending(conn, 10, {"feature"}, score=score))
    score.assert_called_once_with("shared", {"feature"})
    assert [call.args[2:] for call in save.await_args_list] == [(1, {"feature": 0.91}), (2, {"feature": 0.91})]


def test_bad_source_submission_preserves_other_sources_and_continues(monkeypatch):
    groups = ("literature", "existing_graph", "predicted_edges")
    docs = ("paper", "addiction-kb/g", "addiction-kb/predictions/p")
    state = {"source_start": 0, "messages": [{"role": "system", "content": "original"}]}
    for i, doc in enumerate(docs):
        state["messages"].append({"role": "user", "name": "controller_source_read", "content": json.dumps({
            "packet_id": str(i), "documents": [{"id": doc, "text": "sample", "document_type": "Literature Evidence"}]})})
    async def ask(plan, messages, *, tools):
        group = json.loads(messages[1]["content"])["collection"]
        if group == "existing_graph":
            return {"role": "assistant", "content": "invalid_tool_arguments"}
        args = {"all_candidates": [{"evidence_index": 0, "concept": group, "rationale": "evidence"}]}
        return {"tool_calls": [{"function": {"name": extraction.TOOL, "arguments": json.dumps(args)}}]}
    register = AsyncMock(side_effect=[{"registered": [{"concept_ids": [i]}], "rejected": []} for i in [1, 2]])
    monkeypatch.setattr("memstara.pipeline.candidate_extraction.register_proposals", register)
    result = asyncio.run(extraction.collect(Mock(transaction=nullcontext), {"exploration_id": 2, "registration_writer": "w"},
        state, {"y_column": "Y"}, 0, ask, AsyncMock(), tool, None))
    reviews = state["source_candidate_extraction"]
    assert result == [1, 2]
    assert [reviews[g]["status"] for g in groups] == ["completed", "invalid_submission", "completed"]
    assert len(reviews["existing_graph"]["invalid_responses"]) == 3


def test_search_gaps_are_offered_before_prediction_choice():
    from memstara.knowledge_sources.okf import okf_exploration as ex, source_discovery as sd
    gaps = [{"collection": k, "pending_tool": v} for k, v in sd.SEARCH.items()]
    plan = {"_discovery_group": "all", "_draw_number": 1, "_registration_gaps": gaps,
            "_lead_review": {"status": "choose_row", "rows": [{"source_id": "p", "path_id": "line-1"}]},
            "hypothesis_policy": {"source_followup": sd.TYPED_READ, "source_candidate_extraction": extraction.VERSION,
                                  "source_specific_search": True, "random_read": sd.PER_SOURCE}}
    assert {t["function"]["name"] for t in ex.exploration_tools(plan)} == set(sd.SEARCH.values())
    state = {"source_followup": {k: {} for k in sd.SEARCH}, "messages": []}
    read = AsyncMock(return_value={"results": []})
    for _ in range(3):
        plan["_registration_gaps"] = sd.search_read_gaps(state["source_followup"])
        assert asyncio.run(ex.recover_source_followup(AsyncMock(), {"exploration_id": 2}, state, plan, 0, "housing", read))
    assert [a.args[0] for a in read.await_args_list] == list(sd.SEARCH.values())
    assert sd.search_read_gaps(state["source_followup"]) == []


def test_graph_decision_400_is_audited_and_allows_source_extraction():
    from memstara.knowledge_sources.okf import okf_exploration as ex
    class BadRequest(Exception):
        status_code = 400
    s = {"messages": [{"role": "user", "content": "{}"}]}
    conn = AsyncMock()
    turns = asyncio.run(ex.request_graph_path_decision(conn, 1, s, 15,
        {"hypothesis_policy": {"source_candidate_extraction": extraction.VERSION}},
        AsyncMock(side_effect=BadRequest())))
    assert turns == 15 and s["graph_decision_requested"]
    assert s["graph_decision_error"]["http_status"] == 400
