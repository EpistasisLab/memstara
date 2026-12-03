# This test imports local code from ../viewer/api/hypothesis_audit.py and
# ../viewer/api/generation_review.py.
# Cases include "path mismatch is a recorded issue without mutating or stopping work" and "new no
# knowledge csv matcher is allowed only after question generation".
# Some cases replace dev.read and dev.tags with test doubles; follow those substitutions when
# interpreting the assertions.
import asyncio
from copy import deepcopy
import json

import pytest

from test_hypothesis_generation_audit import fixture
import hypothesis_audit as audit
import generation_review


def value(tmp_path, nk=False):
    config, row, _, _ = fixture(tmp_path, nk=nk)
    context = audit.loop_context('original', 1, config, tmp_path)
    return config, row, context


def inventory(context, ids, truncated=False):
    doc = context['calls'][0]['tools'][0]['result']['documents'][0]
    doc['knowledge_provenance'] = {'paths': [{'path_id': p} for p in ids],
                                   'path_inventory': {'truncated': truncated}}


def test_path_mismatch_is_a_recorded_issue_without_mutating_or_stopping_work(tmp_path):
    config, row, context = value(tmp_path)
    inventory(context, ['real-id'])
    before = deepcopy((config, row, context))
    result = audit.assemble(row, config, context)
    assert (config, row, context) == before
    review = result['review']
    assert review['execution_effect'] == 'none'
    finding = next(f for f in review['findings'] if f['code'] == 'path_id_not_returned')
    assert finding['status'] == 'confirmed_issue'
    assert finding['evidence'] == {'submitted_path_id': 'p1', 'returned_path_ids': ['real-id']}
    assert finding['id'] in review['mappings'][0]['finding_ids']


def test_valid_path_does_not_claim_semantic_approval(tmp_path):
    config, row, context = value(tmp_path)
    inventory(context, ['p1'])
    review = audit.assemble(row, config, context)['review']
    assert not review['findings']
    assert review['semantic_support'] == 'not_assessed'


def test_truncated_or_missing_inventory_cannot_establish_a_false_id(tmp_path):
    config, row, context = value(tmp_path)
    inventory(context, [], truncated=True)
    review = audit.assemble(row, config, context)['review']
    assert review['counts']['confirmed_issue'] == 0
    assert any(f['code'] == 'path_inventory_incomplete' for f in review['findings'])


def test_a_later_document_read_cannot_validate_an_earlier_task(tmp_path):
    config, row, context = value(tmp_path)
    inventory(context, ['p1'])
    context['calls'][0]['tools'].reverse()
    review = audit.assemble(row, config, context)['review']
    assert review['mappings'][0]['source_reads'] == []
    assert any(f['code'] == 'cited_source_read_unavailable' for f in review['findings'])


def test_matcher_candidates_keep_query_score_and_call_but_not_semantic_certainty(tmp_path):
    config, row, context = value(tmp_path)
    inventory(context, ['p1'])
    context['calls'][0]['tools'].insert(1, {'tool': 'match_concepts', 'kind': 'matcher', 'sequence': 2,
        'success': True, 'result': {'results': [{'concept': 'Near marker', 'candidates': [
            {'feature_name': 'marker', 'similarity_score': .99}, {'feature_name': 'marker_other', 'similarity_score': 1}]}]}})
    review = audit.assemble(row, config, context)['review']
    matches = review['mappings'][0]['matcher_candidates']
    assert len(matches) == 1 and matches[0]['query_concept'] == 'Near marker'
    assert matches[0]['candidate']['similarity_score'] == .99
    assert matches[0]['reference']['run_id'] == context['calls'][0]['run_id']
    assert review['mappings'][0]['semantic_support'] == 'not_assessed'


def test_proxy_and_count_words_are_candidates_not_automatic_violations(tmp_path):
    config, row, context = value(tmp_path)
    inventory(context, ['p1'])
    row['evaluation']['feature_mapping'][0]['rationale'] = 'Proxy extension; included to meet the minimum count.'
    review = audit.assemble(row, config, context)['review']
    assert {f['code'] for f in review['findings']} == {'mapping_scope_review', 'minimum_count_motivation'}
    assert {f['status'] for f in review['findings']} == {'review_needed'}


def test_no_knowledge_cd4_is_not_an_okf_violation_but_undocumented_baseline_is_flagged(tmp_path):
    config, row, context = value(tmp_path, nk=True)
    m = row['evaluation']['feature_mapping'][0]
    m.update(column='LAB__CD4 ABS #', concept='baseline CD4 count',
             rationale='General knowledge. Baseline timing is unverified.')
    review = audit.assemble(row, config, context)['review']
    assert review['counts']['confirmed_issue'] == 0
    assert {f['code'] for f in review['findings']} == {'timing_claim_review'}
    assert review['mappings'][0]['matcher_status'] == 'not_permitted_in_no_knowledge'


def test_no_knowledge_denied_attempt_is_not_described_as_successful_retrieval(tmp_path):
    config, row, context = value(tmp_path, nk=True)
    context['calls'][0]['tools'].insert(0, {'tool': 'okf_read', 'kind': 'knowledge', 'success': False, 'sequence': 0})
    review = audit.assemble(row, config, context)['review']
    finding = next(f for f in review['findings'] if f['code'] == 'no_knowledge_tool_attempt')
    assert finding['evidence']['reported_success'] is False
    assert 'denied attempt is not evidence' in finding['reason']


def test_review_identifiers_are_stable_and_execution_bound(tmp_path):
    config, row, context = value(tmp_path)
    first = audit.assemble(row, config, context)
    second = audit.assemble(row, config, context)
    assert first['review']['findings'] == second['review']['findings']
    other = deepcopy(first); other['audit_id'] = 'different-result'
    assert generation_review.review(other)['findings'][0]['id'] != first['review']['findings'][0]['id']


def test_developer_index_is_paged_and_preserves_source_execution_identity(monkeypatch):
    import developer_generation as dev
    class Conn:
        async def fetchval(self, sql, scope):
            assert scope == ['old', 'retry']
            return 45
        async def fetch(self, sql, scope, limit, offset):
            assert 'SELECT *' not in sql and 'match_trace' not in sql
            assert (scope, limit, offset) == (['old', 'retry'], 20, 20)
            return [{'result_id': 9, 'run_tag': 'old', 'trial': 0, 'hypothesis_skills': '["skill"]'},
                    {'result_id': 10, 'run_tag': 'retry', 'trial': 1, 'hypothesis_skills': ['skill']}]
    async def read(callback, stage):
        return await callback(Conn())
    monkeypatch.setattr(dev, 'read', read)
    monkeypatch.setattr(dev, 'tags', lambda tag: ['old', 'retry'])
    monkeypatch.setattr(dev.archive, 'config_for', lambda tag: {'pipeline_id': 'study', 'trials': 1})
    response = asyncio.run(dev.result_index('retry', 20, 20))
    assert response['total'] == 45 and response['offset'] == 20
    assert [r['run_tag'] for r in response['results']] == ['old', 'retry']
    assert [r['iteration'] for r in response['results']] == [1, 2]
    assert response['results'][0]['skill_titles'] == ['skill']
    assert response['review_loading'] == 'on_demand_per_result'


@pytest.mark.parametrize("field", ["concept_evidence_review", "question_semantic_review"])
def test_saved_semantic_review_is_exposed_without_reinterpreting_it(tmp_path, field):
    config, row, context = value(tmp_path)
    saved = {'version': field + '_v1', 'status': 'reviewed', 'question_id': 12,
             'concepts': [{'concept': 'Drug member', 'status': 'not_supported',
                           'reason': 'Only a class was named.', 'evidence': []}],
             'reviewer_run_id': 'reviewer', 'execution_effect': 'continue_with_recorded_findings'}
    row['evaluation'][field] = saved
    result = audit.assemble(row, config, context)
    assert result['concept_evidence_review'] == saved
    assert result['submission_review'] is None


def test_new_no_knowledge_csv_matcher_is_allowed_only_after_question_generation(tmp_path):
    config, row, context = value(tmp_path, nk=True)
    config['selection_search_policy'] = 'cosine_ranked_unique_combinations_v1'
    # Remove the deliberately contaminated OKF read from the NK fixture.
    context['calls'][0]['tools'] = [e for e in context['calls'][0]['tools'] if e['tool'] != 'okf_read']
    call = context['calls'][0]
    call['stage'] = 'hypothesis'
    matcher = {'tool': 'match_concept', 'kind': 'matcher', 'sequence': 1,
               'success': True, 'result': {'concept': 'marker', 'candidates': [
                   {'feature_name': 'marker', 'similarity_score': -.1, 'rank': 20}]}}
    call['tools'].insert(0, matcher)
    result = audit.assemble(row, config, context)
    assert not any(f['code'] == 'no_knowledge_tool_attempt' for f in result['review']['findings'])
    assert result['review']['mappings'][0]['matcher_candidates'][0]['candidate']['rank'] == 20
    assert not any(f.get('tool') == 'match_concept' for f in result['boundary_review']['flags'])
    call['stage'] = 'question0-1'
    result = audit.assemble(row, config, context)
    assert any(f['code'] == 'no_knowledge_tool_attempt' for f in result['review']['findings'])
