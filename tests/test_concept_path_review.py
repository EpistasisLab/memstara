import pytest

from memstara.pipeline.concept_path_review import validate_review

offered = {"packet": {("graph", "one"), ("graph", "two"), ("graph", "three")}}
used = [{"packet_id": "packet", "source_id": "graph", "path_id": "one"}]


def review(ids=(), declaration="reviewed", reason="Different measurement"):
    excluded = [{"packet_id": "packet", "source_id": "graph", "path_ids": list(ids), "reason": reason}] if ids else []
    return {"declaration": declaration, "excluded": excluded}


def test_partial_grouped_and_explicit_no_review():
    assert validate_review(review(["two"]), used, offered)["unconfirmed_count"] == 1
    assert validate_review(review(["two", "three"]), used, offered)["unconfirmed_count"] == 0
    none = review(declaration="none_reviewed")
    assert validate_review(none, [], offered)["status"] == "none_reviewed"
    assert validate_review(none, [], {})["status"] == "no_paths_offered"


@pytest.mark.parametrize("decision", [review(["one"]), review(["missing"]), review(["two", "two"]),
                                       review(["two"], reason=" "), review(declaration="none_reviewed")])
def test_invalid_or_contradictory_declaration(decision):
    with pytest.raises(ValueError):
        validate_review(decision, used, offered)


def test_review_inventory_ends_before_the_proposal_turn():
    import json
    from memstara.pipeline.concept_path_review import offered_paths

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
    from memstara.pipeline.blind_exploration import exploration_tools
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
