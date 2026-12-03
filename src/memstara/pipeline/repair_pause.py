# To trace how this module is used, follow its import in snapshot.py and executable_question.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_repair_pause.py.
"""Frozen operational review intervals; never skip an unfinished research item."""
import json
from pathlib import Path

from memstara.pipeline.checkpoint import atomic_json

VERSION = 'same_item_review_interval_v1'
DEFAULT = {'version': VERSION, 'mapping_candidates': 5, 'empty_question_rounds': 3}


# For a worked input to review_if_due(), see
# test_unacknowledged_pause_cannot_continue_and_old_configs_keep_policy in
# ../../../tests/test_repair_pause.py.
async def review_if_due(root, identity, state, path, *, kind, count, wait=None):
    root = Path(root)
    config = root / 'config.json'
    if not config.exists():
        return
    policy = json.loads(config.read_text()).get('repair_pause_policy')
    if policy is None:
        return  # Historical checkpoints keep their frozen operational policy.
    limit = policy.get(kind)
    if policy.get('version') != VERSION or type(limit) is not int or limit < 1:
        raise ValueError('Invalid frozen repair pause policy')
    reviewed = state.get('reviewed_attempts', 0)
    if count - reviewed < limit:
        return
    from memstara.pipeline.continuation_review import record
    from memstara.pipeline.exploration import record_round, write_progress
    marker = root / 'pause.request'
    # An existing pending review with a removed marker was acknowledged by Resume.
    if state.get('pending_review_attempt') != count:
        marker.touch(mode=0o600, exist_ok=True)
        state.update(status='waiting_for_review', pending_review_attempt=count)
        atomic_json(path, state)
        record(root, identity, 'repair_review_required', kind=kind, attempts=count,
               interval=limit, decision='pause_same_item',
               reason='No persisted work within the frozen review interval. '
                      'This is an operational pause, not a finding of scientific impossibility.')
        record_round(root, identity['wave'] + 1, 'running', 'Repair review required; no item was skipped.')
        write_progress(root, identity['wave'] + 1, 'hypothesis')
    if marker.exists():
        if wait is not None:
            await wait()
        else:
            from memstara.pipeline.exploration import ExecutionGate
            await ExecutionGate(root).wait()
    if marker.exists():
        raise RuntimeError('Repair review was not acknowledged; refusing another model call')
    state.update(reviewed_attempts=count, status='regenerating')
    state.pop('pending_review_attempt', None)
    atomic_json(path, state)
    record(root, identity, 'repair_review_acknowledged', attempts=count, decision='retry_same_item')
