# This test imports local code from ../src/memstara/matcher/catalog.py and
# ../src/memstara/matcher/service.py.
# Cases include "pages include low and negative scores with durable receipts" and "comparison
# records exact operands without changing tool payload".
# Some cases replace bb.task_provenance with test doubles; follow those substitutions when
# interpreting the assertions.
"""Evidence-backed CSV selection, without models or patient data."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from memstara.pipeline import selection_search as search
from memstara.matcher.catalog import CatalogEntry
from memstara.matcher.service import VerifiedMatcher


def plan():
    return {'run_tag': 'run-a', 'pipeline_id': 'experiment', 'dataset_sha256': 'dataset',
            'y_column': 'Y', 'books': {'hypothesis': ['hiv-no-knowledge']},
            'selection_search_policy': search.VERSION, 'no_knowledge_isolation': 'isolated_no_knowledge_v1', 'trials': 1, 'evaluation': {}, 'config_hash': 'hash'}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    p = plan()
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(p))
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(config))
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: p)
    entries = [CatalogEntry(c, 'lab', c, 'wide_passthrough', c) for c in ['A', 'B', 'C']]
    matcher = VerifiedMatcher(entries, np.array([[1., 0.], [0., 1.], [-1., 0.]]),
                              encoder=lambda texts: np.array([[1., 0.]] * len(texts)))
    monkeypatch.setattr('memstara.matcher.service.get_matcher', lambda: matcher)
    return p, config


def retrieve(column='A', offset=0):
    from memstara.mcp_servers.matcher import match_concept
    row = json.loads(match_concept('concept', top_k=1, offset=offset, threshold=1., feature_type='medication'))
    return row, {'column': column, 'concept': 'assigned concept', 'source_id': '',
                 'rationale': 'General knowledge; recorded alternative measurement limitation.',
                 'retrieval_id': row['retrieval_id'], 'matcher_query': 'concept'}


def test_pages_include_low_and_negative_scores_with_durable_receipts(setup):
    p, config = setup
    first, _ = retrieve()
    last, mapping = retrieve('C', offset=2)
    assert first['next_offset'] == 1 and last['next_offset'] is None
    assert last['candidates'][0]['similarity_score'] == -1.
    assert last['candidates'][0]['rank'] == 3
    result = search.verified_mapping(str(config), p, [mapping])
    assert result[0]['rank'] == 3 and result[0]['similarity_score'] == -1.
    assert len(list((config.parent / 'selection_search/retrievals').glob('*.json'))) == 2


def test_receipts_reject_fabricated_columns_foreign_runs_and_traversal(setup):
    p, config = setup
    _, m = retrieve()
    for change in ({'column': 'B'}, {'matcher_query': 'invented'}, {'retrieval_id': '../secret'}):
        with pytest.raises(ValueError):
            search.verified_mapping(str(config), p, [{**m, **change}])
    with pytest.raises(ValueError, match='this run'):
        search.verified_mapping(str(config), {**p, 'run_tag': 'other'}, [m])


def test_no_knowledge_can_map_but_question_stage_has_no_column_access(setup):
    from memstara.pipeline import no_knowledge as nk, feature_selection, question_isolation
    p, _ = setup
    p.update(knowledge_mode="llm_only", no_knowledge_isolation=nk.VERSION, question_input_policy=question_isolation.VERSION)
    names = ['match_concepts', 'match_concept', 'lookup_predictor_catalog', 'propose_questions',
             'create_task', 'okf_read', 'read_context_payload', 'describe_dataset']
    tools = [{'tool_name': n} for n in names]
    mapped = feature_selection.hypothesis_tools(tools, p, 0)
    assert {t['tool_name'] for t in mapped} == set(names[:5])
    assert {t['tool_name'] for t in question_isolation.tools_for(tools, nk.scope(p, 0))} == {'propose_questions'}
    old = {k: v for k, v in p.items() if k != 'selection_search_policy'}
    assert 'match_concepts' not in {t['tool_name'] for t in feature_selection.hypothesis_tools(tools, old, 0)}


def test_duplicate_scope_survives_resume_but_separates_experiments_and_skills():
    p = plan()
    assert search.signature(['A', 'B']) == search.signature(['B', 'A'])
    assert search.scope(p, 0) == search.scope({**p, 'run_tag': 'resumed-segment'}, 1)
    assert search.scope(p, 0) != search.scope({**p, 'pipeline_id': 'another'}, 0)
    assert search.scope(p, 0) != search.scope({**p, 'books': {'hypothesis': ['okf']}}, 0)
    assert search.frozen_policy(None) == search.VERSION
    assert search.frozen_policy({}) is None


def test_duplicate_returns_bounded_feedback_then_alternative_is_accepted(setup):
    p, config = setup
    _, m = retrieve()
    conn = AsyncMock()
    conn.fetchrow.return_value = {'task_id': 12, 'run_tag': 'old-segment', 'trial': 0}
    record, error = asyncio.run(search.prepare(conn, p, 1, ['A'], [m], 4))
    assert record is None and error['code'] == 'duplicate_predictor_combination'
    assert 'score' not in error['duplicate_of']
    assert 'pg_advisory_xact_lock' in conn.execute.call_args.args[0]
    _, alternative = retrieve('B', offset=1)
    conn.fetchrow.return_value = None
    record, error = asyncio.run(search.prepare(conn, p, 1, ['B'], [alternative], 4))
    assert error is None and record['mappings'][0]['rank'] == 2
    assert record['decision'] == 'accept_unique_combination'
    events = [json.loads(f.read_text()) for f in (config.parent / 'selection_search/attempts').glob('*.json')]
    assert {e['decision'] for e in events} == {'request_lower_ranked_alternative', 'accept_unique_combination'}


def test_create_task_checks_duplicate_and_persists_verified_selection(setup, monkeypatch):
    from memstara.mcp_servers import blackboard as bb
    p, _ = setup
    _, m = retrieve()
    conn = AsyncMock()
    conn.transaction = MagicMock(return_value=AsyncMock())
    conn.fetchrow.return_value = {'task_id': 11, 'run_tag': 'earlier', 'trial': 0}
    conn.fetchval.return_value = 42
    monkeypatch.setattr(bb.asyncpg, 'connect', AsyncMock(return_value=conn))
    monkeypatch.setattr('memstara.pipeline.critic.review', lambda *a: None)
    monkeypatch.setattr('memstara.pipeline.evidence_review.final_review', lambda *a: None)
    monkeypatch.setattr(bb, 'task_provenance', lambda *a, **kw: {})
    args = dict(run_tag='run-a', trial=1, perspective='Question', hypothesis='Hypothesis',
                columns=['A'], y_column='Y', feature_mapping=[m])
    response = json.loads(asyncio.run(bb.create_task(**args)))
    assert response['code'] == 'duplicate_predictor_combination'
    conn.fetchval.assert_not_called()
    conn.fetchrow.return_value = None
    response = json.loads(asyncio.run(bb.create_task(**args)))
    assert response['task_id'] == 42
    evaluation = json.loads(conn.fetchval.call_args.args[-1])
    assert evaluation['selection_search']['mappings'][0]['rank'] == 1
    assert evaluation['selection_search']['mappings'][0]['similarity_comparison']['feature_representation'] == 'A'
    assert evaluation['selection_search']['signature'] == search.signature(['A'])


def test_resume_reuses_existing_task_without_new_selection_or_retrieval(setup, monkeypatch):
    from memstara.mcp_servers import blackboard as bb
    p, config = setup
    p['recovery_policy'] = {'version': 'artifact_checked_v1'}
    conn = AsyncMock()
    conn.transaction = MagicMock(return_value=AsyncMock())
    conn.fetchrow.return_value = {'task_id': 42, 'question_id': None, 'status': 'done', 'task_type': 'interpret'}
    monkeypatch.setattr(bb.asyncpg, 'connect', AsyncMock(return_value=conn))
    monkeypatch.setattr('memstara.pipeline.critic.review', lambda *a: None)
    response = json.loads(asyncio.run(bb.create_task('run-a', 1, 'q', 'h', ['A'], 'Y')))
    assert response['reused'] and response['task_id'] == 42
    assert not (config.parent / 'selection_search').exists()
    conn.fetchval.assert_not_called()


def test_long_candidate_pages_remain_inline_and_reachable(setup, monkeypatch):
    from memstara.mcp_servers.matcher import match_concepts
    columns = [f'LAB__{i:03d}__' + 'long name ' * 20 for i in range(80)]
    entries = [CatalogEntry(c, 'lab', c, 'wide_passthrough', c) for c in columns]
    m = VerifiedMatcher(entries, np.array([[1., 0.]] * 80),
                        encoder=lambda texts: np.array([[1., 0.]] * len(texts)))
    monkeypatch.setattr('memstara.matcher.service.get_matcher', lambda: m)
    seen, offset = [], 0
    while offset is not None:
        reply = match_concepts(['concept'], top_k=100, offset=offset)
        assert len(reply) < 12000  # Below the generic context-reference boundary.
        row = json.loads(reply)['results'][0]
        seen.extend(c['feature_name'] for c in row['candidates'])
        offset = row['next_offset']
    assert seen == columns


def test_comparison_records_exact_operands_without_changing_tool_payload(setup):
    p, config = setup
    row, mapping = retrieve()
    assert 'similarity_comparison' not in row
    receipt = json.loads((config.parent / 'selection_search/retrievals' / (row['retrieval_id']+'.json')).read_text())
    comparison = receipt['similarity_comparison']
    assert comparison['metric'] == 'cosine_similarity'
    assert comparison['feature_representations']['A'] == 'A'
    verified = search.verified_mapping(str(config), p, [mapping])[0]
    assert verified['similarity_comparison']['query_text'] == 'concept'
    assert verified['similarity_comparison']['feature_representation'] == 'A'
    assert verified['similarity_comparison']['dataset_sha256'] == 'dataset'
    assert verified['similarity_comparison_status'] == 'recorded'
    receipt.pop('similarity_comparison')
    (config.parent / 'selection_search/retrievals' / (row['retrieval_id']+'.json')).write_text(json.dumps(receipt))
    legacy = search.verified_mapping(str(config), p, [mapping])[0]
    assert legacy['similarity_comparison'] is None
    assert legacy['similarity_comparison_status'] == 'not_recorded'
    assert legacy['similarity_score'] == verified['similarity_score']
