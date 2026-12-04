# This test imports local code from ../src/memstara/knowledge_sources/okf/source_discovery.py and
# ../src/memstara/pipeline/hypothesis_exploration.py.
# Cases include "partial grouped and explicit no review" and "graph document and row results both
# remain openable".
import pytest

from memstara.knowledge_sources.okf.graph_path_assessment import VERSION, validate_path_decision

offered = {"packet": {("graph", "one"), ("graph", "two"), ("graph", "three")}}
used = [{"packet_id": "packet", "source_id": "graph", "path_id": "one"}]


def review(ids=(), declaration="reviewed", reason="Different measurement"):
    excluded = [{"packet_id": "packet", "source_id": "graph", "path_ids": list(ids), "reason": reason}] if ids else []
    return {"declaration": declaration, "excluded": excluded}


def test_partial_grouped_and_explicit_no_review():
    assert validate_path_decision(review(["two"]), used, offered, version=VERSION)["unconfirmed_count"] == 1
    assert validate_path_decision(review(["two", "three"]), used, offered, version=VERSION)["unconfirmed_count"] == 0
    none = review(declaration="none_reviewed")
    with pytest.raises(ValueError, match="Unsupported"):
        validate_path_decision(none, [], offered, version="concept_path_review_v1")
    with pytest.raises(ValueError, match="Assess a visible graph row"):
        validate_path_decision(none, [], offered, version=VERSION)
    assert validate_path_decision(none, [], {}, version=VERSION)["status"] == "no_paths_offered"


@pytest.mark.parametrize("decision", [review(["one"]), review(["missing"]), review(["two", "two"]),
                                       review(["two"], reason=" "), review(declaration="none_reviewed")])
def test_invalid_or_contradictory_declaration(decision):
    with pytest.raises(ValueError):
        validate_path_decision(decision, used, offered, version=VERSION)


def test_review_inventory_ends_before_the_proposal_turn():
    import json
    from memstara.knowledge_sources.okf.graph_path_assessment import offered_paths

    def turn(name, identifier):
        return {"role": "assistant", "tool_calls": [{"id": identifier, "function": {"name": name}}]}

    def reply(identifier, packet):
        return {"role": "tool", "tool_call_id": identifier,
                "content": json.dumps({"packet_id": packet, "documents": [
                    {"id": "graph", "visible_paths": [{"path_id": "one"}]}]})}

    # The second browse shares a turn with registration; its result was not yet seen by the writer.
    current_turn = turn("okf_browse", "b")
    current_turn["tool_calls"].extend(turn("register_concepts", "c")["tool_calls"])
    history = [turn("okf_browse", "a"), reply("a", "first"), current_turn, reply("b", "later")]
    assert offered_paths(history) == {"first": {("graph", "one")}}


def test_resumed_exploration_uses_frozen_submission_schema():
    from types import SimpleNamespace
    from memstara.knowledge_sources.okf.okf_exploration import exploration_tools
    from memstara.pipeline.experiment_policy import freeze

    old_policy = {"concept_registration_tool": "register_concepts", "concept_path_citations": True}
    plan = {}
    freeze(plan, SimpleNamespace(), {"hypothesis_policy": old_policy})
    def fields(scope):
        function = next(t["function"] for t in exploration_tools(scope) if t["function"]["name"] == "register_concepts")
        proposal = function["parameters"]["properties"]["proposals"]["items"]
        return proposal["properties"]["concept_origins"]["items"]["required"]

    assert "path_citations" in fields(plan) and "path_review" not in fields(plan)
    current = {"hypothesis_policy": {}}
    freeze(current, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    assert "path_review" in fields(current)


def test_prediction_review_checks_visible_hits_without_forcing_citation():
    from memstara.knowledge_sources.okf.graph_path_assessment import missing_prediction_evidence
    import json

    def call(name):
        return {"role": "assistant", "tool_calls": [{"id": name, "function": {"name": name}}]}

    def reply(name, data):
        return {"role": "tool", "tool_call_id": name, "content": json.dumps(data)}

    search, browse = "okf_search_prediction_edges", "okf_browse"
    decide = call("register_concepts")
    assert "Search prediction" in missing_prediction_evidence([decide])
    assert "Search prediction" in missing_prediction_evidence([call(search), reply(search, {"error": "retry"}), decide])
    assert not missing_prediction_evidence([call(search), reply(search, {"total": 0, "hits": []}), decide])
    assert "Search prediction" in missing_prediction_evidence([call(search), reply(search, {"total": 10, "hits": []}), decide])
    hit = {"source_id": "graph", "path_id": "line-20"}
    history = [call(search), reply(search, {"total": 1, "hits": [hit]})]
    assert "Open a returned" in missing_prediction_evidence([*history, decide])
    history.extend([call(browse), reply(browse, {"packet_id": "packet", "documents": [
        {"id": "graph", "visible_paths": [{"path_id": "line-20"}]}]})])
    history.append(decide)
    assert not missing_prediction_evidence(history)
    for origin in [{"path_citations": [hit]}, {"path_review": {"excluded": [
            {"source_id": "graph", "path_ids": ["line-20"], "reason": "Different exposure"}]}}]:
        assert not missing_prediction_evidence(history, [origin])
    assert "Assess a returned" in missing_prediction_evidence(history, [{"path_citations": []}])


def test_prediction_review_only_for_new_runs_with_prediction_tables():
    from types import SimpleNamespace
    from memstara.pipeline.experiment_policy import freeze

    args = SimpleNamespace(hypothesis_mode="matcher_no_feedback")
    inventory = {"addiction-kb/predictions/edges/page1.md": "hash"}
    current = {"hypothesis_policy": {}, "knowledge_hashes": inventory}
    freeze(current, args)
    assert current["hypothesis_policy"]["prediction_edge_review"] == "search_and_review_v1"
    prior = {"hypothesis_policy": {"okf_topic_search": True}}
    resumed = {"knowledge_hashes": inventory}
    freeze(resumed, args, prior)
    assert "prediction_edge_review" not in resumed["hypothesis_policy"]
    literature = {"hypothesis_policy": {}, "knowledge_hashes": {"papers/study.md": "hash"}}
    freeze(literature, args)
    assert "prediction_edge_review" not in literature["hypothesis_policy"]


def test_graph_document_and_row_results_both_remain_openable():
    from memstara.knowledge_sources.okf.source_discovery import record_followup, search_read_gaps

    progress = {"existing_graph": {"row_reviews": {}}}
    doc = "addiction-kb/mechanisms/alcohol-use-disorder"
    row = "addiction-kb/mechanisms/comorbidity"
    record_followup(progress, "okf_search_addiction_kb", {
        "results": [{"matched": 1, "hits": [{"id": doc}]}],
        "row_results": [{"total": 1, "hits": [{"source_id": row, "path_id": "line-27"}]}],
    })
    assert search_read_gaps(progress)[0]["arguments"] == {"source_id": row, "path_id": "line-27"}
    def read(source):
        record_followup(progress, "okf_read_graph_path", {
            "packet_id": "passage", "documents": [{"id": source, "text_offset": 0,
                "text": "Document introduction", "visible_paths": [], "evidence_unit": "document_text"}]})
    read(row)
    assert search_read_gaps(progress)
    read(doc)
    assert not search_read_gaps(progress)
    assert progress["existing_graph"]["row_reviews"] == {}
