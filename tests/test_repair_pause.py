# This test imports local code from ../src/memstara/pipeline/checkpoint.py and
# ../src/memstara/pipeline/repair_pause.py.
# Cases include "changing candidates pause restart and commit response loss" and "unacknowledged
# pause cannot continue and old configs keep policy".
"""Changing failed candidates cannot bypass a durable same-item review pause."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from memstara.pipeline.checkpoint import atomic_json
from memstara.pipeline.executable_question import seed
from memstara.pipeline.question_regeneration import until_saved
from memstara.pipeline.repair_pause import DEFAULT, review_if_due


def freeze(root):
    atomic_json(root / 'config.json', {'repair_pause_policy': DEFAULT})


def candidate(number):
    return {'question_id': number, 'text': f'candidate {number}',
            'question_contract': {'predictor_concepts': [f'measure {number}']}}


@pytest.mark.asyncio
async def test_changing_candidates_pause_restart_and_commit_response_loss(tmp_path):
    freeze(tmp_path)
    identity = {'run_tag': 'r', 'config_hash': 'h', 'trial': 106, 'wave': 106}
    saved = []
    async def present(): return bool(saved)
    async def answer(question, attempt):
        if question['question_id'] == 6:
            saved.append(question['question_id'])
            raise ConnectionError('Response lost after committed task')
        return 'No mapping'
    async def regenerate(rejected, reason): return candidate(len(rejected) + 1)
    async def wait():
        if (tmp_path / 'pause.request').exists(): raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await seed(candidate(1), root=tmp_path, identity=identity, present=present,
                   answer=answer, regenerate=regenerate, wait=wait, attempts=None)
    path = tmp_path / 'question_mapping_recovery/trial-106.json'
    state = json.loads(path.read_text())
    assert state['attempt'] == 5 and state['status'] == 'waiting_for_review'
    assert not saved
    assert json.loads((tmp_path / 'iteration_outcomes.json').read_text())['107']['outcome'] == 'running'
    # Fresh controller after acknowledged Resume must not pause again or reset attempts.
    (tmp_path / 'pause.request').unlink()
    result = await seed(candidate(1), root=tmp_path, identity=identity, present=present,
                        answer=answer, regenerate=regenerate, wait=wait, attempts=None)
    assert result['question_id'] == 6 and saved == [6]
    repeat = AsyncMock(side_effect=AssertionError('Completed task was repeated'))
    await seed(candidate(1), root=tmp_path, identity=identity, present=present,
               answer=repeat, regenerate=repeat, attempts=None)
    repeat.assert_not_called()


@pytest.mark.asyncio
async def test_empty_question_rounds_stop_even_when_feedback_changes(tmp_path, monkeypatch):
    freeze(tmp_path)
    monkeypatch.setattr('memstara.pipeline.question_regeneration.retry_delay', AsyncMock())
    calls = 0
    async def operation():
        nonlocal calls
        calls += 1
        atomic_json(tmp_path / 'question_repair_0_writer.json',
                    {'run_tag':'r', 'config_hash':'h', 'response':{'rejected':[{'code':f'changed-{calls}'}]}})
        return [], False
    async def wait():
        if (tmp_path / 'pause.request').exists(): raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await until_saved(operation, root=tmp_path, wave=0, run_tag='r', config_hash='h',
                          pause_repeated=True, wait=wait)
    assert calls == 3
    assert (tmp_path / 'pause.request').exists()


@pytest.mark.asyncio
async def test_unacknowledged_pause_cannot_continue_and_old_configs_keep_policy(tmp_path):
    state = {'attempt': 5}
    path = tmp_path / 'state.json'
    atomic_json(tmp_path / 'config.json', {})
    await review_if_due(tmp_path, {'wave':0}, state, path, kind='mapping_candidates', count=5)
    assert not path.exists()
    freeze(tmp_path)
    with pytest.raises(RuntimeError, match='not acknowledged'):
        await review_if_due(tmp_path, {'wave':0}, state, path, kind='mapping_candidates', count=5, wait=AsyncMock())
    assert (tmp_path / 'pause.request').exists()
