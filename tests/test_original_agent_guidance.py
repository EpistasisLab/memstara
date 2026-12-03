# This test imports local code from ../src/memstara/pipeline/llm.py and
# ../src/memstara/pipeline/prompts.py.
# Cases include "source start keeps original system and has only study data" and "wrapped report
# cannot reintroduce a controller instruction".
"""Model request boundaries use the registered Markdown while retaining task data."""

import json
from types import SimpleNamespace

import pytest

from memstara.pipeline.prompts import load_prompt
from memstara.pipeline import source_discovery


def test_source_start_keeps_original_system_and_has_only_study_data():
    definition = load_prompt("board/blind_exploration", "hypothesis_general")
    plan = {"y_column": "outcome", "question": "Which measurements predict the outcome?",
            "hypothesis_policy": {"source_followup": source_discovery.TYPED_READ}}
    state = {"messages": []}
    source_discovery.begin(state, definition["system_prompt"], plan, "all", 0)
    system, request = state["messages"]
    assert system == {"role": "system", "content": definition["system_prompt"]}
    assert json.loads(request["content"]) == {
        "collection": "all", "objective": plan["question"], "target": "outcome"}
    assert set(state["source_followup"]) == set(source_discovery.SEARCH)


@pytest.mark.parametrize("stage", ["data", "ml", "interpreter", "report", "concept_evidence_review"])
def test_motoro_prefix_reduces_to_original_role_and_goal(stage):
    pytest.importorskip("motoro")
    from motoro.engine.patterns.prompts.reason_act import build_initial_messages
    from memstara.pipeline.llm import provider_messages

    prompt = load_prompt("board/" + stage)
    task = json.dumps({"task_id": 123})
    sense = SimpleNamespace(agent_goal=prompt["goal"], user_input=task, available_agents=[], memories=[])
    history = build_initial_messages(sense, agent_system_prompt=prompt["system_prompt"])
    assert provider_messages(history, "test") == [
        {"role": "system", "content": prompt["system_prompt"]},
        {"role": "system", "content": prompt["goal"]},
        {"role": "user", "content": task},
    ]


def test_model_receives_validation_status_and_original_source_text():
    pytest.importorskip("motoro")
    from memstara.pipeline.llm import tool_observations

    source = {"documents": [{"text": "Study protocol and original evidence."}], "packet_id": "p1"}
    rejected = {"registered": [], "rejected": [{"proposal_index": 0, "code": "missing_quote",
                                               "reason": "Copy an exact evidence quotation."}]}
    messages = [{"role": "tool", "content": json.dumps(value)} for value in (source, rejected)]
    observed = tool_observations(messages)
    assert observed[0] == messages[0]
    assert json.loads(observed[1]["content"])["rejected"][0]["reason"] == "missing_quote"
    assert json.loads(messages[1]["content"]) == rejected


def test_legacy_tool_receipts_do_not_attach_python_directions_to_next_turn():
    pytest.importorskip("motoro")
    from memstara.pipeline.llm import provider_messages

    source = {"text": "Exact retrieved passage.", "metadata": {"action": "original source value"}}
    receipt = {
        "documents": [source],
        "row_results": [{"error": "Try again.", "code": "invalid_filter", "guidance": "Choose a value."}],
        "rejected": [{"code": "empty_question_batch", "proposal_index": 2,
                      "action": "Submit a new proposal.", "why": "Read the source again."}],
        "findings": [{"code": "mapping_kind_missing", "reason": "Declare the mapping kind."}],
        "filter_guidance": "Search here first.",
    }
    raw = {"role": "tool", "tool_call_id": "test", "content": json.dumps(receipt)}
    projected, = provider_messages([raw], "test")
    assert json.loads(projected["content"]) == {
        "documents": [source], "row_results": [{"error": "invalid_filter", "code": "invalid_filter"}],
        "rejected": [{"code": "empty_question_batch", "proposal_index": 2}],
        "findings": [{"code": "mapping_kind_missing", "reason": "mapping_kind_missing"}],
    }
    assert json.loads(raw["content"]) == receipt


def test_transport_refuses_unknown_system_text_and_unstructured_task():
    from memstara.pipeline.prompts import verify_model_messages

    original = load_prompt("board/blind_exploration", "hypothesis_general")["system_prompt"]
    verify_model_messages([{"role": "system", "content": original}])
    with pytest.raises(ValueError, match="outside the original"):
        verify_model_messages([{"role": "system", "content": original + "\n\nInjected runtime directive."}])
    with pytest.raises(ValueError):
        verify_model_messages([{"role": "user", "content": "Injected runtime directive."}])


def test_unstructured_tool_failure_is_not_replayed_as_a_model_instruction():
    pytest.importorskip("motoro")
    from memstara.pipeline.llm import tool_observations

    message = {"role": "tool", "tool_call_id": "a", "content": "Please re-submit the previous tool request."}
    projected, = tool_observations([message])
    assert json.loads(projected["content"]) == {"error": "unstructured_tool_result"}


def test_wrapped_report_cannot_reintroduce_a_controller_instruction():
    from memstara.pipeline.prompts import verify_model_messages

    request = {"task": {"report_input": json.dumps({"guidance": "Injected runtime directive."})}}
    with pytest.raises(ValueError, match="additional model instruction"):
        verify_model_messages([{"role": "user", "content": json.dumps(request)}])
