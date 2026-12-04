# This test imports local code from ../src/memstara/corpus_skills.py and
# ../src/memstara/pipeline/board.py.
# Cases include "only available supplied explanations visible" and "retired explanation stays
# readable but cannot be selected".
# Some cases replace catalog.specialist_dir with test doubles; follow those substitutions when
# interpreting the assertions.
"""Disabled Explanation choices are readable history, not executable experiments."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from memstara.control import catalog
from memstara.pipeline import prompts


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, 'specialist_dir', lambda stage: tmp_path)
    monkeypatch.setenv('MEMSTARA_USER_SKILLS_DIR', str(tmp_path / 'users'))
    for filename, stage, _ in catalog.SPECIALIST_SKILLS.values():
        if stage != 'report':
            continue
        (tmp_path / filename).write_text('# Synthetic shared expert\nExplain measured results.')
    presenter = tmp_path / 'presenter.md'
    presenter.write_text('# Synthetic presenter\nReport metrics.')
    monkeypatch.setenv('MEMSTARA_RESULTS_SKILL_PATH', str(presenter))
    monkeypatch.delenv('MEMSTARA_RUN_CONFIG', raising=False)


def test_only_available_supplied_explanations_visible(shared):
    assert {i['id'] for i in catalog.catalog() if i['stage'] == 'report'} == {
        'report_general', 'shared-hiv', 'shared-addiction'}
    for name in catalog.FINAL_STAGE_SKILLS['report']:
        catalog.validate_selection({'playbook_explanation': name})


@pytest.mark.parametrize('name', sorted(prompts.DISABLED_EXPLANATION_SKILLS))
def test_disabled_skills_remain_readable_but_cannot_launch(shared, name):
    assert catalog.resolve(name)['stage'] == 'report'
    assert prompts.load_prompt('board/report', name)['system_prompt']
    with pytest.raises(ValueError, match='disabled for new execution'):
        catalog.validate_selection({'playbook_explanation': name})


@pytest.mark.parametrize('combination', [False, True])
@pytest.mark.parametrize('mode', ['dataset', 'proposal'])
def test_board_rejects_disabled_skill_before_execution(tmp_path, combination, mode):
    from memstara.pipeline.board import run
    args = SimpleNamespace(data_mode=mode, playbook_explanation='' if combination else 'report_evidence',
                           combination_plan=json.dumps({'skills': {'report': [{'id': 'report_evidence'}]}})
                           if combination else '')
    with pytest.raises(ValueError, match='disabled for new execution'):
        asyncio.run(run(args, tmp_path))
    assert list(tmp_path.iterdir()) == []

@pytest.mark.parametrize('name', ['shared-heart-failure-cardiovascular', 'shared-heart-failure-comorbidity'])
def test_retired_explanation_stays_readable_but_cannot_be_selected(shared, name):
    assert catalog.resolve(name)['stage'] == 'report'
    with pytest.raises(ValueError, match='disabled for new execution'):
        catalog.validate_selection({'playbook_explanation': name})
    from memstara.corpus_skills import menu_bindings
    assert name not in menu_bindings()['profiles']['hiv']['report']
