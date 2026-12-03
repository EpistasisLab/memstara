# This test imports local code from ../src/memstara/mcp_servers/blackboard.py and
# ../src/memstara/pipeline/mapping_feedback.py.
# Cases include "missing concepts are diagnosed without asserting data absence" and "actual task
# rejection is available to fresh mapping call".
"""A fresh mapping call receives exact validator feedback without leaking between tasks."""
import asyncio
import json

import pytest

from memstara.pipeline import mapping_feedback as feedback
from memstara.pipeline import question_contract as qc


def test_missing_concepts_are_diagnosed_without_asserting_data_absence():
    contract = {'predictor_concepts': ['measured', 'unresolved']}
    mapping = [{'concept': 'measured', 'column': 'A', 'source_id': 'doc', 'rationale': 'Recorded measure'}]
    with pytest.raises(qc.MappingValidationError) as exc:
        qc.validate_mapping(mapping, contract, ['A', 'B'], ['doc'])
    assert exc.value.details == {'missing_concepts': ['unresolved'], 'missing_columns': ['B']}


@pytest.mark.parametrize('column', ['', None, 'NONE', 'not-selected'])
def test_placeholder_columns_are_diagnosed_and_never_auto_filled(column):
    row = {'concept': 'measure', 'column': column, 'source_id': 'doc', 'rationale': 'Unresolved'}
    with pytest.raises(qc.MappingValidationError) as exc:
        qc.validate_mapping([row], {'predictor_concepts': ['measure']}, ['A'], ['doc'])
    assert exc.value.details['unselected_columns'] == [column]
    assert row['column'] == column


def test_feedback_is_latest_only_question_scoped_and_rejects_changed_execution(tmp_path, monkeypatch):
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(tmp_path/'config.json'))
    plan = {'run_tag': 'r', 'config_hash': 'hash'}
    feedback.reject(plan, 0, 10, {'error': 'earlier', 'code': 'old'})
    feedback.reject(plan, 0, 10, {'error': 'latest', 'code': 'invalid_feature_mapping',
                                'details': {'missing_concepts': ['unresolved']}})
    prompt = feedback.instructions(plan, 0, 10)
    assert 'latest' in prompt and 'earlier' not in prompt and 'unresolved' in prompt
    assert feedback.instructions(plan, 1, 10) == ''
    assert feedback.instructions(plan, 0, 11) == ''
    with pytest.raises(ValueError, match='another execution'):
        feedback.instructions({**plan, 'config_hash': 'changed'}, 0, 10)


def test_actual_task_rejection_is_available_to_fresh_mapping_call(tmp_path, monkeypatch):
    from test_question_contract import conn_fixture, ITEM, PLAN
    from memstara.mcp_servers import blackboard as bb
    conn = conn_fixture(monkeypatch)
    plan = {**PLAN, 'recovery_policy': {'version': 'artifact_checked_v1'}}
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: plan)
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(tmp_path/'config.json'))
    contract = qc.make_contract({**ITEM, 'source_ids': ['doc']}, plan)
    conn.fetchrow.return_value = {'text': qc.question_text(contract), 'question_contract': contract,
                                  'origin_run': plan['run_tag'], 'claimed_run': plan['run_tag']}
    response = json.loads(asyncio.run(bb.create_task(
        plan['run_tag'], 0, qc.question_text(contract), qc.hypothesis_text(contract),
        ['A'], plan['y_column'], ['doc'], 10,
        feature_mapping=[{'concept': 'lactate', 'column': 'A', 'source_id': 'doc', 'rationale': 'Measured'}])))
    assert response['code'] == 'invalid_feature_mapping'
    assert response['details']['missing_concepts'] == ['neuropathy']
    assert 'neuropathy' in feedback.instructions(plan, 0, 10)
    conn.fetchval.assert_not_called()
