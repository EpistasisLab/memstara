# This test imports local code from ../src/memstara/corpus_skills.py and
# ../src/memstara/control/catalog.py.
# Cases include "corpus profiles have distinct specialties and random" and "hiv explanations are
# selectable and heart failure is rejected".
# Some cases replace research.load with test doubles; follow those substitutions when interpreting
# the assertions.
"""Offline corpus-to-catalog-to-request-to-prompt checks; no inference."""
from pathlib import Path

import pytest

from memstara.corpus_skills import PROFILES, corpus_profile
from memstara.control.catalog import catalog
from memstara.control.request import build_argv
from memstara.pipeline.prompts import load_prompt
from memstara.research_inputs import validate_skills


def profile(scope):
    return {'configuration': {'skill_profile': scope, 'name': 'Arbitrary name', 'knowledge_mode': 'okf', 'data_mode': 'dataset',
                              'target': {'column': 'outcome', 'description': 'Test outcome'}},
            'knowledge': {'hashes': {'index.md': 'same-test-digest'}}}


@pytest.mark.parametrize('scope', ['hiv', 'heart_failure'])
def test_corpus_profiles_have_distinct_specialties_and_random(scope):
    assert corpus_profile(profile(scope)) == scope
    from memstara.corpus_skills import menu_bindings
    selected = menu_bindings()["profiles"][scope]["hypothesis"]
    assert len(selected) == 4
    validate_skills({"hypothesis": selected}, profile(scope))
    for name in selected:
        item = next(item for item in catalog(include_hidden=True) if item['id'] == name)
        assert item['stage'] == 'hypothesis'
        assert item['content'].strip() in load_prompt('board/hypothesis', playbook=name)['system_prompt']


@pytest.mark.parametrize('scope,wrong', [('hiv', 'heart_failure'), ('heart_failure', 'hiv')])
def test_assigned_skills_independent_of_corpus_for_single_and_combination_requests(scope, wrong, monkeypatch):
    import memstara.research_inputs as research
    monkeypatch.setattr(research, 'load', lambda identifier: profile(scope))
    monkeypatch.setattr('memstara.stage_models.deployment_profiles', lambda: {})
    for role in ('QUESTION', 'HYPOTHESIS', 'DATA', 'ML', 'INTERPRETATION', 'EXPLANATION'):
        monkeypatch.setenv(f'MEMSTARA_{role}_PROVIDER', 'openai')
        monkeypatch.setenv(f'MEMSTARA_{role}_MODEL', 'fixture')
    names = [item['id'] for item in catalog()]
    correct = PROFILES[scope]['hypothesis'][0]
    request = {'research_input_id': 'a' * 32, 'provider': 'openai', 'model': 'fixture',
               'playbook_hypothesis': correct, 'playbook_explanation': 'shared-hiv'}
    assert correct in build_argv(request, [], names, ['hypothesis', 'report'])
    bad = PROFILES[wrong]['hypothesis'][0]
    assert bad in build_argv({**request, 'playbook_hypothesis': bad}, [], names, ['hypothesis', 'report'])
    validate_skills({'hypothesis': [correct, bad, 'random_features']}, profile(scope))


def test_profile_binding_uses_actual_index_not_a_study_name_or_target(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENTIC_OKF_BUNDLE_DIR', str(tmp_path / 'HIV-HeartFailure'))
    assert corpus_profile() == 'general'
    assert corpus_profile({'configuration': {'name': 'HIV', 'knowledge_mode': 'okf', 'data_mode': 'dataset',
                              'target': {'column': 'outcome', 'description': 'Test outcome'}},
                           'knowledge': {'hashes': {'index.md': 'unknown'}}}) == 'general'
    assert corpus_profile(profile('hiv'), knowledge_mode='llm_only') == 'hiv'
    corpus = Path(__file__).resolve().parents[1] / 'examples/heart-failure/okf'
    monkeypatch.setenv('AGENTIC_OKF_BUNDLE_DIR', str(corpus))
    assert corpus_profile() == 'general'
    validate_skills({'hypothesis': PROFILES['heart_failure']['hypothesis']})
    validate_skills({'hypothesis': PROFILES['hiv']['hypothesis']})


def test_registered_custom_hypothesis_is_available_for_every_source(tmp_path, monkeypatch):
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path))
    from memstara.control.catalog import register
    custom = register({'stage': 'hypothesis', 'name': 'custom', 'content': '# Custom'})
    validate_skills({'hypothesis': [custom['id']]}, profile('hiv'))
    validate_skills({'hypothesis': [custom['id']]}, knowledge_mode='llm_only')


def test_general_explanation_is_available_for_each_corpus():
    for scope in ['hiv', 'heart_failure']:
        assert load_prompt('board/report', playbook='report_general')['system_prompt']
        validate_skills({'hypothesis': ['hypothesis_general'], 'report': ['report_general']}, profile(scope))


def test_hiv_explanations_are_selectable_and_heart_failure_is_rejected(monkeypatch):
    scope = 'hiv'
    import memstara.research_inputs as research
    monkeypatch.setattr(research, 'load', lambda identifier: profile(scope))
    monkeypatch.setattr('memstara.stage_models.deployment_profiles', lambda: {})
    for role in ('QUESTION', 'HYPOTHESIS', 'DATA', 'ML', 'INTERPRETATION', 'EXPLANATION'):
        monkeypatch.setenv(f'MEMSTARA_{role}_PROVIDER', 'openai')
        monkeypatch.setenv(f'MEMSTARA_{role}_MODEL', 'fixture')
    rows = {row['id']: row for row in catalog()}
    reports = PROFILES[scope]['report']
    assert len(reports) == 2
    from memstara.corpus_skills import menu_bindings
    assert len(menu_bindings()['profiles']['hiv']['hypothesis']) * 2 * 2 * 2 * len(reports) == 64
    for name in reports:
        assert rows[name]['stage'] == 'report'
        assert rows[name]['content'].strip() in load_prompt('board/report', playbook=name)['system_prompt']
        request = {'research_input_id': 'a' * 32, 'playbook_hypothesis': PROFILES[scope]['hypothesis'][0],
                   'playbook_explanation': name}
        assert name in build_argv(request, [], list(rows), ['hypothesis', 'report'])
    with pytest.raises(ValueError, match='disabled for new execution'):
        validate_skills({'report': ['shared-heart-failure-cardiovascular']}, profile(scope))
    validate_skills({'report': reports}, profile(scope), knowledge_mode='llm_only')


@pytest.mark.parametrize('scope,expected,other', [
    ('hiv', ('sdoh-v2-AI', 'shared-hiv'), ('heart-failure-cardiovascular', 'report_general')),
    ('heart_failure', ('heart-failure-cardiovascular', 'report_general'), ('sdoh-v2-AI', 'shared-hiv')),
    ('general', ('hypothesis_general', 'report_general'), ('sdoh-v2-AI', 'shared-addiction')),
])
def test_new_design_skills_match_the_registered_source(monkeypatch, scope, expected, other):
    from memstara.control.catalog import validate_new_design
    from memstara.corpus_skills import menu_bindings, with_default_hypothesis
    monkeypatch.setattr('memstara.research_inputs.load', lambda _: profile(scope))
    form = {'research_input_id': 'fixture'}
    offered = menu_bindings()['profiles'][scope]
    for stage, field, selected, rejected in zip(
        ('hypothesis', 'report'), ('playbook_hypothesis', 'playbook_explanation'), expected, other
    ):
        assert selected in offered[stage] and rejected not in offered[stage]
        validate_new_design({**form, field: selected})
        for choice in ({field: rejected}, {'combination_skills': {stage: [rejected]}}):
            with pytest.raises(ValueError, match='offered for this research input'):
                validate_new_design({**form, **choice})
    defaults = with_default_hypothesis({**form, 'combination_skills': {'hypothesis': [], 'report': []}})
    assert defaults['combination_skills'] == {stage: offered[stage][:1] for stage in ('hypothesis', 'report')}
    validate_new_design(defaults)


def test_general_report_is_used_when_study_specialists_are_unavailable(tmp_path, monkeypatch):
    from memstara.corpus_skills import menu_bindings, with_default_hypothesis
    monkeypatch.setenv('MEMSTARA_SPECIALIST_SKILLS_DIR', str(tmp_path))
    monkeypatch.setattr('memstara.research_inputs.load', lambda _: profile('hiv'))
    assert menu_bindings()['profiles']['hiv']['report'] == ['report_general']
    form = {'research_input_id': 'fixture', 'combination_skills': {'report': []}}
    assert with_default_hypothesis(form)['combination_skills']['report'] == ['report_general']


def test_archived_files_are_historical_regardless_of_filename(tmp_path, monkeypatch):
    from memstara.control import catalog as library
    from memstara.pipeline import prompts
    monkeypatch.setattr(prompts, 'AGENT_GUIDANCE_DIR', tmp_path)
    skills = tmp_path / 'data_agent/skills'
    for subdir in ('not_used', 'study/archived_skills', 'study/archived_skills/not_used'):
        folder = skills / subdir
        folder.mkdir(parents=True)
        (folder / 'old-draft.md').write_text('# An archived draft')
        (folder / 'active.md').write_text('# An old revision')
    (skills / 'active.md').write_text('# Current revision')
    assert [path.stem for _, path in prompts.project_playbooks()] == ['active']
    assert len([p for _, p in prompts.project_playbooks(include_archived=True) if p.stem == 'active']) == 1
    assert library.resolve('active')['content'] == '# Current revision'
    assert library.resolve('old-draft')['content'] == '# An archived draft'
    assert 'old-draft' not in {item['id'] for item in library.catalog()}
    with pytest.raises(ValueError, match='offered for this research input'):
        library.validate_new_design({'playbook_data': 'old-draft'})


def test_legacy_study_uses_explicit_installation_profile_without_changing_its_record(tmp_path, monkeypatch):
    import json
    monkeypatch.setenv('MEMSTARA_INPUTS_DIR', str(tmp_path))
    dataset = '/data/study.csv'
    (tmp_path / 'app-selection.json').write_text(json.dumps({'dataset_skill_profiles': {dataset: 'hiv'}}))
    record = {'configuration': {'dataset_path': dataset}}
    assert corpus_profile(record) == 'hiv'
    assert record == {'configuration': {'dataset_path': dataset}}
    assert corpus_profile({'configuration': {'dataset_path': '/other/study.csv'}}) == 'general'
    assert corpus_profile({'configuration': {'dataset_path': dataset, 'skill_profile': 'general'}}) == 'general'
