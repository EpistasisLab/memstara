# This test imports local code from ../src/memstara/pipeline/exploration.py and
# ../src/memstara/pipeline/question_repair.py.
# Cases include "mapping exhaustion returns for accounting without claiming success" and
# "preflight rejects too few columns before mapping".
import json
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline.continuation_review import VERSION, enabled, defer
from memstara.pipeline.executable_question import seed
from memstara.pipeline.exploration import round_summary, finalize_rounds
from memstara.pipeline.question_regeneration import until_saved


def records(root):
    return [json.loads(p.read_text()) for p in (root / 'continuation_review').glob('*.json')]


@pytest.mark.asyncio
async def test_mapping_exhaustion_returns_for_accounting_without_claiming_success(tmp_path):
    identity = dict(run_tag='run', wave=4, trial=4, config_hash='hash')
    question = {'question_id': 837, 'text': 'two concepts'}
    result = await seed(question, root=tmp_path, identity=identity,
                        present=AsyncMock(return_value=False), answer=AsyncMock(return_value='Only two columns'),
                        regenerate=AsyncMock(return_value=None), defer_exhausted=True)
    assert result == question
    assert not (tmp_path / 'pipeline_failure.json').exists()
    saved = json.loads((tmp_path / 'question_mapping_recovery/trial-4.json').read_text())
    assert saved['status'] == 'needs_review'
    events = records(tmp_path)
    assert len([e for e in events if e['event'] == 'mapping_started']) == 2
    assert all(e['identity'] == identity for e in events)
    assert not any(e['event'] == 'task_verified' for e in events)
    assert any(e.get('agent_declared_response') == 'Only two columns' for e in events)
    answer = AsyncMock()
    await seed(question, root=tmp_path, identity=identity, present=AsyncMock(return_value=False),
               answer=answer, regenerate=AsyncMock(), defer_exhausted=True)
    answer.assert_not_awaited()  # a restart does not reset the budget
    await seed(question, root=tmp_path, identity=identity, present=AsyncMock(return_value=True),
               answer=answer, regenerate=AsyncMock(), defer_exhausted=True)
    answer.assert_not_awaited()  # persisted effects always take precedence


@pytest.mark.asyncio
async def test_generation_budget_and_pending_accounting(tmp_path, monkeypatch):
    monkeypatch.setattr('memstara.pipeline.question_regeneration.retry_delay', AsyncMock())
    operation = AsyncMock(return_value=([], False))
    assert await until_saved(operation, root=tmp_path, wave=0, run_tag='r', config_hash='h', max_attempts=3) == ([], False)
    assert operation.await_count == 3
    defer(tmp_path, 0, 'No feasible question')
    from memstara.pipeline.exploration import record_round
    record_round(tmp_path, 2, 'completed')
    finalize_rounds(tmp_path, True)
    summary = round_summary(tmp_path)
    assert summary['completed'] == 1 and summary['blocked'] == 1 and summary['skipped'] == 0


def test_only_frozen_independent_policy_can_continue():
    assert not enabled({})
    assert not enabled({'continuation_review_policy': VERSION})
    assert enabled({'continuation_review_policy': VERSION,
                    'experiment_policy': {'version': 'independent_replicates_v1'}})


@pytest.mark.asyncio
async def test_preflight_rejects_too_few_columns_before_mapping(monkeypatch):
    from memstara.pipeline.question_repair import preflight_mapping
    monkeypatch.setattr('memstara.pipeline.feature_selection.context', lambda *a: {'mode':'guided'})
    def validate(*args):
        raise ValueError('Select 4–20 distinct original predictor columns')
    monkeypatch.setattr('memstara.pipeline.feature_selection.validate', validate)
    plan = {'continuation_review_policy': VERSION, 'experiment_policy': {'version':'independent_replicates_v1'},
            'question_feasibility_policy':'explicit_columns_v1', 'feature_context':{'features':[{'column':'A'}]}}
    value = await preflight_mapping({'origin_wave':0, 'proposed_mapping':[{'column':'A'}]}, plan)
    assert value['code'] == 'unmapped_predictor_concepts' and '4–20' in value['why']
