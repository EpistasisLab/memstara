# This test imports local code from ../src/memstara/knowledge_provenance.py and
# ../src/memstara/pipeline/no_knowledge.py.
# Cases include "evidence shard returns existing row ids without changing source" and "mcp schema
# exposes preview and optional mapping evidence".
# Some cases replace review.source_path and review.evaluate with test doubles; follow those
# substitutions when interpreting the assertions.
import json
from copy import deepcopy

from memstara.pipeline import evidence_review as review
from memstara.knowledge_sources.okf.knowledge_provenance import document_provenance


FIELDS = {'type': 'Metapath Evidence', 'schema_id': 'mp001', 'terminus': 'opioid abuse', 'evidence': 'observed'}
BODY = 'Evidence for a schema.\n\n| # | origin (HIV) | bridge | specificity (PDW) | busiest node (degree) |\n|---|---|---|---|---|\n| 1 | Origin | anemia D64.9 → Morphine | 0.1 | 2 |\n| 2 | Origin | anemia D64.9 → Oxycodone | 0.1 | 2 |'


def test_evidence_shard_returns_existing_row_ids_without_changing_source():
    before = deepcopy(FIELDS)
    result = document_provenance(FIELDS, BODY)
    assert [p['path_id'] for p in result['paths']] == ['1', '2']
    assert result['path_inventory']['row_count'] == 2
    assert result['path_inventory']['status'] == 'recorded'
    assert [p['row_sha256'] for p in result['paths']] == [p['row_sha256'] for p in result['path_inventory']['rows']]
    assert FIELDS == before
    assert document_provenance({}, BODY)['paths'] == []
    assert document_provenance(FIELDS, '```\n' + BODY + '\n```')['paths'] == []


def test_unrelated_following_table_is_not_accepted():
    text = BODY + '\n\n| # | note |\n|---|---|\n| 99 | not a path |'
    result = document_provenance(FIELDS, text)
    assert [p['path_id'] for p in result['paths']] == ['1', '2']
    assert result['path_inventory']['row_count'] == 2


def test_legacy_instance_ids_stay_unchanged_and_duplicates_ambiguous():
    body = '# Instances\n| # | path |\n|---|---|\n| 7 | A |\n| 7 | B |'
    result = document_provenance({'evidence': 'observed'}, body)
    assert [p['path_id'] for p in result['paths']] == ['7', '7']
    assert all(p['diagnostic'] == 'duplicate_path_id' for p in result['paths'])


def case(tmp_path):
    config = tmp_path / 'config.json'
    plan = {'run_tag': 'r', 'trials': 1, 'books': {'hypothesis': ['okf']}, 'evidence_review_policy': review.VERSION}
    config.write_text(json.dumps(plan))
    doc = {'id': 'source', 'text': BODY, 'knowledge_provenance': document_provenance(FIELDS, BODY)}
    review.record_reads(str(config), [doc])
    mapping = [{'column': 'anemia', 'concept': 'anemia', 'source_id': 'source', 'rationale': 'Recorded code.',
                'mapping_kind': 'direct', 'evidence_quote': 'anemia D64.9', 'evidence_path_id': '1'}]
    return config, plan, mapping


def test_literal_quote_match_never_certifies_semantic_support(tmp_path):
    config, plan, mapping = case(tmp_path)
    review.preview(plan, str(config), 0, 'hypothesis', mapping, 'Anemia?')
    value = review.final_review(plan, str(config), 0, mapping, 'Anemia?')
    assert value['findings'] == []
    assert value['mappings'][0]['quote_status'] == 'literal_match_only'
    assert value['semantic_support'] == 'not_assessed' and value['execution_effect'] == 'none'


def test_multiple_returned_sections_do_not_erase_prior_quote(tmp_path):
    config, plan, mapping = case(tmp_path)
    review.record_reads(str(config), [{'id': 'source', 'text': 'A second section.',
                                      'knowledge_provenance': document_provenance(FIELDS, BODY)}])
    result = review.evaluate(plan, str(config), 0, mapping, 'Anemia?')
    assert result['mappings'][0]['quote_status'] == 'literal_match_only'
    for n in range(12):
        review.record_reads(str(config), [{'id': 'source', 'text': f'Section {n}',
                                          'knowledge_provenance': document_provenance(FIELDS, BODY)}])
    record = json.loads(review.source_path(str(config), 'source').read_text())
    assert len(record['excerpts']) == 8
    assert 'quote_not_in_returned_excerpt' in {f['code'] for f in review.evaluate(plan, str(config), 0, mapping, 'Q')['findings']}


def test_unsupported_proxy_fake_quote_and_path_are_visible_not_blocking(tmp_path):
    config, plan, mapping = case(tmp_path)
    mapping[0].update(mapping_kind='unsupported', evidence_quote='not in source', evidence_path_id='invented',
                      rationale='Neither retrieved document names the diagnosis.')
    result = review.final_review(plan, str(config), 0, mapping, 'Question')
    codes = {f['code'] for f in result['findings']}
    assert {'declared_unsupported', 'quote_not_in_returned_excerpt', 'path_not_returned', 'support_statement_review'} <= codes
    assert 'error' not in result and result['execution_effect'] == 'none'


def test_no_knowledge_never_opens_source_cache(tmp_path, monkeypatch):
    config, plan, mapping = case(tmp_path)
    plan['knowledge_mode'] = 'llm_only'
    mapping[0].update(source_id='', evidence_quote='', evidence_path_id='', rationale='General knowledge. Timing unknown.')
    def forbidden(*a):
        raise AssertionError('No Knowledge opened a graph cache')
    monkeypatch.setattr(review, 'source_path', forbidden)
    value = review.evaluate(plan, str(config), 0, mapping, 'baseline anemia')
    assert value['mappings'][0]['quote_status'] == 'not_applicable'
    assert [f['code'] for f in value['findings']] == ['timing_claim_review']


def test_preview_budget_survives_restart_and_final_is_always_allowed(tmp_path):
    config, plan, mapping = case(tmp_path)
    original = deepcopy(mapping)
    first = review.preview(plan, str(config), 0, 'hypothesis', mapping, 'Question')
    assert first['remaining_previews'] == 0
    second = review.preview(json.loads(config.read_text()), str(config), 0, 'hypothesis', mapping, 'Revised')
    assert second['status'] == 'preview_budget_exhausted'
    final = review.final_review(plan, str(config), 0, mapping, 'Revised')
    assert final['preview_record'] and final['execution_effect'] == 'none'
    saved = json.loads((tmp_path / final['preview_record']).read_text())
    assert saved['candidate']['text'] == 'Question' and mapping == original
    assert (tmp_path / 'evidence_review').stat().st_mode & 0o077 == 0


def test_old_run_disabled_and_other_run_cache_not_used(tmp_path):
    config, plan, mapping = case(tmp_path)
    old = {k: v for k, v in plan.items() if k != 'evidence_review_policy'}
    assert review.final_review(old, str(config), 0, mapping, 'Q') is None
    assert review.preview(old, str(config), 0, 'question', mapping, 'Q')['status'] == 'disabled_for_this_saved_execution'
    plan['run_tag'] = 'other'
    assert review.final_review(plan, str(config), 0, mapping, 'Q')['findings'][0]['code'] == 'source_excerpt_unavailable'


def test_review_failure_is_recorded_without_submission_error(tmp_path, monkeypatch):
    config, plan, mapping = case(tmp_path)
    monkeypatch.setattr(review, 'evaluate', lambda *a: (_ for _ in ()).throw(OSError('disk error')))
    result = review.final_review(plan, str(config), 0, mapping, 'Q')
    assert result['status'] == 'review_unavailable' and result['execution_effect'] == 'none'


def test_task_creation_persists_warnings_without_rejecting_candidate(monkeypatch, tmp_path):
    import asyncio
    from test_question_contract import conn_fixture, PLAN, ITEM
    from memstara.mcp_servers import blackboard as bb
    from memstara.pipeline import question_contract as qc
    conn = conn_fixture(monkeypatch)
    plan = {**PLAN, 'trials': 1, 'books': {'hypothesis': ['okf']}, 'evidence_review_policy': review.VERSION}
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: plan)
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(tmp_path / 'config.json'))
    contract = qc.make_contract(ITEM, plan)
    conn.fetchrow.return_value = {'text': qc.question_text(contract), 'question_contract': contract,
                                 'origin_run': 'new-run', 'claimed_run': 'new-run'}
    conn.fetchval.return_value = 20
    reply = json.loads(asyncio.run(bb.create_task('new-run', 0, qc.question_text(contract),
                        qc.hypothesis_text(contract), ['FEATURE_A'], 'FIXED_TARGET', ['path1'], 10,
                        feature_mapping=[{'column': 'FEATURE_A', 'concept': 'lactate', 'source_id': 'path1',
                                          'rationale': 'No supported diagnosis.', 'mapping_kind': 'unsupported'}])))
    assert reply['task_id'] == 20
    stored = json.loads(conn.fetchval.call_args.args[-1])['evidence_review']
    assert stored['execution_effect'] == 'none' and stored['findings']


def test_new_no_knowledge_tools_allow_only_local_review_plus_original_tools(monkeypatch):
    from memstara.pipeline.no_knowledge import tools_for_condition
    monkeypatch.setattr('memstara.evaluation.active_plan', lambda: {'evidence_review_policy': review.VERSION})
    tools = [{'tool_name': name} for name in ['review_candidate', 'okf_read', 'match_concepts', 'lookup_predictor_catalog']]
    assert [t['tool_name'] for t in tools_for_condition(tools)] == ['review_candidate', 'lookup_predictor_catalog']


def test_mcp_schema_exposes_preview_and_optional_mapping_evidence():
    import asyncio
    from memstara.mcp_servers.blackboard import mcp
    tools = {t.name: t.inputSchema for t in asyncio.run(mcp.list_tools())}
    assert 'review_candidate' in tools
    serialized = json.dumps(tools['create_task'])
    assert all(field in serialized for field in ('mapping_kind', 'evidence_quote', 'evidence_path_id'))
