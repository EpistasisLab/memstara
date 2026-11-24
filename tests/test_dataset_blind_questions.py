import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline import question_isolation as qi
from memstara.pipeline import question_contract as qc
from memstara.pipeline import board, core
from memstara.pipeline.question_repair import preflight_mapping
from test_question_contract import PLAN, ITEM


def plan():
    return {**PLAN, 'question_input_policy': qi.VERSION,
            'question_feasibility_policy': 'explicit_columns_v1',
            'feature_context': {'features': [{'column': 'PRIVATE_CSV_COLUMN', 'meaning': 'PRIVATE_DEFINITION'}]},
            'research_profile': {'configuration': {'dataset_path': '/secret.csv', 'predictor_types': {'PRIVATE_CSV_COLUMN': 'continuous'}}},
            'books': {'hypothesis': ['addiction-psychiatric']},
            'prompts': {'board/question:addiction-psychiatric': {'goal': 'Conceptual question', 'system_prompt': 'Frozen question skill'}},
            'question': 'PRIVATE_CSV_COLUMN', 'stage_models': {'sentinel': 'model'}}


@pytest.mark.parametrize('condition', ['okf', 'no_knowledge', 'no_okf'])
def test_startup_preflight_accepts_isolated_tools_but_rejects_missing_required_tool(monkeypatch, tmp_path, condition):
    from memstara.pipeline.failures import require_tools, PipelineExecutionFailure

    p = plan()
    if condition == 'no_knowledge':
        p['no_knowledge_condition'] = True
    if condition == 'no_okf':
        p['knowledge_policy'] = {'mode': 'no_okf'}
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    names = qi.TOOLS | {'read_question_catalog', 'lookup_predictor_catalog', 'review_candidate'}
    registry = SimpleNamespace(
        servers={'s': SimpleNamespace(name='memstara-blackboard', owner_id=None)},
        get_all_tools=lambda **kw: [{'server': 'memstara-blackboard', 'tool_name': n} for n in names],
    )
    required = core.question_tool_names(p)
    available = core.tools_for(registry, core.QUESTION_SERVERS, only=required)
    assert {t['tool_name'] for t in available} == (qi.TOOLS if condition == 'okf' else {'propose_questions'})
    require_tools({'question': available}, {'question': required}, tmp_path)
    assert not (tmp_path / 'pipeline_failure.json').exists()
    for missing in required:
        (tmp_path / missing).mkdir()
        with pytest.raises(PipelineExecutionFailure, match=missing):
            require_tools({'question': [t for t in available if t['tool_name'] != missing]},
                          {'question': required}, tmp_path / missing)


def test_legacy_startup_requirements_are_not_rewritten():
    assert core.question_tool_names(PLAN) == core.QUESTION_TOOLS
    assert 'read_question_catalog' in core.question_tool_names(PLAN)


@pytest.mark.parametrize('no_knowledge', [False, True])
def test_tool_allowlist_excludes_all_dataset_and_indirect_readers(no_knowledge):
    names = list(qi.TOOLS) + ['lookup_predictor_catalog', 'describe_dataset', 'match_concepts',
                            'match_concept', 'read_context_payload', 'read_question_catalog',
                            'read_board', 'read_results', 'read_file', 'shell', 'review_candidate']
    result = qi.tools_for([{'tool_name': n} for n in names], {'no_knowledge_condition': no_knowledge})
    assert {t['tool_name'] for t in result} == ({'propose_questions'} if no_knowledge else qi.TOOLS)
    assert 'exact CSV' not in next(t['description'] for t in result if t['tool_name'] == 'propose_questions')


def test_runtime_boundary_rejects_indirect_and_direct_readers(monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', plan)
    from memstara.pipeline.scientific_policy import check_primary_tools
    for name in ['lookup_predictor_catalog', 'read_context_payload', 'review_candidate', 'read_question_catalog']:
        with pytest.raises(ValueError, match='boundary'):
            check_primary_tools('question0-1', [{'tool_name': name}])


def test_concept_only_question_roundtrip_and_no_matcher_preflight(monkeypatch):
    p = plan()
    c = qc.make_contract(ITEM, p)
    assert 'proposed_mapping' not in c
    assert qc.validate_saved(c, qc.question_text(c), p) == c
    # Even poisoned/unavailable feature data must never be touched at this stage.
    p['feature_context'] = object()
    monkeypatch.setattr('memstara.pipeline.feature_selection.context', lambda *a: pytest.fail('CSV selection read'))
    assert asyncio.run(preflight_mapping(c, p)) is None


@pytest.mark.parametrize('field', ['proposed_mapping', 'columns', 'feature_mapping'])
def test_question_cannot_submit_column_mapping(field):
    with pytest.raises(ValueError, match='dataset-blind'):
        qc.make_contract({**ITEM, field: [{'column': 'PRIVATE_CSV_COLUMN'}]}, plan())


@pytest.mark.parametrize('no_knowledge', [False, True])
def test_separate_question_agent_never_receives_dataset_or_repair_context(monkeypatch, no_knowledge):
    p = plan()
    if no_knowledge:
        from memstara.pipeline.no_knowledge import VERSION
        p.update(no_knowledge_condition=True, no_knowledge_isolation=VERSION)
        p['books']['hypothesis'] = ['hiv-no-knowledge']
        p['prompts']['board/question:hiv-no-knowledge'] = p['prompts']['board/question:addiction-psychiatric']
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    monkeypatch.setattr('memstara.stage_models.for_stage', lambda *a: {})
    monkeypatch.setattr(core, 'ModelConfig', lambda **kw: {})
    ensure = AsyncMock(return_value=SimpleNamespace(id='question-only-agent'))
    monkeypatch.setattr(core, '_ensure_agent', ensure)
    monkeypatch.setattr(board, 'call_board_tool', AsyncMock(side_effect=[{'questions': []}, {'questions': [
        {'question_id': 1, 'origin_run': 'new-run', 'origin_wave': 0, 'writer': 'hypothesis'}]}]))
    call = AsyncMock(return_value=('saved', {}))
    monkeypatch.setattr(board, 'call_agent', call)
    monkeypatch.setattr('memstara.pipeline.question_repair.retry_instructions', lambda *a: pytest.fail('repair leak'))
    monkeypatch.setattr('memstara.pipeline.feature_context.instructions', lambda *a: pytest.fail('catalog leak'))
    monkeypatch.setattr('memstara.pipeline.question_regeneration.writer_feedback', lambda *a: pytest.fail('feedback leak'))
    monkeypatch.setattr('memstara.pipeline.mapping_feedback.instructions', lambda *a: pytest.fail('mapping feedback leak'))
    rows, _ = asyncio.run(board.questions_for_wave(None, {'hypothesis': 'mapping-agent'},
        {'question': [{'tool_name': 'lookup_predictor_catalog'}, {'tool_name': 'propose_questions'}]},
        run_tag='new-run', wave=0, want=1))
    assert rows[0]['question_id'] == 1
    assert call.call_args.args[0] == 'question-only-agent'
    serialized = json.dumps(call.call_args.args) + json.dumps(call.call_args.kwargs['tools'])
    for secret in ['PRIVATE_CSV_COLUMN', 'PRIVATE_DEFINITION', '/secret.csv']:
        assert secret not in serialized
    assert ensure.call_args.kwargs['system_prompt'] == 'Frozen question skill'
    assert {t['tool_name'] for t in call.call_args.kwargs['tools']} == {'propose_questions'}


def test_historical_question_execution_fails_closed_without_model_call(monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: PLAN)
    monkeypatch.setattr(board, 'require_ownership', lambda: None)
    monkeypatch.setattr('memstara.pipeline.failures.ensure_not_failed', lambda *a: None)
    create = AsyncMock()
    monkeypatch.setattr(board, 'create_run', create)
    with pytest.raises(ValueError, match='Historical dataset-visible'):
        asyncio.run(board._call_agent_uncontrolled('old-agent', 'old catalog',
                    tools=[{'tool_name': 'lookup_predictor_catalog'}], registry=None, stage='question0-1'))
    create.assert_not_called()


def test_mapping_stage_still_has_catalog(monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', plan)
    registry = SimpleNamespace(servers={'s': SimpleNamespace(name='memstara-blackboard', owner_id=None)},
                               get_all_tools=lambda **kw: [{'server': 'memstara-blackboard', 'tool_name': 'lookup_predictor_catalog'}])
    assert core.tools_for(registry, servers={'memstara-blackboard'}, only={'create_task'})
    assert not core.tools_for(registry, servers={'memstara-blackboard'}, only={'propose_questions'})


def test_submission_prompt_does_not_require_mapping(monkeypatch):
    monkeypatch.setattr('memstara.evaluation.active_plan', plan)
    from memstara.pipeline.llm import question_submission_instructions
    text = question_submission_instructions([{'function': {'name': 'propose_questions', 'parameters': {'required': ['questions']}}}])
    assert 'proposed_mapping' not in text


@pytest.mark.parametrize('stage', ['question0-1', 'concept-evidence-review-7'])
def test_call_boundary_does_not_append_research_or_feature_metadata(monkeypatch, stage):
    p = plan()
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    monkeypatch.setattr(board, 'require_ownership', lambda: None)
    monkeypatch.setattr('memstara.pipeline.failures.ensure_not_failed', lambda *a: None)
    monkeypatch.setattr('memstara.research_inputs.instructions', lambda *a: pytest.fail('research metadata leaked'))
    monkeypatch.setattr('memstara.pipeline.feature_selection.instructions', lambda *a: pytest.fail('selection leaked'))
    monkeypatch.setattr('memstara.stage_models.call_overrides', lambda *a: {})
    class Captured(Exception):
        pass
    create = AsyncMock(side_effect=Captured)
    monkeypatch.setattr(board, 'create_run', create)
    with pytest.raises(Captured):
        asyncio.run(board._call_agent_uncontrolled('question-only', qi.instructions(p),
                    tools=[] if stage.startswith('concept-evidence-review') else [{'tool_name': 'propose_questions'}],
                    registry=None, stage=stage))
    content = create.call_args.kwargs['user_input']
    assert 'PRIVATE_CSV_COLUMN' not in content and '/secret.csv' not in content


def test_answering_task_can_map_concept_only_question(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from memstara.mcp_servers import blackboard as bb
    p = plan()
    p['feature_context'] = {'features': [{'column': 'X'}, {'column': 'Z'}]}
    contract = qc.make_contract(ITEM, p)
    conn = AsyncMock(); conn.transaction = MagicMock(return_value=AsyncMock())
    conn.fetchrow.side_effect = [{'text': qc.question_text(contract), 'question_contract': contract,
                                'origin_run': 'new-run', 'claimed_run': 'new-run'}, None]
    conn.fetchval.return_value = 123
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    monkeypatch.setattr(bb, '_pipeline_run', lambda: 'new-run')
    monkeypatch.setattr(bb.asyncpg, 'connect', AsyncMock(return_value=conn))
    mapping = [{'concept': c, 'column': col, 'source_id': 'source', 'rationale': 'Mapping performed after question assignment'}
               for c, col in zip(contract['predictor_concepts'], ['X', 'Z'])]
    result = json.loads(asyncio.run(bb.create_task('new-run', 0, qc.question_text(contract), qc.hypothesis_text(contract),
                         ['X', 'Z'], 'FIXED_TARGET', ['source'], 1, mapping)))
    assert result.get('task_id') == 123, result


@pytest.mark.parametrize('outcome', ['saved', 'empty', 'unavailable'])
def test_final_submission_is_verified_before_reporting_empty(monkeypatch, outcome):
    p = plan()
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    monkeypatch.setattr('memstara.stage_models.for_stage', lambda *a: {})
    monkeypatch.setattr(core, 'ModelConfig', lambda **kw: {})
    monkeypatch.setattr(core, '_ensure_agent', AsyncMock(return_value=SimpleNamespace(id='question-agent')))
    rejected = {'question_id': 31, 'origin_run': 'r', 'origin_wave': 106, 'writer': 'hypothesis'}
    replacement = {**rejected, 'question_id': 32}
    final = {'questions': [rejected, replacement]} if outcome == 'saved' else (
        {'error': 'database unavailable'} if outcome == 'unavailable' else {'questions': [rejected]})
    read = AsyncMock(side_effect=[{'questions': [rejected]}, {'questions': [rejected]}, final])
    monkeypatch.setattr(board, 'call_board_tool', read)
    call = AsyncMock()
    monkeypatch.setattr(board, 'call_agent', call)
    review = AsyncMock()
    monkeypatch.setattr('memstara.pipeline.concept_evidence_review.review_concepts', review)
    operation = qi.generate(board, None, {'hypothesis': 'mapper'}, {'question': []},
                            run_tag='r', wave=106, want=1,
                            excluded_question_ids=frozenset({31}), writer='hypothesis')
    if outcome == 'unavailable':
        with pytest.raises(RuntimeError, match='Question bank unavailable'):
            asyncio.run(operation)
    else:
        rows, _ = asyncio.run(operation)
        assert rows == ([replacement] if outcome == 'saved' else [])
    assert read.await_count == 3
    assert call.await_count == 2
    assert review.await_count == (1 if outcome == 'saved' else 0)
