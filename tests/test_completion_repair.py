# This test imports local code from ../src/memstara/pipeline/llm.py and
# ../src/memstara/pipeline/failures.py.
# Cases include "capped turn repaired before any tool dispatch" and "interpreter reserves
# submission turns after claim leaves history".
# Some cases replace service._complete_with_tools_once and service._request with test doubles;
# follow those substitutions when interpreting the assertions.
"""Incomplete model turns must never be mistaken for a completed handoff."""
import asyncio
import copy
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

pytest.importorskip('motoro')
from memstara.pipeline.diagnostics import call_context
from memstara.pipeline.failures import PipelineExecutionFailure
from memstara.pipeline.llm import PipelineLLMService, record_response


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: None)
    token = call_context.set((str(tmp_path), 'test-run', 'interpret#1'))
    yield tmp_path
    call_context.reset(token)


def completion(tokens=10, text='', calls=None):
    return NS(record=NS(failure_reason=None, completion_tokens=tokens),
              text=text, tool_calls=calls or [])


def test_capped_turn_repaired_before_any_tool_dispatch(context, monkeypatch):
    service = PipelineLLMService()
    original = [{'role': 'tool', 'tool_call_id': 'claimed', 'content': '{"task_id": 1084}'}]
    history = copy.deepcopy(original)
    observed = []
    valid = completion(calls=[NS(name='submit_result')])
    async def once(config, messages, tools, principal_id):
        observed.append((config.max_tokens, copy.deepcopy(messages)))
        return (completion(4096, calls=[NS(name='partial_call')]), None) if len(observed) == 1 else (valid, None)
    monkeypatch.setattr(service, '_complete_with_tools_once', once)
    config = NS(model='claude-haiku-5-5', max_tokens=4096, fallback_models=[])
    assert asyncio.run(service.complete_with_tools(config, history, [])) is valid
    assert [x[0] for x in observed] == [4096, 8192]
    assert config.max_tokens == 4096 and history == original
    assert observed[1][1][0] == original[0]
    assert json.loads(observed[1][1][-1]['content']) == {'previous_response': 'output_limit', 'executed': False}


def test_empty_turn_is_bounded_and_latches_interpretation_failure(context, monkeypatch):
    service = PipelineLLMService()
    budgets = []
    async def once(config, *args):
        budgets.append(config.max_tokens)
        return completion(), None
    monkeypatch.setattr(service, '_complete_with_tools_once', once)
    config = NS(model='claude-haiku-5-5', max_tokens=4096, fallback_models=[])
    with pytest.raises(PipelineExecutionFailure):
        asyncio.run(service.complete_with_tools(config, [], []))
    assert budgets == [4096, 8192, 16384, 16384, 16384, 16384]
    failure = json.loads((context / 'pipeline_failure.json').read_text())
    assert failure['stage'] == 'interpret#1'
    assert failure['code'] == 'model_output_incomplete'


def test_empty_answer_after_successful_save_does_not_repeat_mutation(context, monkeypatch):
    service = PipelineLLMService()
    valid = completion()
    invoke = AsyncMock(return_value=(valid, None))
    monkeypatch.setattr(service, '_complete_with_tools_once', invoke)
    history = [
        {'role': 'assistant', 'tool_calls': [{'id': 'saved', 'function': {'name': 'submit_result'}}]},
        {'role': 'tool', 'tool_call_id': 'saved', 'content': '{"ok":true,"status":"done"}'},
    ]
    assert asyncio.run(service.complete_with_tools(
        NS(model='claude-haiku-5-5', max_tokens=4096, fallback_models=[]), history, [])) is valid
    invoke.assert_awaited_once()


def test_substantive_uncapped_response_is_preserved_for_existing_handoff(context, monkeypatch):
    service = PipelineLLMService()
    valid = completion(text='Assessment: measured results and limitations.')
    invoke = AsyncMock(return_value=(valid, None))
    monkeypatch.setattr(service, '_complete_with_tools_once', invoke)
    assert asyncio.run(service.complete_with_tools(
        NS(model='claude-haiku-5-5', max_tokens=4096, fallback_models=[]), [], [])) is valid
    invoke.assert_awaited_once()


def test_provider_termination_evidence_excludes_response_content(context):
    record_response((str(context), 'run', 'interpret#1'), NS(
        id='response-1', choices=[NS(finish_reason='length', message='private text')],
        usage=NS(completion_tokens=4096)), 4096)
    raw = (context / 'model_response_outcomes.jsonl').read_text()
    assert 'private text' not in raw
    assert json.loads(raw)['finish_reasons'] == ['length']


@pytest.mark.asyncio
async def test_interpreter_reserves_submission_turns_after_claim_leaves_history(context, monkeypatch):
    service = PipelineLLMService()
    names = ["claim_task", "read_context_payload", "submit_result", "final_answer"]
    tools = [{"function": {"name": name}} for name in names]
    config = NS(model="test", max_tokens=4096, fallback_models=[])
    requests = []
    answers = iter([names[0]] + [names[1]] * 9 + [names[1], names[2], names[2], names[3]])

    async def request(method, config, messages, offered):
        requests.append([tool["function"]["name"] for tool in offered])
        return completion(calls=[NS(name=next(answers))])

    monkeypatch.setattr(service, "_request", request)
    # Motoro supplies a rolling window. Only turn two sees the claim receipt.
    history = []
    for turn in range(1, 14):
        result = await service.complete_with_tools(config, history, tools)
        name = result.tool_calls[0].name
        if turn == 1:
            receipt = {"task_id": 1218, "claimed_by": "interpret#1"}
        elif turn == 11:
            assert name == "submit_result"
            receipt = {"error": "correct interpretation"}
        elif turn == 12:
            receipt = {"ok": True}
        else:
            receipt = {"content": "measured evidence"}
        history = [
            {"role": "assistant", "tool_calls": [{"id": "tool", "function": {"name": name}}]},
            {"role": "tool", "tool_call_id": "tool", "content": json.dumps(receipt)},
        ]
    assert requests == [names] * 10 + [["submit_result"]] * 3 + [names]
