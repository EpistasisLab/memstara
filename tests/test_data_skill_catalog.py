# This test imports local code from ../src/memstara/control/catalog.py and
# ../src/memstara/pipeline/prompts.py.
# Cases include "catalog contains two data skills and manual split contract" and "retired
# extraction skill is unavailable".
"""Extraction is common behavior; only allocation strategies are menu choices."""
import pytest

from memstara.control.catalog import catalog, resolve, validate_selection
from memstara.pipeline.prompts import load_prompt, playbook_names


def test_catalog_contains_two_data_skills_and_manual_split_contract(tmp_path, monkeypatch):
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path))
    assert {x['id'] for x in catalog() if x['stage'] == 'data'} == {
        'data_training_heavy', 'data_balanced_stratified', 'data_manual_split'}
    assert 'data_exact_features' not in playbook_names()


def test_exact_extraction_contract_applies_without_a_selectable_skill(monkeypatch):
    monkeypatch.delenv('MEMSTARA_RUN_CONFIG', raising=False)
    for skill in ('', 'data_training_heavy', 'data_balanced_stratified', 'data_manual_split'):
        body = load_prompt('board/data', skill)['system_prompt']
        assert 'saved_columns=true' in body
        assert 'extract_saved_columns=true' in body
        assert 'The server reads the exact saved feature list and target' in body
        assert 'Omit subset_path, columns_used, and columns_missing' in body


def test_retired_extraction_skill_is_unavailable():
    assert not resolve('data_exact_features')
    with pytest.raises(ValueError):
        validate_selection({'playbook_data': 'data_exact_features'})
