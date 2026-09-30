"""Fault injection: no paid requests, no real DNS, sleep or database required."""
import asyncio
import json
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from memstara.pipeline import reliability as rel
from memstara.pipeline.diagnostics import call_context
from memstara.pipeline.io_audit import error_info, audit


def test_first_error_is_retained_and_sensitive_text_is_excluded(tmp_path):
    try:
        try:
            raise socket.gaierror(-2, 'credential-bearing URL')
        except socket.gaierror as cause:
            raise ConnectionError('secret-api-key') from cause
    except ConnectionError as exc:
        rel.trip(tmp_path, 'provider_call_failed', error_info(exc))
    rel.trip(tmp_path, 'later_hook_failure')
    text = (tmp_path / 'reliability_failure.json').read_text()
    saved = json.loads(text)
    assert saved['reason'] == 'provider_call_failed'
    assert saved['detail']['causes'][0]['type'] == 'gaierror'
    assert 'secret' not in text and 'credential' not in text
    with pytest.raises(rel.PipelineReliabilityError):
        rel.check_run(tmp_path)


async def test_dns_failure_blocks_later_requests_before_resolution(tmp_path, monkeypatch):
    lookup = AsyncMock(side_effect=socket.gaierror(-2, 'private-host'))
    monkeypatch.setattr(asyncio.get_running_loop(), 'getaddrinfo', lookup)
    token = call_context.set((str(tmp_path), 'test', 'question'))
    try:
        with pytest.raises(socket.gaierror):
            await rel.before_provider({'api_base': 'https://synthetic.invalid/v1'})
        with pytest.raises(rel.PipelineReliabilityError):
            await rel.before_provider({'api_base': 'https://synthetic.invalid/v1'})
    finally:
        call_context.reset(token)
    assert lookup.await_count == 1
    assert not (tmp_path / 'io/events.jsonl').exists()


async def test_suspension_gap_trips_and_cancels_owner(tmp_path):
    owner = Mock()
    clock = iter([100, 200])
    await rel.watch_host(tmp_path, owner, interval=0, clock=lambda: next(clock))
    owner.cancel.assert_called_once_with('host_suspended_or_event_loop_stalled')
    with pytest.raises(rel.PipelineReliabilityError):
        rel.check_run(tmp_path)


async def test_inhibitor_loss_trips_before_more_work(tmp_path):
    owner = Mock()
    await rel.watch_host(tmp_path, owner, SimpleNamespace(returncode=1), interval=0)
    owner.cancel.assert_called_once_with('sleep_inhibitor_exited')


async def test_macos_inhibitor_is_cleaned_up_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(rel.sys, 'platform', 'darwin')
    child = SimpleNamespace(returncode=None, terminate=Mock(), wait=AsyncMock())
    spawn = AsyncMock(return_value=child)
    monkeypatch.setattr(rel.asyncio, 'create_subprocess_exec', spawn)
    with pytest.raises(ValueError):
        async with rel.execution_guard(tmp_path):
            raise ValueError('synthetic body failure')
    assert spawn.call_args.args[:3] == ('/usr/bin/caffeinate', '-i', '-s')
    child.terminate.assert_called_once()
    child.wait.assert_awaited_once()


@pytest.mark.parametrize('status', ['failed', 'cancelled', 'interrupted'])
def test_study_never_advances_after_failure(tmp_path, status):
    with pytest.raises(rel.PipelineReliabilityError):
        rel.check_study(tmp_path, [{'attempt_id': 'S01', 'status': status}])
    assert json.loads((tmp_path / 'study_blocked.json').read_text())['attempt_ids'] == ['S01']


def test_user_stop_overrides_clean_history(tmp_path):
    (tmp_path / 'STOP').write_text('stop')
    with pytest.raises(rel.PipelineReliabilityError, match='explicitly stopped'):
        rel.check_study(tmp_path, [{'attempt_id': 'Q01', 'status': 'completed'}])


@pytest.mark.parametrize('mode', ['tools', 'text'])
async def test_transport_timeout_is_not_retried_or_replaced(tmp_path, monkeypatch, mode):
    from motoro.schemas.agent import ModelConfig
    from motoro.services import llm_service
    from memstara.pipeline.llm import PipelineLLMService
    from memstara.pipeline.io_audit import provider_input

    original = TimeoutError('synthetic original timeout; secret must not be saved')
    calls = []
    async def connection(*args):
        return {'model': 'openai/qwen--qwen38-27b', 'api_key': 'test', 'api_base': None}
    async def completion(**kwargs):
        calls.append(kwargs)
        provider_input({'model': kwargs['model']})
        raise original
    monkeypatch.setattr(llm_service, '_resolve_connection_for_principal', connection)
    monkeypatch.setattr(llm_service.litellm, 'acompletion', completion)
    before = llm_service.LLMService._complete_with_tools_once.retry.stop
    token = call_context.set((str(tmp_path), 'synthetic', 'question'))
    try:
        service = PipelineLLMService()
        config = ModelConfig(provider='openai', model='qwen--qwen38-27b')
        with pytest.raises(TimeoutError) as caught:
            if mode == 'tools':
                await service.complete_with_tools(config, [{'role': 'user', 'content': 'test'}], [])
            else:
                await service.complete_text(config, [{'role': 'user', 'content': 'test'}])
        assert caught.value is original
    finally:
        call_context.reset(token)
    assert len(calls) == 1
    assert llm_service.LLMService._complete_with_tools_once.retry.stop is before
    saved = json.loads((tmp_path / 'reliability_failure.json').read_text())
    assert saved['detail']['type'] == 'TimeoutError'
    events = (tmp_path / 'io/events.jsonl').read_text()
    assert 'secret' not in events
    assert not audit(tmp_path)['complete']


def test_claude_and_qwen_have_equal_long_context_timeout():
    from memstara.pipeline.llm import runtime_timeouts
    assert runtime_timeouts('claude-sonnet-5') == runtime_timeouts('qwen--qwen38-27b')
    assert runtime_timeouts('claude-sonnet-5')['llm_call_timeout_seconds'] == 1800


async def test_cli_preflight_accepts_foundry_url_without_resource(monkeypatch):
    from memstara.pipeline import board
    for name in ('MEMSTARA_DATASET_PATH', 'MEMSTARA_OUTPUT_DIR', 'MOTORO_DATABASE_URL'):
        monkeypatch.setenv(name, 'synthetic')
    monkeypatch.delenv('ANTHROPIC_FOUNDRY_RESOURCE', raising=False)
    monkeypatch.setenv('ANTHROPIC_FOUNDRY_BASE_URL', 'https://synthetic.services.ai.azure.com/anthropic')
    monkeypatch.setenv('ANTHROPIC_FOUNDRY_API_KEY', 'synthetic')
    monkeypatch.delenv('MEMSTARA_LLM_API_BASE', raising=False)
    monkeypatch.setattr(board.asyncpg, 'connect', AsyncMock(return_value=SimpleNamespace(close=AsyncMock())))
    assert await board.check_environment('azure_foundry', use_okf=False) == []


async def test_failed_agent_result_cannot_continue_to_an_empty_report(tmp_path, monkeypatch):
    from memstara.pipeline import board
    from memstara import evaluation
    from memstara.pipeline import scientific_policy
    import motoro.runner
    trace = tmp_path / 'trace'
    trace.mkdir()
    monkeypatch.setattr(board, '_TRACE_DIR', trace)
    monkeypatch.setattr(board, '_CALLS', [])
    monkeypatch.setattr(evaluation, 'active_plan', lambda: {})
    monkeypatch.setattr(scientific_policy, 'check_primary_tools', lambda *args: None)
    monkeypatch.setattr(board, 'create_run', AsyncMock(return_value=SimpleNamespace(id='run1', owner_id=None)))
    monkeypatch.setattr(motoro.runner, 'get_run_steps', AsyncMock(return_value=[]))
    async def fail(**kwargs):
        rel.record_provider_failure(TimeoutError())
        return SimpleNamespace(status='failed', output=None, error='Hook failed')
    monkeypatch.setattr(board, 'execute_run', fail)
    with pytest.raises(rel.PipelineReliabilityError):
        await board._call_agent_uncontrolled('agent1', 'synthetic', tools=[], registry=None, stage='question0-1')
    assert board._CALLS[0]['status'] == 'failed'


def test_resumed_host_is_detected_before_watchdog_is_scheduled(tmp_path):
    token = rel._host_state.set({'last_tick': 0})
    try:
        with pytest.raises(rel.PipelineReliabilityError):
            rel.check_run(tmp_path)
    finally:
        rel._host_state.reset(token)
