"""Pilot guards use synthetic manifests; no external calls or patient data."""
import asyncio
import json

import pytest

from memstara import pilot_experiment as pe, pilot_runtime as pr
from memstara.pilot_plan import build_plan


def test_balanced_schedule_has_fixed_skills_and_no_random_control_gate():
    plan = build_plan('qwen--qwen38-27b', 'claude-sonnet-5', 20)
    assert [r['model'] for r in plan['schedule'][:4]] == [
        'qwen--qwen38-27b', 'claude-sonnet-5', 'claude-sonnet-5', 'qwen--qwen38-27b']
    assert len({r['attempt_id'] for r in plan['schedule']}) == 20
    assert plan['fixed_settings']['hypothesis_skill'] == 'addiction-sdoh'
    assert not plan['fixed_settings']['prior_ml_feedback']
    assert not plan['random_control']['required']
    assert not any('random' in b for b in plan['execution_blockers'])


def test_environment_routes_without_mutating_parent_or_leaking_other_endpoint():
    parent = {'MEMSTARA_LLM_API_BASE': 'https://qwen.example/v1', 'SONNET_KEY': 'test-secret',
              'MEMSTARA_RANDOM_CONTROL_POLICY_PATH': 'old-policy'}
    profile = {'provider': 'anthropic', 'model': 'claude-sonnet-5',
               'api_base_env': None, 'key_env': 'SONNET_KEY'}
    result = pe.attempt_environment(profile, '/tmp/policy.json', parent)
    assert result['MEMSTARA_LLM_API_BASE'] == ''
    assert result['MEMSTARA_LLM_MODEL'] == 'claude-sonnet-5'
    assert result['ANTHROPIC_API_KEY'] == 'test-secret'
    assert result['MEMSTARA_RANDOM_CONTROL_POLICY_PATH'] == ''
    assert parent['MEMSTARA_LLM_API_BASE'] == 'https://qwen.example/v1'
    assert 'ANTHROPIC_API_KEY' not in parent


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    p = {'model': 'qwen--qwen38-27b', 'request_reservation_usd': .25, 'attempt_budget_usd': .5,
         'max_request_bytes': 1000, 'max_provider_requests': 10, 'max_output_tokens': 32,
         'request_ledger': str(tmp_path / 'requests.jsonl')}
    monkeypatch.setattr(pr, 'policy', lambda: p)
    return p


def request():
    return {'model': 'qwen--qwen38-27b', 'messages': [{'role': 'user', 'content': 'synthetic'}]}


def test_budget_is_reserved_before_send_and_never_refunded_for_failure(runtime):
    first = pr.reserve_request(request())
    assert first['max_tokens'] == 32 and first['num_retries'] == 0
    pr.reserve_request(request())
    with pytest.raises(pr.PilotBlocked, match='budget exhausted'):
        pr.reserve_request(request())
    from pathlib import Path
    assert len(Path(runtime['request_ledger']).read_text().splitlines()) == 2


@pytest.mark.parametrize('change', [{'model': 'wrong'}, {'messages': ['x' * 2000]}])
def test_wrong_model_and_oversized_request_block_before_reservation(runtime, change):
    with pytest.raises(pr.PilotBlocked):
        pr.reserve_request({**request(), **change})
    from pathlib import Path
    assert not Path(runtime['request_ledger']).exists()


def test_ambiguous_provider_attempt_cannot_be_replayed(runtime, monkeypatch):
    from memstara.pipeline import io_audit
    monkeypatch.setattr(io_audit, 'has_unobserved_request', lambda: True)
    with pytest.raises(pr.PilotBlocked, match='unobserved'):
        pr.reserve_request(request())


def test_ledger_corruption_and_write_failure_are_not_ignored(runtime, monkeypatch):
    from pathlib import Path
    path = Path(runtime['request_ledger'])
    path.write_text('{')
    with pytest.raises(json.JSONDecodeError):
        pr.reserve_request(request())
    path.write_text('')
    monkeypatch.setattr(pr.os, 'fsync', lambda fd: (_ for _ in ()).throw(OSError('disk failure')))
    with pytest.raises(OSError):
        pr.reserve_request(request())


def test_pipeline_command_is_one_independent_trial(tmp_path):
    plan = build_plan('qwen', 'sonnet', 10)
    cmd = pe.command(plan, plan['schedule'][0], tmp_path)
    for flag, value in [('--pipeline-replicates', '1'), ('--trials', '1'),
                        ('--playbook-hypothesis', 'addiction-sdoh'), ('--max-attempts', '1')]:
        assert cmd[cmd.index(flag) + 1] == value
    assert '--continuous' not in cmd and '--combination-plan' not in cmd


def test_collect_does_not_select_best_result_or_expose_patient_rows():
    run = {'auc': .6, 'brier': .2, 'confusion_matrix': {'metrics': {str(i): None for i in range(34)}},
           'patient_rows': ['private'], 'y_true': [1], 'y_prob': [.6]}
    result = {'evaluation': {'evaluation': {'replicates': [run]}}, 'interpretation': 'private prose'}
    out = pe.extract_measurements({'results': [result]})
    assert out['metrics']['auc'] == .6
    assert out['metrics']['pr_auc'] is None
    assert 'private' not in json.dumps(out)
    with pytest.raises(pr.PilotBlocked, match='exactly one measured'):
        pe.extract_measurements({'results': [result, result]})


def test_content_recovery_is_disabled_only_in_pilot(runtime, monkeypatch):
    assert pr.content_attempts() == 1
    monkeypatch.setattr(pr, 'policy', lambda: None)
    assert pr.content_attempts() == 2


def test_pilot_report_does_not_regenerate_failed_content(runtime, monkeypatch):
    pytest.importorskip('motoro')
    from memstara.pipeline import board
    from unittest.mock import AsyncMock
    call = AsyncMock(return_value=('', {'status': 'failed'}))
    monkeypatch.setattr(board, 'call_agent', call)
    asyncio.run(board.call_report())
    assert call.await_count == 1


def test_failed_attempt_is_counted_and_budget_blocks_replacement(tmp_path, monkeypatch):
    plan = build_plan('qwen--qwen38-27b', 'claude-sonnet-5', 1)
    for row in plan['schedule']:
        row['condition'] = 'Q' if row['model'].startswith('qwen') else 'S'
    plan['limits'] = {'total_budget_usd': 1, 'attempt_budget_usd': 1,
                      'hosting_reservation_usd': 0, 'attempt_timeout_seconds': 5}
    plan['profiles'] = {'Q': {'model': 'qwen--qwen38-27b', 'provider': 'openai',
                            'api_base_env': None, 'key_env': 'TEST_KEY',
                            'max_output_tokens': 32, 'max_request_bytes': 1000,
                            'max_provider_requests': 2, 'request_reservation_usd': .5}}
    pe.atomic_json(tmp_path / 'manifest.json', plan)
    pe.atomic_json(tmp_path / 'attempts.json', [dict(r, status='not_started') for r in plan['schedule']])
    monkeypatch.setattr(pe, 'blockers', lambda p: [])

    class FailedProcess:
        def __init__(self, *args, **kwargs):
            root = tmp_path / 'runs' / plan['schedule'][0]['attempt_id']
            pe.atomic_json(root / 'pipeline_status.json', {'status': 'failed'})
            pe.atomic_json(root / 'io_audit.json', {'complete': False})

        def wait(self, timeout):
            return 1

    monkeypatch.setattr(pe.subprocess, 'Popen', FailedProcess)
    first = pe.execute_next(tmp_path)
    assert first['status'] == 'failed'
    from memstara.pipeline.reliability import PipelineReliabilityError
    with pytest.raises(PipelineReliabilityError, match='Prior attempt failed'):
        pe.execute_next(tmp_path)
    rows = json.loads((tmp_path / 'attempts.json').read_text())
    assert sum(r['status'] == 'failed' for r in rows) == 1
    assert sum(r['status'] == 'not_started' for r in rows) == 19


def test_analysis_preserves_missing_values_and_attempt_denominators(tmp_path):
    rows = [dict(r, condition='Q' if r['model'] == 'qwen' else 'S', status='not_started')
            for r in build_plan('qwen', 'sonnet')['schedule']]
    rows[0].update(status='failed', metrics={'auc': .7})
    rows[1].update(status='completed', metrics={'auc': .6})
    pe.atomic_json(tmp_path / 'attempts.json', rows)
    out = pe.summarize(tmp_path)
    assert out['conditions']['Q']['assigned'] == 10
    assert out['conditions']['Q']['failed'] == 1
    assert out['conditions']['Q']['metrics']['auc']['n'] == 1
    assert out['conditions']['Q']['metrics']['auc']['missing'] == 9
    assert out['conditions']['Q']['metrics']['auc']['std'] is None
    assert out['auc_mean_difference_q_minus_s'] == pytest.approx(.1)


def test_unapproved_manifest_never_starts_a_process(tmp_path, monkeypatch):
    pe.atomic_json(tmp_path / 'manifest.json', {'draft': True})
    monkeypatch.setattr(pe, 'blockers', lambda p: ['Sonnet acceptance required', 'Budget missing'])
    from unittest.mock import Mock
    launch = Mock()
    monkeypatch.setattr(pe.subprocess, 'Popen', launch)
    with pytest.raises(pr.PilotBlocked, match='Budget missing'):
        pe.execute_next(tmp_path)
    launch.assert_not_called()


def test_preparation_preserves_existing_manifest(tmp_path):
    path = tmp_path / 'manifest.json'
    path.write_text('{"historic":true}')
    with pytest.raises(pr.PilotBlocked, match='already exists'):
        pe.prepare(tmp_path)
    assert path.read_text() == '{"historic":true}'


def test_actual_litellm_hook_propagates_budget_block_before_transport(runtime, monkeypatch):
    pytest.importorskip('motoro')
    import litellm
    from litellm.utils import async_pre_call_deployment_hook
    from memstara.pipeline import llm
    monkeypatch.setattr(litellm, 'callbacks', [])
    monkeypatch.setattr(llm, '_callback_installed', False)

    async def verify():
        with llm._request_policy(runtime['model']):
            await async_pre_call_deployment_hook(request(), 'acompletion')
            await async_pre_call_deployment_hook(request(), 'acompletion')
            with pytest.raises(pr.PilotBlocked, match='budget exhausted'):
                await async_pre_call_deployment_hook(request(), 'acompletion')

    asyncio.run(verify())


def test_explicit_direct_run_records_unknown_cost_but_enforces_call_bound(runtime):
    runtime.update(billing_mode='usage_only', authorization='explicit_direct_run',
                   request_reservation_usd=None, attempt_budget_usd=None, max_provider_requests=1)
    pr.reserve_request(request())
    from pathlib import Path
    record = json.loads(Path(runtime['request_ledger']).read_text())
    assert record['reserved_usd'] is None
    assert record['billing_mode'] == 'usage_only'
    with pytest.raises(pr.PilotBlocked, match='count exhausted'):
        pr.reserve_request(request())


def test_usage_only_does_not_disable_default_budget_requirement(runtime):
    runtime.update(billing_mode='usage_only', request_reservation_usd=None)
    with pytest.raises(pr.PilotBlocked, match='Missing approved'):
        pr.reserve_request(request())
