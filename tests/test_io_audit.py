"""A missing provider response must never look like a complete audit trail."""
import asyncio
import json

import pytest

from memstara.pipeline import io_audit as io
from memstara.pipeline.diagnostics import call_context


def records(root):
    return [json.loads(line) for line in (root / 'io/events.jsonl').read_text().splitlines()]


async def test_concurrent_calls_preserve_inputs_outputs_and_exclude_credentials(tmp_path):
    from memstara.pipeline.llm import _request_policy
    from litellm.utils import async_pre_call_deployment_hook, async_post_call_success_deployment_hook

    async def run(name):
        token = call_context.set((str(tmp_path), name, 'hypothesis0'))
        try:
            with io.service_scope('qwen-example', [{'role': 'user', 'content': name}]) as state:
                with _request_policy('qwen-example'):
                    kwargs = await async_pre_call_deployment_hook({
                        'litellm_call_id': name, 'model': 'openai/qwen-example',
                        'messages': [{'role': 'system', 'content': 'Instructions'},
                                     {'role': 'user', 'content': name}],
                        'tools': [{'type': 'function', 'function': {'name': 'example'}}],
                        'api_key': 'DO_NOT_RECORD', 'headers': {'Authorization': 'DO_NOT_RECORD'},
                        'extra_body': {'api_key': 'DO_NOT_RECORD'}}, 'acompletion')
                    await asyncio.sleep(0)
                    response = {'choices': [{'message': {'content': name, 'tool_calls': []}}]}
                    assert await async_post_call_success_deployment_hook(kwargs, response, 'acompletion') == response
                    io.service_output(state, response)
        finally:
            call_context.reset(token)

    await asyncio.gather(run('first'), run('second'))
    assert 'DO_NOT_RECORD' not in (tmp_path / 'io/events.jsonl').read_text()
    rows = records(tmp_path)
    assert len(rows) == 8
    for row in rows:
        if row['event'] == 'provider_input':
            assert row['payload']['messages'][-1]['content'] == row['run_id']
            assert row['payload']['extra_body']['reasoning_effort'] == 'none'
            assert row['payload']['max_tokens'] == 8192
        if row['event'] == 'provider_output':
            assert row['payload']['choices'][0]['message']['content'] == row['run_id']
    assert io.audit(tmp_path)['complete']


def test_failed_provider_attempt_is_explicitly_incomplete(tmp_path):
    token = call_context.set((str(tmp_path), 'failure', 'report'))
    try:
        with pytest.raises(TimeoutError):
            with io.service_scope('model', []):
                io.provider_input({'model': 'model', 'litellm_call_id': 'attempt'})
                raise TimeoutError('Never record potential credential-bearing exception text')
    finally:
        call_context.reset(token)
    rows = records(tmp_path)
    assert [r['event'] for r in rows] == ['llm_service_input', 'provider_input',
                                         'llm_service_error', 'provider_unobserved']
    assert rows[2]['payload']['type'] == 'TimeoutError'
    assert not io.audit(tmp_path)['complete']


def test_truncated_or_missing_output_and_missing_stage_are_detected(tmp_path):
    io.emit(tmp_path, 'stage_input', 'one', identity={'seq': 0}, payload={'prompt': 'test'})
    with (tmp_path / 'io/events.jsonl').open('a') as stream:
        stream.write('{"incomplete":')
    (tmp_path / 'execution.json').write_text(json.dumps({'calls': [
        {'seq': 0, 'status': 'started'}, {'seq': 1, 'status': 'completed', 'run_id': 'missing'}]}))
    result = io.audit(tmp_path)
    assert not result['complete']
    assert any('Malformed' in s for s in result['issues'])
    assert any('one input and one terminal' in s for s in result['issues'])
    assert any('Stage 1: missing' in s for s in result['issues'])


def test_disk_failure_is_not_silently_ignored(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError('Disk full')
    monkeypatch.setattr(io.os, 'fsync', fail)
    with pytest.raises(OSError):
        io.emit(tmp_path, 'tool_input', 'one', payload={'tool': 'test'})


def test_orm_step_export_keeps_complete_tool_input_and_output(tmp_path):
    from datetime import UTC, datetime
    from uuid import uuid4
    # Match the runner's ORM registration before constructing a standalone row.
    import importlib
    for module in ('agent', 'mcp_server', 'memory', 'pattern', 'pricing', 'skill'):
        importlib.import_module('motoro.models.' + module)
    from motoro.models.run import RunStep, StepPhase
    step = RunStep(id=uuid4(), run_id=uuid4(), sequence=2, iteration=1, phase=StepPhase.ACT,
                   input={'tool': 'example', 'arguments': {'feature': 'synthetic'}},
                   output={'complete': True}, llm_call=None,
                   tool_call={'arguments': {'feature': 'synthetic'}, 'result': {'score': .75}},
                   started_at=datetime.now(UTC), completed_at=datetime.now(UTC))
    data = io.serializable(io.step_records([step]))
    assert data[0]['input'] == step.input
    assert data[0]['tool_call']['result'] == {'score': .75}
    assert data[0]['id'] == str(step.id)
    assert 'run' not in data[0]


def test_unknown_object_cannot_silently_replace_recorded_output(tmp_path):
    with pytest.raises(TypeError, match='Unsupported audit value'):
        io.emit(tmp_path, 'stage_output', 'one', payload=object())
