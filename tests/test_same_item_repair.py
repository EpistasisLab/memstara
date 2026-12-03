# This test imports local code from ../src/memstara/pipeline/repair_state.py and
# ../src/memstara/pipeline/question_repair.py.
# Cases include "bounded feedback does not embed nested history" and "rephrasing same unmapped
# concepts pauses without skipping".
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline.continuation_review import VERSION, same_item
from memstara.pipeline.executable_question import seed
from memstara.pipeline.question_regeneration import until_saved
from memstara.pipeline.repair_state import compact, MAX_FEEDBACK_BYTES, observe, attempt_context


def test_bounded_feedback_does_not_embed_nested_history():
    nested = {'question': {'text':'CURRENT'}, 'failure':'minimum not met',
              'agent_response':'한글 "\\\n' * 10000, 'previous_history':['OLD'] * 10000}
    value = compact({'rejected':[{'code':'unmapped', 'why':nested}] * 1000})
    encoded = json.dumps(value, ensure_ascii=False).encode()
    assert len(encoded) <= MAX_FEEDBACK_BYTES
    assert 'OLD' not in encoded.decode() and 'CURRENT' in encoded.decode()
    assert value['omitted_items'] >= 996 and value['truncated']


def test_latest_input_replaces_feedback_but_originals_remain(tmp_path, monkeypatch):
    from memstara.pipeline.question_repair import save_feedback, retry_instructions
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(tmp_path/'config.json'))
    plan = {'run_tag':'r', 'config_hash':'h', 'continuation_review_policy':VERSION,
            'experiment_policy':{'version':'independent_replicates_v1'}}
    for reason in ['FIRST full reason', 'SECOND full reason']:
        save_feedback(plan, 0, 'hypothesis', {'rejected':[{'code':'unmapped', 'why':reason}]})
    prompt = retry_instructions(plan, 0, 'hypothesis')
    assert 'FIRST' not in prompt and 'SECOND' in prompt
    records = [json.loads(p.read_text()) for p in (tmp_path/'continuation_review').glob('*.json')]
    saved = [r for r in records if r['event']=='validator_feedback_saved']
    assert len(saved)==2 and 'FIRST' in json.dumps(saved)


@pytest.mark.asyncio
async def test_mapping_succeeds_after_more_than_three_distinct_candidates(tmp_path):
    task = False
    invocation_ids = []
    async def present(): return task
    async def answer(q, attempt):
        nonlocal task
        invocation_ids.append(attempt_context.get())
        task = q['question_id']==5
        return 'saved' if task else 'No eligible mapping'
    async def regenerate(rejected, reason):
        number = len(rejected)+1
        return {'question_id':number, 'text':f'different question {number}'}
    result = await seed({'question_id':1,'text':'different question 1'}, root=tmp_path,
                        identity={'wave':0,'trial':0}, present=present, answer=answer,
                        regenerate=regenerate, attempts=None)
    assert result['question_id']==5
    assert len(set(invocation_ids))==len(invocation_ids) and all(invocation_ids)
    assert not attempt_context.get()
    assert not (tmp_path/'pipeline_failure.json').exists()
    assert not (tmp_path/'pause.request').exists()


@pytest.mark.asyncio
async def test_unchanged_obstacle_pauses_without_advancing_then_resumes(tmp_path):
    state = {}
    path = tmp_path/'state.json'
    identity = {'wave':4, 'trial':4}
    basis = {'failure':'No task', 'columns':['A','B']}
    await observe(tmp_path, identity, state, path, basis)
    paused = asyncio.create_task(observe(tmp_path, identity, state, path, basis))
    for _ in range(30):
        if (tmp_path/'pause.request').exists(): break
        await asyncio.sleep(0.01)
    assert not paused.done()
    assert state['status']=='waiting_for_review'
    journal = json.loads((tmp_path/'iteration_outcomes.json').read_text())
    assert set(journal)=={'5'} and journal['5']['outcome']=='running'
    (tmp_path/'pause.request').unlink()  # existing UI Resume contract
    await asyncio.wait_for(paused, 2)
    assert state['status']=='regenerating' and 'last_obstacle' not in state


@pytest.mark.asyncio
async def test_generation_more_than_three_rounds_with_changed_feedback(tmp_path, monkeypatch):
    monkeypatch.setattr('memstara.pipeline.question_regeneration.retry_delay', AsyncMock())
    n = 0
    async def operation():
        nonlocal n
        n += 1
        (tmp_path/'question_repair_0_writer.json').write_text(json.dumps({
            'run_tag':'r', 'config_hash':'h', 'response':{'rejected':[{'code':'mapping', 'why':f'changed candidate {n}'}]}}))
        return ([{'question_id':5}] if n==5 else [], False)
    questions, _ = await until_saved(operation, root=tmp_path, wave=0, run_tag='r', config_hash='h', pause_repeated=True)
    assert n==5 and questions==[{'question_id':5}]
    assert not (tmp_path/'pause.request').exists()


def test_v1_does_not_silently_adopt_v2():
    plan={'experiment_policy':{'version':'independent_replicates_v1'}, 'continuation_review_policy':'independent_review_continuation_v1'}
    assert not same_item(plan)
    plan['continuation_review_policy']=VERSION
    assert same_item(plan)


@pytest.mark.asyncio
async def test_rephrasing_same_unmapped_concepts_pauses_without_skipping(tmp_path):
    def question(number):
        return {'question_id': number, 'text': f'Different wording {number}',
                'question_contract': {'predictor_concepts': ['B', 'A'] if number == 1 else ['A', 'B'],
                                      'source_ids': ['doc']}}
    regenerate = AsyncMock(return_value=question(2))
    answer = AsyncMock(return_value='No supported mapping')
    async def wait():
        if (tmp_path/'pause.request').exists():
            raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await seed(question(1), root=tmp_path, identity={'wave':0, 'trial':0},
                   present=AsyncMock(return_value=False), answer=answer, regenerate=regenerate,
                   attempts=None, wait=wait)
    assert regenerate.await_count == 1 and answer.await_count == 4
    state = json.loads((tmp_path/'question_mapping_recovery/trial-0.json').read_text())
    assert state['status'] == 'waiting_for_review'
    assert state['rejected_ids'] == [1, 2]
    assert state['last_question']['text'] == 'Different wording 2'
