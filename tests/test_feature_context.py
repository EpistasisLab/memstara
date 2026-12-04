# This test imports local code from ../src/memstara/evaluation.py and
# ../src/memstara/pipeline/board.py.
# Some cases replace evaluation.active_plan and board.call_agent with test doubles; follow those
# substitutions when interpreting the assertions.
"""Freeze eligibility for validation without injecting it into concept generation."""
import json

import pytest

from memstara.pipeline.feature_context import freeze_feature_context


def test_header_only_context_preserves_exact_names_and_matcher_meanings(tmp_path, coded_column_profile):
    dataset = tmp_path / 'cohort.csv'
    dataset.write_text('DX__I10__Essential hypertension,"LAB__HDL CHOLESTEROL, DIRECT",Y\nPRIVATE_PATIENT_VALUE,99,1\n')
    context = freeze_feature_context(dataset, 'Y')
    assert context['features'] == [
        {'column': 'DX__I10__Essential hypertension', 'meaning': 'Essential hypertension (I10)', 'kind': 'diagnosis'},
        {'column': 'LAB__HDL CHOLESTEROL, DIRECT', 'meaning': 'HDL CHOLESTEROL, DIRECT lab test', 'kind': 'lab'},
    ]
    assert 'PRIVATE_PATIENT_VALUE' not in json.dumps(context)
    assert 'column names and any study-supplied metadata' in context['meaning_source']


def test_missing_target_and_empty_predictors_fail_closed(tmp_path):
    dataset = tmp_path / 'cohort.csv'
    dataset.write_text('Y\n1\n')
    with pytest.raises(ValueError, match='No predictors'):
        freeze_feature_context(dataset, 'Y')
    with pytest.raises(ValueError, match='configured target'):
        freeze_feature_context(dataset, 'absent')
