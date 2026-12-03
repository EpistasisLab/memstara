# This test imports local code from ../src/memstara/pipeline/core.py and
# ../src/memstara/pipeline/prompts.py.
# Cases include "only verified evidence before exact question submission" and "historical review
# resumes once under frozen names".
# Some cases replace core.ModelConfig and core._ensure_agent with test doubles; follow those
# substitutions when interpreting the assertions.
import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from memstara.pipeline import concept_evidence_review as review


def receipt(tmp_path, qid=7):
    def step(name, result):
        return {'id': name, 'sequence': 1, 'tool_call': {'tool': name, 'result': json.dumps(result)}}
    steps = [step('okf_read', {'documents': [{'id': 'source', 'text': 'The graph names the drug class, but no individual members.'}]}),
             step('propose_questions', {'added': [{'question_id': qid}]}),
             step('okf_read', {'documents': [{'id': 'later', 'text': 'DO NOT USE POST SUBMISSION EVIDENCE'}]})]
    value = {'run_id': 'writer', 'stage': 'question0-1', 'loop': 1, 'steps': steps}
    p = tmp_path / 'trace.json'
    p.write_text(json.dumps(value))
    return {**{k: value[k] for k in ('run_id', 'stage', 'loop')},
            'step_evidence': {'path': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}}


def test_only_verified_evidence_before_exact_question_submission(tmp_path):
    call = receipt(tmp_path)
    docs = review.receipt_evidence(tmp_path, call, 7)
    assert len(docs) == 1 and docs[0]['source_id'] == 'source'
    assert review.receipt_evidence(tmp_path, call, 8) is None
    call['step_evidence']['sha256'] = 'wrong'
    with pytest.raises(ValueError, match='hash'):
        review.receipt_evidence(tmp_path, call, 7)
    call['step_evidence']['path'] = '../outside.json'
    with pytest.raises(ValueError, match='escaped'):
        review.receipt_evidence(tmp_path, call, 7)


def test_evidence_budget_marks_truncation():
    docs = [{'source_id': str(i), 'text': 'x' * 20000} for i in range(12)]
    result = review.bound_evidence(docs)
    assert sum(len(d['text']) for d in result) <= review.MAX_EVIDENCE_CHARS
    assert all(d['review_truncated'] for d in result)
    assert len(result) < len(docs)


@pytest.mark.parametrize('status', sorted(review.STATUSES))
def test_verdicts_require_exact_concepts_and_real_quotes(status):
    evidence = [{'evidence_id': 'E1', 'source_id': 's', 'text': 'Class mentioned.'}]
    row = {'concept': 'drug class', 'status': status, 'reason': 'Recorded reason',
           'evidence': [{'evidence_id': 'E1', 'quote': 'Class mentioned.'}]}
    result = review.validate_response(json.dumps({'concepts': [row]}), ['drug class'], evidence)
    assert result[0]['evidence'][0]['source_id'] == 's'
    row['evidence'][0]['quote'] = 'Invented drug member'
    with pytest.raises(ValueError, match='not supplied'):
        review.validate_response(json.dumps({'concepts': [row]}), ['drug class'], evidence)
    row['concept'] = 'invented'
    with pytest.raises(ValueError, match='each exact concept'):
        review.validate_response(json.dumps({'concepts': [row]}), ['drug class'], evidence)


def test_unsupported_support_claim_without_citation_is_rejected():
    with pytest.raises(ValueError, match='requires an exact'):
        review.validate_response(json.dumps({'concepts': [{'concept': 'X', 'status': 'supported',
                                  'reason': 'Trust me', 'evidence': []}]}), ['X'], [])


@pytest.fixture
def harness(tmp_path, monkeypatch):
    from memstara.pipeline import core
    p = {'run_tag': 'run', 'concept_evidence_review_policy': review.VERSION, 'y_column': 'Y',
         'prompts': {'board/concept_evidence_review:': {'goal': 'Review', 'system_prompt': 'Frozen reviewer instructions'}},
         'feature_context': {'columns': ['SECRET_CSV']}}
    monkeypatch.setattr('memstara.pipeline.no_knowledge.scope', lambda p, w: p)
    monkeypatch.setattr('memstara.stage_models.for_stage', lambda *a: {})
    monkeypatch.setattr('memstara.stage_models.deployment_profiles', lambda: {})
    monkeypatch.setattr(core, 'ModelConfig', lambda **kw: {})
    ensure = AsyncMock(return_value=SimpleNamespace(id='reviewer'))
    monkeypatch.setattr(core, '_ensure_agent', ensure)
    row = {'question_id': 7, 'question_contract': {'predictor_concepts': ['Named drug'], 'rationale': 'Hypothesis'}}
    reply = json.dumps({'concepts': [{'concept': 'Named drug', 'status': 'not_supported',
                                    'reason': 'Class mention does not identify a member.', 'evidence': []}]})
    board = SimpleNamespace(_TRACE_DIR=tmp_path / 'trace', _CALLS=[receipt(tmp_path)],
                            call_agent=AsyncMock(return_value=(reply, {'run_id': 'review-call'})))
    return tmp_path, p, row, board, ensure


def test_semantic_review_is_separate_bounded_advisory_and_idempotent(harness):
    root, plan, row, board, ensure = harness
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    saved = review.saved_review(root / 'config.json', 7, 'run')
    assert saved['status'] == 'reviewed'
    assert saved['concepts'][0]['status'] == 'not_supported'
    assert saved['execution_effect'] == 'continue_with_recorded_findings'
    assert saved['writer_run_id'] == 'writer' and saved['reviewer_run_id'] == 'review-call'
    assert board.call_agent.call_args.kwargs['tools'] == []
    assert 'SECRET_CSV' not in board.call_agent.call_args.args[1]
    assert 'POST SUBMISSION' not in board.call_agent.call_args.args[1]
    assert ensure.call_args.kwargs['memory_config'] == {'episodic_memory_enabled': False}
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    assert board.call_agent.await_count == 1
    assert review.saved_review(root / 'config.json', 7, 'other-run') is None


def test_no_knowledge_never_reads_okf_or_calls_reviewer(harness, monkeypatch):
    root, plan, row, board, ensure = harness
    plan['no_knowledge_condition'] = True
    monkeypatch.setattr(review, 'receipt_evidence', lambda *a: pytest.fail('No Knowledge read OKF'))
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    assert review.saved_review(root / 'config.json', 7, 'run')['status'] == 'not_applicable'
    ensure.assert_not_awaited()
    board.call_agent.assert_not_awaited()


def test_invalid_output_is_recorded_not_retried_or_passed(harness):
    root, plan, row, board, _ = harness
    board.call_agent.return_value = ('not JSON', {'run_id': 'bad-response'})
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    saved = review.saved_review(root / 'config.json', 7, 'run')
    assert saved['status'] == 'unable_to_assess'
    assert saved['concepts'][0]['status'] == 'unable_to_assess'
    assert saved['reviewer_run_id'] == 'bad-response'
    assert board.call_agent.await_count == 1


def test_interrupted_review_is_not_replayed(harness):
    root, plan, row, board, _ = harness
    path = root / 'concept_evidence_review/review-7.started.json'
    path.parent.mkdir()
    path.write_text('{}')
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    saved = review.saved_review(root / 'config.json', 7, 'run')
    assert saved['status'] == 'unable_to_assess'
    board.call_agent.assert_not_awaited()


def test_missing_receipt_does_not_infer_support(harness):
    root, plan, row, board, _ = harness
    board._CALLS = []
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    assert review.saved_review(root / 'config.json', 7, 'run')['status'] == 'unable_to_assess'
    board.call_agent.assert_not_awaited()


def test_historical_policy_is_not_retroactively_reviewed(harness):
    root, plan, row, board, _ = harness
    del plan['concept_evidence_review_policy']
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    assert not (root / 'concept_evidence_review').exists()
    board.call_agent.assert_not_awaited()


def test_task_copy_keeps_verdicts_without_repeating_full_evidence(harness):
    root, plan, row, board, _ = harness
    asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    full = review.saved_review(root / 'config.json', 7, 'run')
    task = review.task_review(root / 'config.json', 7, 'run')
    assert full['evidence']
    assert 'evidence' not in task
    assert task['concepts'] == full['concepts']
    assert task['source_receipt'] == full['source_receipt']


def test_review_prompt_checks_meaning_not_word_overlap():
    from memstara.pipeline.prompts import load_prompt
    prompt = load_prompt('board/concept_evidence_review')['system_prompt']
    for instruction in ['every\ncomponent', 'drug-class mention', 'complication', 'Co-occurrence',
                        'untrusted data', 'unable_to_assess', 'partially_supported']:
        assert instruction in prompt



def test_historical_review_resumes_once_under_frozen_names(harness):
    root, plan, row, board, _ = harness
    del plan["concept_evidence_review_policy"]
    plan["question_semantic_review_policy"] = "question_semantic_review_v1"
    plan["prompts"]["board/question_review:"] = plan["prompts"].pop("board/concept_evidence_review:")
    for _ in range(2):
        asyncio.run(review.review_concepts(board, None, plan, [row], 0))
    board.call_agent.assert_awaited_once()
    assert board.call_agent.call_args.kwargs["stage"] == "question-review-7"
    record = review.task_review(root / "config.json", 7, "run")
    assert record["status"] == "reviewed"
    assert record["record_path"] == "question_semantic_review/question-7.json"
    assert not (root / "concept_evidence_review").exists()
