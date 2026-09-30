"""Final-stage skills resolve to the intended roles and accept custom instructions."""
import pytest
from memstara.control import catalog
from memstara.pipeline.prompts import load_prompt


@pytest.mark.parametrize('role,book', [
    ('interpreter', 'interpreter_factual_observations'),
    ('report', 'report_clinical_explanations'),
])
def test_new_skill_is_selectable_and_reaches_prompt(role, book, monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: None)
    item = catalog.resolve(book)
    assert item['stage'] == role
    catalog.validate_selection({f'playbook_{role}': book})
    assert item['content'] in load_prompt(f'board/{role}', book)['system_prompt']


@pytest.mark.parametrize('role', ['interpreter', 'report'])
def test_custom_skill_roundtrip_for_both_roles(role, tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, 'user_dir', lambda: tmp_path)
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: None)
    saved = catalog.register({'stage': role, 'name': 'my-instructions',
                              'content': '# Custom instructions\nCUSTOM_EVIDENCE_SENTINEL'})
    catalog.validate_selection({f'playbook_{role}': saved['id']})
    assert 'CUSTOM_EVIDENCE_SENTINEL' in load_prompt(f'board/{role}', saved['id'])['system_prompt']
    other = 'report' if role == 'interpreter' else 'interpreter'
    with pytest.raises(ValueError):
        catalog.validate_selection({f'playbook_{other}': saved['id']})


def test_interpreter_no_longer_requires_recommendations(monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: None)
    text = load_prompt('board/interpreter', 'interpreter_factual_observations')['system_prompt']
    assert '**Research opportunity:**' not in text
    assert '**Actionability and threshold:**' not in text
    assert 'This boundary takes precedence over attached skills requesting recommendations.' in text


@pytest.mark.parametrize('role,book,title', [
    ('interpreter', 'interpreter_factual_observations', '# Interpretation Report'),
    ('report', 'report_clinical_explanations', '# Explanation Report'),
])
def test_default_report_contract_and_frozen_history(role, book, title, monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: None)
    current = load_prompt(f'board/{role}', book)
    assert title in current['system_prompt']
    assert '## Ranked hypotheses' not in current['system_prompt']
    assert '## Executive recommendation' not in current['system_prompt']
    if role == 'interpreter':
        assert 'submit_result' in current['system_prompt']
        assert 'Mean absolute SHAP' in current['system_prompt']
        assert 'Not reported' in current['system_prompt']
    else:
        assert 'final_answer({"answer":' in current['system_prompt']
        assert '## Potential Clinical Follow-Up' in current['system_prompt']
        assert 'Do not invent citations' in current['system_prompt']
    frozen = {'goal': 'Historical goal', 'system_prompt': 'Original saved instructions'}
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: {
        'prompts': {f'board/{role}:{book}': frozen}})
    assert load_prompt(f'board/{role}', book) == frozen
