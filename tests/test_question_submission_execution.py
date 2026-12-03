# This test imports local code from ../src/memstara/pipeline/llm.py and
# ../src/memstara/pipeline/core.py.
# Cases include "mixed submission and final routes to actual motoro act" and "termination guard is
# scoped and preserves call arguments".
# Some cases replace service._complete_with_tools_once and pattern._record_turn with test doubles;
# follow those substitutions when interpreting the assertions.
"""Experiment 17: requested submissions must execute before concluding a turn."""
import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from motoro.schemas.llm import LLMCallRecord, LLMToolCall, ToolCompletion, SenseOutput, ActOutput, StepResult
from motoro.engine.patterns.prompts.reason_act import build_final_answer_tool
from memstara.pipeline.llm import PipelineLLMService
from memstara.pipeline.diagnostics import call_context


def response(calls):
    return ToolCompletion(text="Submitted the question.", tool_calls=calls,
                          record=LLMCallRecord(model="test", completion_tokens=100))


@pytest.mark.asyncio
@pytest.mark.parametrize('final_first', [True, False])
@pytest.mark.parametrize('guard', [True, False])
@pytest.mark.parametrize('accepted', [True, False])
async def test_mixed_submission_and_final_routes_to_actual_motoro_act(
    tmp_path, monkeypatch, final_first, guard, accepted,
):
    from motoro.engine.patterns.builtin.reason_act import ReasonActPlugin
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: {})
    if not guard:
        monkeypatch.setattr('memstara.pipeline.llm.defer_question_termination', lambda result, *a: result)
    submit = LLMToolCall(id='submit', name='propose_questions',
                        arguments={'questions': [{'predictor_concepts': ['CD4'], 'rationale': 'General knowledge'}]})
    final = LLMToolCall(id='final', name='final_answer', arguments={'answer': 'Submitted'})
    raw = response([final, submit] if final_first else [submit, final])
    original = raw.model_dump()
    service = PipelineLLMService()
    once = AsyncMock(return_value=(raw, None))
    monkeypatch.setattr(service, '_complete_with_tools_once', once)
    pattern = ReasonActPlugin()
    pattern.configure({})
    monkeypatch.setattr(pattern, '_record_turn', AsyncMock())
    conclude = AsyncMock()
    monkeypatch.setattr(pattern, '_conclude', conclude)
    outputs = {}
    context = NS(phase_outputs={'sense': SenseOutput(user_input='Generate', agent_goal='Save', system_prompt='')},
                 metadata={'_runtime': NS(_llm_service=service)}, skills=[], available_agents=[],
                 available_tools=[{'name': 'propose_questions', 'tool_name': 'propose_questions',
                                   'server': 'memstara-blackboard', 'description': 'Save questions',
                                   'input_schema': {'type': 'object', 'required': ['questions'],
                                                    'properties': {'questions': {'type': 'array'}}}}],
                 system_prompt='', model_config=NS(model='test', max_tokens=4096, fallback_models=[]),
                 add_llm_usage=AsyncMock(), record_phase_output=lambda k,v: outputs.update({k:v}))
    token = call_context.set((str(tmp_path), 'run', 'question61-1'))
    try:
        await pattern._pre_act(context, None)
    finally:
        call_context.reset(token)
    if not guard:
        conclude.assert_awaited_once()  # reproduce the installed engine's original data loss
        assert 'plan' not in outputs
        return
    conclude.assert_not_awaited()
    assert len(outputs['plan'].steps) == 1
    assert outputs['plan'].steps[0].tool_name.endswith('propose_questions')
    assert outputs['plan'].steps[0].tool_args == submit.arguments
    assert raw.model_dump() == original  # keep provider evidence intact
    once.assert_awaited_once()  # no extra model repair needed for a valid submitted payload
    events = [json.loads(p.read_text()) for p in (tmp_path/'continuation_review').glob('*.json')]
    assert any(e['event'] == 'question_final_answer_deferred' for e in events)
    # The next real engine turn must see the executed tool's receipt before finishing.
    receipt = json.dumps({'added': [{'question_id': 123}], 'rejected': []} if accepted else
                         {'added': [], 'rejected': [{'code': 'invalid_question_contract'}]})
    await pattern._post_act(context, ActOutput(results=[StepResult(
        step_index=0, action='propose_questions', result=receipt, success=True)], final_response=''))
    async def finish(config, messages, tools, principal_id):
        tool_messages = [m for m in messages if m['role'] == 'tool']
        assert len(tool_messages) == 1 and tool_messages[0]['tool_call_id'] == 'submit'
        assert ('123' if accepted else 'invalid_question_contract') in tool_messages[0]['content']
        issued = [c for m in messages for c in m.get('tool_calls', [])]
        assert [c['id'] for c in issued] == ['submit']  # no orphaned final_answer tool result
        return response([final]), None
    monkeypatch.setattr(service, '_complete_with_tools_once', finish)
    token = call_context.set((str(tmp_path), 'run', 'question61-1'))
    try:
        await pattern._pre_act(context, None)
    finally:
        call_context.reset(token)
    conclude.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('restart', [False, True])
async def test_generation_rounds_do_not_reuse_unpersisted_completed_answers(tmp_path, monkeypatch, restart):
    from test_dataset_blind_questions import plan
    from test_paused_recovery import frozen
    from memstara.pipeline import board, core, question_regeneration as regen
    from memstara.pipeline.checkpoint import Checkpoint, current_phase
    from memstara.pipeline.exploration import ExecutionGate

    frozen(tmp_path)
    p = plan()
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    monkeypatch.setattr('memstara.stage_models.for_stage', lambda *a: {})
    monkeypatch.setattr(core, 'ModelConfig', lambda **kw: {})
    monkeypatch.setattr(core, '_ensure_agent', AsyncMock(return_value=NS(id='writer')))
    monkeypatch.setattr(regen, 'retry_delay', AsyncMock())
    cp = Checkpoint(tmp_path)
    gate = ExecutionGate(tmp_path)
    gate.checkpoint = cp
    monkeypatch.setattr(board, '_EXECUTION_GATE', gate)
    monkeypatch.setattr(board, '_CURRENT_FLAVORS', NS(get=lambda: None))
    monkeypatch.setattr('memstara.pipeline.concept_evidence_review.review_concepts', AsyncMock())
    rows, calls = [], []
    async def read(*args, **kwargs):
        return {'questions': list(rows)}
    async def generate(agent, prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 3:
            rows.append({'question_id': 1, 'origin_run': 'r', 'origin_wave': 61, 'writer': 'hypothesis'})
        return 'Submitted', {'run_id': str(len(calls)), 'actual_tools': []}
    monkeypatch.setattr(board, 'call_board_tool', read)
    monkeypatch.setattr(board, '_call_agent_uncontrolled', generate)
    async def operation():
        return await board.questions_for_wave(None, {'hypothesis': 'mapping-agent'},
                    {'question': [{'tool_name': 'propose_questions'}]}, run_tag='r', wave=61, want=1)
    async def wait():
        assert not (tmp_path/'pause.request').exists(), 'Empty cached answers caused a false repeated-obstacle pause'
        if restart and len(calls) == 2:
            raise asyncio.CancelledError
    token = current_phase.set('61:questions')
    try:
        if restart:
            with pytest.raises(asyncio.CancelledError):
                await regen.until_saved(operation, root=tmp_path, wave=61, run_tag='r', config_hash='h',
                                        max_attempts=3, pause_repeated=True, wait=wait)
            gate.checkpoint = Checkpoint(tmp_path, resume=True)
        result = await regen.until_saved(operation, root=tmp_path, wave=61, run_tag='r', config_hash='h',
                                        max_attempts=3, pause_repeated=True)
        assert result[0] == rows and len(calls) == 3
        # Persisted questions take precedence after a fresh controller / restart.
        gate.checkpoint = Checkpoint(tmp_path, resume=True)
        assert (await operation())[0] == rows
        assert len(calls) == 3
    finally:
        current_phase.reset(token)
    assert not (tmp_path/'pause.request').exists()
    assert 'PRIVATE_CSV_COLUMN' not in '\n'.join(calls)
    events = [json.loads(p.read_text()) for p in (tmp_path/'continuation_review').glob('*.json')]
    checks = [e for e in events if e['event'] == 'question_bank_checked']
    assert any(e['eligible_question_ids'] == [] for e in checks)
    assert any(e['eligible_question_ids'] == [1] for e in checks)
    assert {e['generation_attempt'] for e in checks} == {1, 2}
    assert {e['agent_run_id'] for e in events if e['event'] == 'question_writer_returned'} == {'1', '2', '3'}


@pytest.mark.asyncio
async def test_cached_response_reuse_has_separate_audit_event(tmp_path):
    from test_paused_recovery import frozen
    from memstara.pipeline.checkpoint import Checkpoint, current_phase
    from memstara.pipeline.exploration import ExecutionGate

    frozen(tmp_path)
    gate = ExecutionGate(tmp_path)
    gate.checkpoint = Checkpoint(tmp_path)
    operation = AsyncMock(return_value=('Submitted', {'run_id': 'original-agent-call'}))
    token = current_phase.set('61:questions')
    try:
        for _ in range(2):
            await gate.call(operation, 'agent', 'same input', stage='question61-1',
                            tools=[{'tool_name': 'propose_questions'}])
    finally:
        current_phase.reset(token)
    operation.assert_awaited_once()
    events = [json.loads(p.read_text()) for p in (tmp_path/'continuation_review').glob('*.json')]
    assert len(events) == 1
    event = events[0]
    assert event['event'] == 'completed_agent_reused' and event['new_model_request'] is False
    assert event['identity']['loop'] == 62 and event['source_run_id'] == 'original-agent-call'
    assert (tmp_path/event['source_receipt']).is_file()


@pytest.mark.parametrize('stage', ['question61-1', 'concept-evidence-review-62', 'hypothesis61', 'report'])
@pytest.mark.parametrize('calls', ['final_only', 'submit_only', 'mixed'])
def test_termination_guard_is_scoped_and_preserves_call_arguments(tmp_path, stage, calls):
    from memstara.pipeline.llm import defer_question_termination
    submit = LLMToolCall(id='submit', name='propose_questions', arguments={'questions': []})
    final = LLMToolCall(id='final', name='final_answer', arguments={'answer': 'No supported question'})
    raw = response({'final_only': [final], 'submit_only': [submit], 'mixed': [submit, final]}[calls])
    tools = [{'function': {'name': 'propose_questions'}}, build_final_answer_tool()]
    result = defer_question_termination(raw, tools, (str(tmp_path), 'run', stage))
    if calls == 'mixed' and stage == 'question61-1':
        assert result.tool_calls == [submit]  # validation still rejects an empty proposal; no fabrication
    else:
        assert result is raw
