# This test imports local code from ../src/memstara/evaluation.py and
# ../src/memstara/corpus_skills.py.
# Cases include "catalog contains both corpus profiles and general choice" and "retired hiv
# choices preserve history but reject new designs".
# Some cases replace research_inputs.visible_inputs and evaluation.active_plan with test doubles;
# follow those substitutions when interpreting the assertions.
"""Corpus-specific experiment choices preserve historical instructions."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from memstara.control import catalog
from memstara.pipeline import prompts


def test_catalog_contains_both_corpus_profiles_and_general_choice(tmp_path, monkeypatch):
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path))
    ids = {i['id'] for i in catalog.catalog() if i['stage'] == 'hypothesis'}
    assert ids == {'addiction-psychiatric-substance-use-v2-AI', 'sdoh-v2-AI',
                   'hiv-all-domains-v2-AI', 'hiv-immunology-medication-v2-AI',
                   'heart-failure-cardiovascular', 'heart-failure-metabolic-renal',
                   'heart-failure-lifestyle-social', 'heart-failure-all-categories', 'hypothesis_general'}
    for name in ids:
        catalog.validate_selection({'playbook_hypothesis': name})


def test_excluded_hiv_files_are_hidden_but_historically_resolvable(tmp_path, monkeypatch):
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path))
    visible = {item['id'] for item in catalog.catalog()}
    for name in ('hiv-psychiatric-or-substance-use', 'addiction-sdoh', 'hiv-clinical-frailty',
                 'hiv-okf-whole-graph-v3'):
        assert name not in visible
        assert catalog.resolve(name)['content'].strip()
        assert prompts.load_prompt('board/hypothesis', name)['system_prompt']

    removed_copy = 'hiv-psychiatric-or-substance-use copy'
    assert not catalog.resolve(removed_copy)
    with pytest.raises(FileNotFoundError, match='Unknown skill'):
        prompts.load_prompt('board/hypothesis', removed_copy)


@pytest.mark.parametrize('name', sorted(prompts.DISABLED_HYPOTHESIS_SKILLS))
def test_disabled_skills_preserve_files_and_historical_loading(name, monkeypatch):
    monkeypatch.delenv('MEMSTARA_RUN_CONFIG', raising=False)
    domain = "not_used" if name == "hypothesis_research" else "hiv/archived_skills/not_used"
    path = prompts.AGENT_GUIDANCE_DIR / "hypothesis_agent/skills" / domain / (name + '.md')
    before = path.read_bytes()
    assert catalog.resolve(name)['stage'] == 'hypothesis'
    assert prompts.load_prompt('board/hypothesis', name)['system_prompt']
    with pytest.raises(ValueError, match='disabled for execution'):
        catalog.validate_selection({'playbook_hypothesis': name})
    assert path.read_bytes() == before


@pytest.mark.parametrize('combination', [False, True])
def test_disabled_hypothesis_cannot_reach_execution(tmp_path, combination):
    from memstara.pipeline.board import run
    args = SimpleNamespace(playbook_hypothesis='' if combination else 'hypothesis_research',
                           combination_plan=json.dumps({'skills': {'hypothesis': [{'id': 'hypothesis_research'}]}})
                           if combination else '')
    with pytest.raises(ValueError, match='disabled for execution'):
        asyncio.run(run(args, tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_hiv_menu_offers_four_active_skills(tmp_path, monkeypatch):
    from memstara import corpus_skills, research_inputs
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path))
    monkeypatch.setattr(research_inputs, 'visible_inputs', lambda: [])
    expected = ['addiction-psychiatric-substance-use-v2-AI', 'sdoh-v2-AI', 'hiv-all-domains-v2-AI', 'hiv-immunology-medication-v2-AI']
    offered = corpus_skills.menu_bindings()['profiles']['hiv']['hypothesis']
    assert offered == expected
    hiv_folder = prompts.AGENT_GUIDANCE_DIR / "hypothesis_agent/skills/hiv"
    assert {path.stem for path in hiv_folder.glob("*.md") if not path.name.endswith("_KR.md")} == set(offered)
    # Baseline copies must never shadow the editable prompts or create duplicate IDs.
    discovered = [path for stage, path in prompts.project_playbooks()
                  if stage == "hypothesis" and path.stem in offered]
    assert sorted(discovered) == sorted(hiv_folder / (name + ".md") for name in offered)
    visible = {item['id']: item for item in catalog.catalog()}
    for name in offered:
        assert visible[name]['stage'] == 'hypothesis'
        catalog.validate_new_design({'playbook_hypothesis': name})
    catalog.validate_new_design({'combination_skills': {'hypothesis': expected}})
    profile = {'configuration': {}, 'knowledge': {'hashes': {'index.md': next(
        key for key, scope in corpus_skills.INDEX_PROFILES.items() if scope == 'hiv')}}}
    corpus_skills.validate_hypotheses({'hypothesis': expected}, profile)


def test_v3_is_separate_and_does_not_replace_frozen_v2(monkeypatch):
    from memstara import evaluation

    monkeypatch.delenv('MEMSTARA_RUN_CONFIG', raising=False)
    v2 = catalog.resolve('hiv-okf-whole-graph')
    v3 = catalog.resolve('hiv-okf-whole-graph-v3')
    assert v2['title'] == 'HIV — Whole Knowledge Graph (V2)'
    assert v3['title'] == 'HIV — Whole Knowledge Graph: Integrated Predictors (V3)'
    assert v2['hash'] != v3['hash']
    prompt = prompts.load_prompt('board/hypothesis', v3['id'])
    assert v3['content'].strip() in prompt['system_prompt']
    frozen = {'goal': 'Original saved goal', 'system_prompt': 'Original saved V2 instructions'}
    monkeypatch.setattr(evaluation, 'active_plan', lambda: {
        'prompts': {'board/hypothesis:hiv-okf-whole-graph': frozen}})
    assert prompts.load_prompt('board/hypothesis', 'hiv-okf-whole-graph') == frozen


def test_registered_medication_skill_uses_canonical_file():
    registered = prompts.AGENT_GUIDANCE_DIR / "hypothesis_agent/skills/hiv/archived_skills/hiv-medication-treatment-pathways.md"
    item = catalog.resolve('hiv-medication-treatment-pathways')
    assert item['content'] == prompts._body(registered.read_text())
    assert item['title'] == 'HIV: Medication and Treatment Pathways'
    assert item['content'].strip() in prompts.load_prompt('board/hypothesis', item['id'])['system_prompt']


@pytest.mark.parametrize('name', sorted(prompts.RETIRED_HYPOTHESIS_SKILLS))
def test_retired_hiv_choices_preserve_history_but_reject_new_designs(name, tmp_path, monkeypatch):
    from memstara import corpus_skills
    from memstara.control.workspace import PipelineWorkspace
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path))
    original = (prompts.AGENT_GUIDANCE_DIR / "hypothesis_agent/skills/hiv/archived_skills/not_used" / (name + '.md')).read_bytes()
    assert name not in prompts.playbook_names()
    assert name not in {item['id'] for item in catalog.catalog()}
    assert catalog.resolve(name)['content']
    if name == 'hiv-model-knowledge-with-graph-augmentation':
        saved = {'goal': 'Original goal', 'system_prompt': 'Original hybrid instructions'}
        monkeypatch.setattr('memstara.evaluation.active_plan', lambda: {'prompts': {f'board/hypothesis:{name}': saved}})
        assert prompts.load_prompt('board/hypothesis', name) == saved
    else:
        assert prompts.load_prompt('board/hypothesis', name)['system_prompt']
    # Reading and resuming frozen designs retains compatibility.
    catalog.validate_selection({'playbook_hypothesis': name})
    profile = {'configuration': {}, 'knowledge': {'hashes': {'index.md': next(
        key for key, scope in corpus_skills.INDEX_PROFILES.items() if scope == 'hiv')}}}
    corpus_skills.validate_hypotheses({'hypothesis': [name]}, profile)
    loaded, error = PipelineWorkspace.read_configuration({'playbook_hypothesis': name})
    assert error is None and loaded['playbook_hypothesis'] == name
    for body in ({'playbook_hypothesis': name}, {'combination_skills': {'hypothesis': [name]}}):
        with pytest.raises(ValueError, match='unavailable for new designs'):
            catalog.validate_new_design(body)
    alias = tmp_path / 'aliases.json'
    alias.write_text(json.dumps({'old-hybrid': name}))
    monkeypatch.setenv('MEMSTARA_SKILL_ALIASES_PATH', str(alias))
    with pytest.raises(ValueError, match='unavailable for new designs'):
        catalog.validate_new_design({'playbook_hypothesis': 'old-hybrid'})
    assert (prompts.AGENT_GUIDANCE_DIR / "hypothesis_agent/skills/hiv/archived_skills/not_used" / (name + '.md')).read_bytes() == original
