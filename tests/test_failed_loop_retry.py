# This test imports local code from ../src/memstara/combinations.py and
# ../src/memstara/control/retry.py.
# Cases include "retry preserves source and starts at failed ordinal" and "exploration retry
# resumes existing execution".
# Some cases replace workspace.configuration and catalog.resolve with test doubles; follow those
# substitutions when interpreting the assertions.
"""A retry preserves evidence and original ordinals instead of replaying completed loops."""
import json

import pytest

from memstara.control.retry import configuration_for_retry


@pytest.fixture
def source(tmp_path):
    documents = {
        'pipeline_status.json': {'status': 'failed', 'loop': 6},
        'resume_arguments.json': {'pipeline_id': 'p', 'run_tag': 'r', 'waves': 10,
                                  'research_input_id': 'dataset'},
        'config.json': {},
        'iteration_outcomes.json': {**{str(i): {'outcome': 'completed'} for i in range(1, 6)},
                                    '6': {'outcome': 'blocked'}},
    }
    for name, value in documents.items():
        (tmp_path / name).write_text(json.dumps(value))
    return {'run_dir': str(tmp_path), 'run_tag': 'r'}, {'research_input_id': 'dataset', 'waves': 10}


def test_retry_preserves_source_and_starts_at_failed_ordinal(source):
    from pathlib import Path
    record, config = source
    before = {p.name: p.read_bytes() for p in Path(record['run_dir']).iterdir()}
    retry = configuration_for_retry(record, config, 'p')
    assert retry['_retry_from_loop'] == 6
    assert retry['waves'] == 10
    assert retry['_retry_source_run'] == 'r'
    assert config == {'research_input_id': 'dataset', 'waves': 10}
    assert before == {p.name: p.read_bytes() for p in Path(record['run_dir']).iterdir()}


def test_retry_carries_original_seed_schedule_and_rejects_missing_record(source):
    from pathlib import Path
    from memstara.seed_schedule import create, VERSION
    record, config = source
    root = Path(record['run_dir'])
    frozen = {'seed_policy': VERSION, 'seed_schedule': create(1, 10, 'shared_replicates'),
              'dataset_sha256': 'original-data', 'y_column': 'outcome'}
    (root / 'config.json').write_text(json.dumps(frozen))
    retry = configuration_for_retry(record, config, 'p')
    assert retry['_retry_seed_schedule'] == {k: frozen[k] for k in
                                            ('seed_schedule', 'dataset_sha256', 'y_column')}
    assert retry['_retry_from_loop'] == 6
    frozen.pop('seed_schedule')
    (root / 'config.json').write_text(json.dumps(frozen))
    with pytest.raises(ValueError, match='seed schedule is missing'):
        configuration_for_retry(record, config, 'p')


@pytest.mark.parametrize('change', ['source', 'owner', 'earlier', 'missing', 'completed'])
def test_retry_rejects_unconfirmed_or_changed_source(source, change):
    from pathlib import Path
    record, config = source
    root = Path(record['run_dir'])
    owner = 'p'
    if change == 'source':
        config['research_input_id'] = 'other'
    elif change == 'owner':
        owner = 'other'
    elif change == 'earlier':
        path = root / 'iteration_outcomes.json'
        value = json.loads(path.read_text())
        value['3']['outcome'] = 'blocked'
        path.write_text(json.dumps(value))
    elif change == 'missing':
        (root / 'config.json').unlink()
    else:
        (root / 'pipeline_status.json').write_text('{"status":"completed","loop":6}')
    with pytest.raises(ValueError):
        configuration_for_retry(record, config, owner)


def test_workspace_retry_uses_latest_owned_run_and_guards_stale_click(source, tmp_path, monkeypatch):
    from pathlib import Path
    from memstara.control.workspace import PipelineWorkspace

    record, config = source

    class Manager:
        def __init__(self, key):
            self.key = key

        def running(self):
            return None

        def finished(self):
            return [record]

    workspace = PipelineWorkspace(tmp_path / 'workspace.json', Manager)
    item = workspace.mutate({'action': 'add'})
    workspace.items[0]['configuration'].update(config)
    monkeypatch.setattr(workspace, 'configuration', lambda value: dict(value))
    path = Path(record['run_dir']) / 'resume_arguments.json'
    saved = json.loads(path.read_text())
    saved['pipeline_id'] = item['id']
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='history changed'):
        workspace.start(item['id'], lambda *_: pytest.fail('Must not launch'),
                        mode='retry', expected_run_tag='stale')
    result = workspace.start(item['id'], lambda manager, entry: entry['configuration'],
                             mode='retry', expected_run_tag='r')
    assert result['_retry_from_loop'] == 6
    assert result['waves'] == 10


def test_retry_restores_cli_json_settings_as_request_objects(source):
    from pathlib import Path
    record, config = source
    path = Path(record['run_dir']) / 'resume_arguments.json'
    saved = json.loads(path.read_text())
    values = {'evaluation': {}, 'ml_overrides': {}, 'controlled_comparison': {}, 'baseline_columns': []}
    config.update(values)
    saved.update({key: json.dumps(value) for key, value in values.items()})
    path.write_text(json.dumps(saved))
    retry = configuration_for_retry(record, config, 'p')
    assert {key: retry[key] for key in values} == values


def test_interrupted_loop_retry_preserves_completed_loops_and_evidence(source):
    from pathlib import Path
    record, config = source
    root = Path(record['run_dir'])
    (root / 'pipeline_status.json').write_text('{"status":"interrupted"}')
    path = root / 'iteration_outcomes.json'
    outcomes = json.loads(path.read_text())
    outcomes['6']['outcome'] = 'interrupted'
    path.write_text(json.dumps(outcomes))
    before = {p.name:p.read_bytes() for p in root.iterdir()}
    retry = configuration_for_retry(record, config, 'p')
    assert retry['_retry_from_loop'] == 6
    assert before == {p.name:p.read_bytes() for p in root.iterdir()}
    outcomes['5']['outcome'] = 'interrupted'
    path.write_text(json.dumps(outcomes))
    with pytest.raises(ValueError, match='unique interrupted'):
        configuration_for_retry(record, config, 'p')


def test_retry_preserves_frozen_explanation_length(source):
    from pathlib import Path
    record, config = source
    (Path(record['run_dir']) / 'config.json').write_text(json.dumps({'explanation_words': 375}))
    result = configuration_for_retry(record, {**config, 'explanation_words': 900}, 'p')
    assert result['explanation_words'] == 375


@pytest.fixture
def changed_pending_skill(source, monkeypatch):
    from pathlib import Path
    from memstara.combinations import build_plan, DEFAULT_SKILLS
    from memstara.control import catalog

    record, config = source
    choices = {stage: [skill] for stage, skill in DEFAULT_SKILLS.items()}
    choices['hypothesis'] = ['addiction-psychiatric', 'hiv-okf-whole-graph']
    plan = build_plan(choices, 5, execution_order='pipeline_replicates_first')
    root = Path(record['run_dir'])
    (root / 'config.json').write_text(json.dumps({'combination_plan': plan}))
    original_resolve = catalog.resolve
    changed = {'hiv-okf-whole-graph'}

    def resolve(name):
        item = dict(original_resolve(name))
        if name in changed:
            item.update(hash='f' * 64, title=item['title'] + ' revised')
        return item

    monkeypatch.setattr(catalog, 'resolve', resolve)
    return record, config, root, plan, changed


def test_updated_skill_retry_is_explicit_preserves_source_and_schedule(changed_pending_skill):
    from memstara.combinations import loop_flavors
    record, config, root, plan, _ = changed_pending_skill
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    with pytest.raises(ValueError, match='skill versions changed'):
        configuration_for_retry(record, config, 'p')
    result = configuration_for_retry(record, config, 'p', updated_skills=True)
    assert result['_retry_from_loop'] == 6
    revised = result['_retry_combination_plan']
    assert result['_retry_skill_updates'][0]['before'] == plan['skills']['hypothesis'][1]
    assert result['_retry_skill_updates'][0]['after']['hash'] == 'f' * 64
    for loop in range(1, 11):
        old, new = loop_flavors(plan, loop), loop_flavors(revised, loop)
        assert (old['combination'], old['repetition']) == (new['combination'], new['repetition'])
        if loop < 6:
            assert old == new
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}


@pytest.mark.parametrize('kind', ['previous_hypothesis', 'data', 'unchanged'])
def test_updated_skill_retry_rejects_other_design_changes(changed_pending_skill, kind):
    record, config, _, plan, changed = changed_pending_skill
    if kind == 'previous_hypothesis':
        changed.add('addiction-psychiatric')
        message = 'before the retry boundary'
    elif kind == 'data':
        changed.add(plan['skills']['data'][0]['id'])
        message = 'Only pending hypothesis'
    else:
        changed.clear()
        message = 'No pending hypothesis'
    with pytest.raises(ValueError, match=message):
        configuration_for_retry(record, config, 'p', updated_skills=True)


def test_selective_retry_updates_only_data_and_preserves_completed_rows(changed_pending_skill):
    record, config, root, plan, changed = changed_pending_skill
    changed.clear()
    changed.add(plan["skills"]["data"][0]["id"])
    outcomes = {str(i): {"outcome": "blocked" if i in (2, 8) else "completed"} for i in range(1, 11)}
    (root / "iteration_outcomes.json").write_text(json.dumps(outcomes))
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    result = configuration_for_retry(record, config, "p", incomplete=True, updated_data_skills=True)
    assert result["_retry_loops"] == [2, 8]
    change, = result["_retry_skill_updates"]
    assert change["before"] == plan["skills"]["data"][0]
    assert change["after"] == result["_retry_combination_plan"]["skills"]["data"][0]
    assert change["stage"] == "data"
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}
    changed.add("hiv-okf-whole-graph")
    with pytest.raises(ValueError, match="Only pending data"):
        configuration_for_retry(record, config, "p", incomplete=True, updated_data_skills=True)


def test_updated_skill_retry_accepts_stopped_durable_pause_only(changed_pending_skill):
    record, config, root, _, _ = changed_pending_skill
    (root / 'pipeline_status.json').unlink()
    outcomes = json.loads((root / 'iteration_outcomes.json').read_text())
    outcomes['6']['outcome'] = 'interrupted'
    (root / 'iteration_outcomes.json').write_text(json.dumps(outcomes))
    (root / 'pause.request').touch()
    (root / 'progress.json').write_text(json.dumps({'exploration': {'outcome': 'running'}}))
    with pytest.raises(ValueError):
        configuration_for_retry(record, config, 'p', updated_skills=True)
    (root / 'progress.json').write_text(json.dumps({'exploration': {'outcome': 'interrupted'}}))
    result = configuration_for_retry(record, config, 'p', updated_skills=True)
    assert result['_retry_from_loop'] == 6
    (root / 'pause.request').unlink()
    with pytest.raises(ValueError):
        configuration_for_retry(record, config, 'p', updated_skills=True)


def test_ordinary_retry_after_code_fix_accepts_stopped_pause_without_changing_skills(source):
    from pathlib import Path
    record, config = source
    root = Path(record['run_dir'])
    (root / 'pipeline_status.json').unlink()
    outcomes = json.loads((root / 'iteration_outcomes.json').read_text())
    outcomes['6']['outcome'] = 'interrupted'
    (root / 'iteration_outcomes.json').write_text(json.dumps(outcomes))
    (root / 'pause.request').touch()
    (root / 'progress.json').write_text(json.dumps({'exploration': {'outcome': 'interrupted'}}))
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    result = configuration_for_retry(record, config, 'p')
    assert result['_retry_from_loop'] == 6 and '_retry_skill_updates' not in result
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}
    (root / 'progress.json').write_text(json.dumps({'exploration': {'outcome': 'running'}}))
    with pytest.raises(ValueError):
        configuration_for_retry(record, config, 'p')
    (root / 'pause.request').unlink()
    with pytest.raises(ValueError):
        configuration_for_retry(record, config, 'p')

@pytest.mark.parametrize("kind", ["hypothesis_exploration_interrupted", "matcher_technical_error"])
def test_exploration_retry_resumes_existing_execution(source, tmp_path, monkeypatch, kind):
    from pathlib import Path
    from unittest.mock import Mock
    from memstara.control.workspace import PipelineWorkspace

    record, config = source
    (Path(record["run_dir"]) / "pipeline_status.json").write_text(json.dumps({"status": "incomplete", "recovery_kind": kind}))
    manager = Mock()
    manager.running.return_value = None
    manager.finished.return_value = [record]
    workspace = PipelineWorkspace(tmp_path / "workspace.json", lambda _: manager)
    item = workspace.mutate({"action": "add"})
    monkeypatch.setattr(workspace, "configuration", lambda value: config)
    result = workspace.start(item["id"], lambda *_: pytest.fail("Started a new execution"),
                             mode="retry_incomplete", expected_run_tag=record["run_tag"])
    manager.pause.assert_called_once_with(record["run_tag"], False)
    assert result == manager.pause.return_value
