"""Output recovery preserves reasoning while respecting the authorized token cap."""
import json

from memstara import pilot_runtime
from memstara.pipeline.diagnostics import call_context
from memstara.pipeline.report_recovery import output_budget, truncated


def test_pilot_cap_does_not_silently_restore_8192_for_report(monkeypatch, tmp_path):
    policy = {'model': 'qwen--qwen38-27b', 'billing_mode': 'usage_only',
              'authorization': 'explicit_direct_run', 'max_request_bytes': 100000,
              'max_provider_requests': 10, 'max_output_tokens': 8192,
              'stage_max_output_tokens': {'report': 65536},
              'request_ledger': str(tmp_path / 'requests.jsonl')}
    monkeypatch.setattr(pilot_runtime, 'policy', lambda: policy)
    monkeypatch.setattr('memstara.pipeline.io_audit.has_unobserved_request', lambda: False)
    context = call_context.set((str(tmp_path), 'test', 'report-retry1'))
    token = output_budget.set(65536)
    try:
        result = pilot_runtime.reserve_request({'model': policy['model'], 'messages': [], 'max_tokens': 8192})
        assert result['max_tokens'] == 65536
        policy['stage_max_output_tokens']['report'] = 32768
        assert pilot_runtime.reserve_request({'model': policy['model'], 'messages': []})['max_tokens'] == 32768
    finally:
        output_budget.reset(token)
        call_context.reset(context)


def test_tool_call_finish_at_token_limit_is_truncation(monkeypatch, tmp_path):
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(tmp_path / 'config.json'))
    (tmp_path / 'io').mkdir()
    event = {'event': 'provider_output', 'stage': 'report', 'payload': {
        'choices': [{'finish_reason': 'tool_calls'}], 'usage': {'completion_tokens': 32768}}}
    (tmp_path / 'io/events.jsonl').write_text(json.dumps(event) + '\n')
    assert truncated('report', 32768)
    assert not truncated('report-retry1', 65536)
    assert not truncated('report', 65536)


def test_interpretation_budget_is_explicit_and_other_stages_unchanged(monkeypatch, tmp_path):
    policy = {'model': 'claude-sonnet-5', 'billing_mode': 'usage_only',
              'authorization': 'explicit_direct_run', 'max_request_bytes': 100000,
              'max_provider_requests': 10, 'max_output_tokens': 8192,
              'stage_max_output_tokens': {'interpret': 65536, 'report': 65536},
              'request_ledger': str(tmp_path / 'requests.jsonl')}
    monkeypatch.setattr(pilot_runtime, 'policy', lambda: policy)
    monkeypatch.setattr('memstara.pipeline.io_audit.has_unobserved_request', lambda: False)
    for stage, expected in [('interpret#1', 65536), ('question0-1', 8192), ('hypothesis0', 8192)]:
        token = call_context.set((str(tmp_path), 'test', stage))
        try:
            result = pilot_runtime.reserve_request({'model': policy['model'], 'messages': []})
            assert result['max_tokens'] == expected
        finally:
            call_context.reset(token)
    assert [json.loads(line)['max_output_tokens'] for line in
            (tmp_path / 'requests.jsonl').read_text().splitlines()] == [65536, 8192, 8192]


def test_interpretation_provider_budget_preserves_reasoning_and_other_models():
    from memstara.pipeline.llm import apply_interpretation_budget
    token = call_context.set(('test', 'test', 'interpret#1'))
    try:
        for model in ('qwen--qwen38-27b', 'claude-sonnet-5'):
            kwargs = {'model': model, 'max_tokens': 8192, 'extra_body': {'reasoning_effort': 'none'}}
            result = apply_interpretation_budget(kwargs)
            assert result == {**kwargs, 'max_tokens': 65536}
            assert kwargs['max_tokens'] == 8192
        other = {'model': 'gpt-4o', 'max_tokens': 8192}
        assert apply_interpretation_budget(other) == other
    finally:
        call_context.reset(token)
