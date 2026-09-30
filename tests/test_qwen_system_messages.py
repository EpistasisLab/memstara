"""Qwen chat templates must receive one system prefix without losing instructions."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from motoro.schemas.agent import ModelConfig
from motoro.services import llm_service
from memstara.pipeline.llm import PipelineLLMService as LLMService, _provider_messages


def test_qwen_timeouts_are_bounded_and_cover_transport_retries():
    from memstara.pipeline.llm import runtime_timeouts
    limits = runtime_timeouts('qwen--qwen38-27b')
    assert limits['llm_call_timeout_seconds'] == 1800
    assert limits['hook_timeout_seconds'] > 3 * limits['llm_call_timeout_seconds']
    assert limits['agent_timeout_seconds'] > limits['hook_timeout_seconds']
    assert runtime_timeouts('gpt-4o') == {}


@pytest.mark.parametrize("model", ["openai/qwen--qwen38-27b", "Qwen/Qwen3.6-27B"])
def test_prefix_preserves_order_and_tool_history_without_mutation(model):
    messages = [
        {"role": "system", "content": "Execution rules"},
        {"role": "system", "content": "Agent instructions"},
        {"role": "system", "content": "Goal"},
        {"role": "user", "content": "Question"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call1"}]},
        {"role": "tool", "tool_call_id": "call1", "content": "Observation"},
        {"role": "system", "content": "Later instruction"},
    ]
    before = deepcopy(messages)
    actual = _provider_messages(messages, model)
    assert actual[0] == {"role": "system", "content": "Execution rules\n\nAgent instructions\n\nGoal"}
    assert actual[1:] == messages[3:]
    assert messages == before


def test_content_blocks_are_preserved():
    block = {"type": "text", "text": "Second instruction"}
    actual = _provider_messages([
        {"role": "system", "content": "First instruction"},
        {"role": "system", "content": [block]},
    ], "qwen--qwen38-27b")
    assert actual[0]["content"] == [{"type": "text", "text": "First instruction"}, block]


@pytest.mark.parametrize("model", ["openai/gpt-4o", "anthropic/claude-sonnet-5"])
def test_other_models_keep_original_layout(model):
    messages = [{"role": "system", "content": "A"}, {"role": "system", "content": "B"}]
    assert _provider_messages(messages, model) == messages


@pytest.mark.parametrize("mode", ["text", "tools"])
async def test_outbound_request_uses_single_system_prefix(monkeypatch, mode):
    captured = {}

    async def connection(*args):
        return {"model": "openai/qwen--qwen38-27b", "api_key": "test", "api_base": None}

    async def completion(**kwargs):
        captured.update(kwargs)
        message = SimpleNamespace(content="READY", tool_calls=[])
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)

    monkeypatch.setattr(llm_service, "_resolve_connection_for_principal", connection)
    monkeypatch.setattr(llm_service.litellm, "acompletion", completion)
    config = ModelConfig(provider="openai", model="qwen--qwen38-27b")
    messages = [{"role": "system", "content": "A"}, {"role": "system", "content": "B"},
                {"role": "user", "content": "Hello"}]
    service = LLMService()
    if mode == "text":
        await service.complete_text(config, messages)
    else:
        await service.complete_with_tools(config, messages, [], max_retries=0)
    assert captured["messages"] == [
        {"role": "system", "content": "A\n\nB"}, {"role": "user", "content": "Hello"}]
    assert len(messages) == 3


async def test_provider_hook_is_scoped_and_preserves_existing_options():
    import asyncio
    from litellm.utils import async_pre_call_deployment_hook
    from memstara.pipeline.llm import _request_policy
    original = {'model': 'openai/qwen--qwen38-27b', 'max_tokens': 4096,
                'extra_body': {'top_k': 20, 'chat_template_kwargs': {'preserve_thinking': False}}}
    before = deepcopy(original)

    async def request(model):
        with _request_policy(model):
            await asyncio.sleep(0)
            return await async_pre_call_deployment_hook(original, 'acompletion')

    qwen, other = await asyncio.gather(request('qwen--qwen38-27b'), request('gpt-4o'))
    assert qwen['max_tokens'] == 8192
    assert qwen['extra_body'] == {'top_k': 20, 'reasoning_effort': 'none',
                                'chat_template_kwargs': {'preserve_thinking': False}}
    assert other == {**before, 'num_retries': 0, 'max_retries': 0}
    assert original == before
    assert await async_pre_call_deployment_hook(original, 'acompletion') == original
    fallback = {**original, 'model': 'openai/gpt-4o'}
    with _request_policy('qwen--qwen38-27b'):
        assert await async_pre_call_deployment_hook(fallback, 'acompletion') == {
            **fallback, 'num_retries': 0, 'max_retries': 0}


async def test_report_reasoning_is_scoped_to_the_reporting_call():
    from litellm.utils import async_pre_call_deployment_hook
    from memstara.pipeline.diagnostics import call_context
    from memstara.pipeline.llm import _request_policy
    request = {'model': 'openai/qwen--qwen38-27b', 'max_tokens': 4096}
    token = call_context.set(('/test', 'report-test', 'report'))
    try:
        with _request_policy('qwen--qwen38-27b'):
            response = await async_pre_call_deployment_hook(request, 'acompletion')
            assert response['extra_body']['reasoning_effort'] == 'low'
            assert response['timeout'].connect == 15
            assert response['timeout'].read == 1800
    finally:
        call_context.reset(token)
    with _request_policy('qwen--qwen38-27b'):
        response = await async_pre_call_deployment_hook(request, 'acompletion')
        assert response['extra_body']['reasoning_effort'] == 'none'


async def test_report_recovery_keeps_low_reasoning_with_larger_output():
    from memstara.pipeline.llm import _request_policy, apply_request_options
    from memstara.pipeline.report_recovery import output_budget
    from memstara.pipeline.diagnostics import call_context
    token = call_context.set(('/test', 'retry-test', 'report-retry1'))
    budget_token = output_budget.set(65536)
    try:
        with _request_policy('qwen--qwen38-27b'):
            options = apply_request_options({'model': 'qwen--qwen38-27b', 'max_tokens': 8192})
        assert options['extra_body']['reasoning_effort'] == 'low'
        assert options['max_tokens'] == 65536
    finally:
        output_budget.reset(budget_token)
        call_context.reset(token)
