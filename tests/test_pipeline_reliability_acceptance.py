# This test imports local code from ../src/memstara/pipeline/checkpoint.py and
# ../src/memstara/pipeline/exploration.py.
# Cases include "new calls recover only with acknowledged pause" and "paused gate does not poll or
# advance".
"""Acknowledged pause recovery and progress reporting boundaries."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline.checkpoint import Checkpoint, RecoveryBlocked
from memstara.pipeline.exploration import ExecutionGate, write_progress
from memstara.pipeline import paused_recovery as recovery
from test_paused_recovery import frozen


@pytest.mark.parametrize('stage,tools', [
    ('question1-1', ['okf_browse', 'propose_questions']),
    ('concept-evidence-review-1', []),
    ('hypothesis1', ['lookup_predictor_catalog', 'create_task']),
    ('hypothesis1', ['review_candidate', 'create_task']),
])
def test_new_calls_recover_only_with_acknowledged_pause(tmp_path, stage, tools):
    frozen(tmp_path)
    cp = Checkpoint(tmp_path)
    meta = recovery.metadata(tmp_path, ('agent', 'prompt'),
                             {'stage': stage, 'tools': [{'tool_name': t} for t in tools]}, '0:seed')
    assert meta['safe']
    cp.call_started('call', meta)
    with pytest.raises(RecoveryBlocked):
        Checkpoint(tmp_path, resume=True)
    recovery.paused(tmp_path, 'call', meta)
    assert Checkpoint(tmp_path, resume=True).state['calls'] == {'call': 'active'}
    bad = recovery.metadata(tmp_path, (), {'stage': stage, 'tools': [{'tool_name': 'send_email'}]}, None)
    assert not bad['safe']
    if stage.startswith('concept-evidence-review'):
        assert not recovery.metadata(tmp_path, (), {'stage': stage, 'tools': [{'tool_name': 'read_results'}]}, None)['safe']


def test_polling_does_not_advance_progress_timestamp(tmp_path):
    write_progress(tmp_path, 107, 'hypothesis', [])
    before = (tmp_path/'progress.json').read_bytes()
    write_progress(tmp_path, 107, 'hypothesis', [])
    assert (tmp_path/'progress.json').read_bytes() == before
    write_progress(tmp_path, 107, 'data', [])
    assert (tmp_path/'progress.json').read_bytes() != before


@pytest.mark.asyncio
async def test_paused_gate_does_not_poll_or_advance(tmp_path):
    gate = ExecutionGate(tmp_path)
    (tmp_path/'pause.request').touch()
    poll = AsyncMock()
    async def schedule():
        await gate.wait()
        await poll()
    pending = asyncio.create_task(schedule())
    await asyncio.sleep(.05)
    poll.assert_not_awaited()
    (tmp_path/'pause.request').unlink()
    await asyncio.wait_for(pending, 1)
    poll.assert_awaited_once()
