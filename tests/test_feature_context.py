# This test imports local code from ../src/memstara/evaluation.py and
# ../src/memstara/pipeline/board.py.
# Cases include "header only context preserves exact names and matcher meanings" and "each
# question writer does not receive predictor catalog".
# Some cases replace evaluation.active_plan and board.call_agent with test doubles; follow those
# substitutions when interpreting the assertions.
"""Freeze eligibility for validation without injecting it into concept generation."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline.feature_context import freeze_feature_context


def test_header_only_context_preserves_exact_names_and_matcher_meanings(tmp_path):
    dataset = tmp_path / 'cohort.csv'
    dataset.write_text('DX__I10__Essential hypertension,"LAB__HDL CHOLESTEROL, DIRECT",Y\nPRIVATE_PATIENT_VALUE,99,1\n')
    context = freeze_feature_context(dataset, 'Y')
    assert context['features'] == [
        {'column': 'DX__I10__Essential hypertension', 'meaning': 'Essential hypertension (I10)', 'kind': 'diagnosis'},
        {'column': 'LAB__HDL CHOLESTEROL, DIRECT', 'meaning': 'HDL CHOLESTEROL, DIRECT lab test', 'kind': 'lab'},
    ]
    assert 'PRIVATE_PATIENT_VALUE' not in json.dumps(context)
    assert 'not a validated clinical data dictionary' in context['meaning_source']


def test_missing_target_and_empty_predictors_fail_closed(tmp_path):
    dataset = tmp_path / 'cohort.csv'
    dataset.write_text('Y\n1\n')
    with pytest.raises(ValueError, match='No predictors'):
        freeze_feature_context(dataset, 'Y')
    with pytest.raises(ValueError, match='configured target'):
        freeze_feature_context(dataset, 'absent')


def test_each_question_writer_does_not_receive_predictor_catalog(monkeypatch, tmp_path):
    from memstara import evaluation
    import pytest
    pytest.importorskip("motoro", reason="Requires optional Motoro runtime; exercised in the full development suite")
    from memstara.pipeline import board
    dataset = tmp_path / 'cohort.csv'
    dataset.write_text('BMI,Y\n23,0\n')
    context = freeze_feature_context(dataset, 'Y')
    monkeypatch.setattr(evaluation, 'active_plan', lambda: {'feature_context': context, 'y_column': 'Y'})
    agent = AsyncMock()
    monkeypatch.setattr(board, 'call_agent', agent)
    monkeypatch.setattr(board, 'call_board_tool', AsyncMock(return_value={'questions': []}))
    asyncio.run(board.questions_for_wave(None, {'hypothesis': 'a', 'hypothesis2': 'b'},
                                        {'question': []}, run_tag='new', wave=0, want=2))
    assert {call.args[0] for call in agent.call_args_list} == {'a', 'b'}
    for call in agent.call_args_list:
        assert 'AVAILABLE PREDICTORS' not in call.args[1]
        assert 'body mass index (BMI)' not in call.args[1]
        assert 'BMI' not in call.args[1]
        assert 'lookup_predictor_catalog' not in call.args[1]
        assert json.loads(call.args[1])['origin_run'] == 'new'
