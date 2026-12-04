# This test imports local code from ../viewer/api/export_files.py and
# ../src/memstara/report_inputs.py.
# Cases include "classification and explicit feature attribution" and "saved explanation exports
# its disclosure without rewriting text".
# Some cases replace xai.request and xai.verify_artifact with test doubles; follow those
# substitutions when interpreting the assertions.
"""No model calls: deterministic provenance, immutable compatibility and handoffs."""
import asyncio
import copy
import json
from unittest.mock import AsyncMock

import pytest
from memstara.knowledge_sources.okf.path_reporting import build
from memstara import path_reporting as p
from memstara.knowledge_sources.okf.knowledge_provenance import document_provenance


def source(status='predicted'):
    edges = [{'evidence': 'observed'}, {'evidence': 'predicted'}] if status == 'mixed' else [{'evidence': status}]
    return {'id': 'source-A', 'declared_ref': 'alias-A', 'status': status,
            'provenance': document_provenance({'evidence': status,
                'metapath_instances': [{'id': 'path-1', 'edges': edges}]}, '')}


def setup(status='predicted'):
    provenance = {'sources': [source(status)], 'run_tag': 'run-a', 'trial': 0, 'question_id': 9}
    claims = [{'source_id': 'alias-A', 'path_id': 'path-1', 'rationale': 'Declared use'}]
    mapping = [{'column': 'FEATURE_A', 'concept': 'concept-A', 'source_id': 'alias-A',
                'evidence_path_id': 'path-1', 'retrieval_id': 'match-1', 'rationale': 'Selected mapping'}]
    provenance['path_reporting'] = build(provenance, mapping, ['FEATURE_A'], claims)
    task = {'run_tag': 'run-a', 'trial': 0, 'question_id': 9, 'task_id': 10,
            'evaluation': {'knowledge_provenance': provenance}}
    plan = {p.KEY: p.VERSION, 'run_tag': 'run-a', 'books': {'hypothesis': ['okf']}}
    return provenance, mapping, claims, task, plan


@pytest.mark.parametrize('status', ['observed', 'predicted', 'mixed', 'unknown'])
def test_classification_and_explicit_feature_attribution(status):
    provenance, _, _, task, plan = setup(status)
    result = p.handoff(plan, task)['evidence']
    assert result['paths'][0]['status'] == status
    assert result['features'][0]['links'][0]['source_id'] == 'source-A'
    assert bool(result['disclosure_required']) == (status in ('predicted', 'mixed'))
    assert result == provenance['path_reporting']


def test_no_inference_from_read_or_source_cooccurrence():
    prov, mappings, claims, _, _ = setup()
    assert not build(prov, mappings, ['FEATURE_A'], [])['disclosure_required']
    del mappings[0]['evidence_path_id']
    result = build(prov, mappings, ['FEATURE_A', 'FEATURE_B'], claims)
    assert result['disclosure_required']  # declared hypothesis-level use only
    assert all(f['status'] == 'unresolved' and not f['links'] for f in result['features'])
    claims[0].update(column='FEATURE_A', concept='concept-A')
    assert build(prov, mappings, ['FEATURE_A'], claims)['features'][0]['status'] == 'attributed'
    claims[0]['concept'] = 'not-the-question-concept'
    assert build(prov, mappings, ['FEATURE_A'], claims)['features'][0]['status'] == 'unresolved'


def test_unknown_conflicts_and_forged_client_status():
    prov, mappings, claims, _, _ = setup()
    prov['sources'][0]['provenance']['diagnostics'] = ['conflicting_evidence_declarations']
    claims[0]['status'] = 'predicted'
    r = build(prov, mappings, ['FEATURE_A'], claims)
    assert r['paths'][0]['status'] == 'unknown' and not r['disclosure_required']


def test_distinct_paths_and_partial_coverage():
    prov, mappings, claims, _, _ = setup()
    b = source('observed'); b['id'] = b['declared_ref'] = 'source-B'
    prov['sources'].append(b)
    claims += [{'source_id': 'source-B', 'path_id': 'path-1', 'rationale': 'Another used path'},
               {'source_id': 'missing', 'path_id': 'invented', 'rationale': 'Invalid'}]
    r = build(prov, mappings, ['FEATURE_A'], claims)
    assert [i['status'] for i in r['paths']] == ['predicted', 'observed', 'unknown']
    assert r['coverage'] < 1 and r['disclosure_required']
    assert r['status'] == 'partial_or_unknown'


def test_no_knowledge_never_copies_graph_even_if_contaminated_metadata_exists():
    _, _, _, task, plan = setup()
    plan['knowledge_mode'] = 'llm_only'
    r = p.handoff(plan, task)
    assert r['evidence']['status'] == 'not_applicable'
    assert 'source-A' not in json.dumps(r) and not r['evidence']['paths']
    assert p.audit(r, 'No retrieved knowledge')['status'] == 'not_applicable'


def test_identity_integrity_and_unknown_history():
    _, _, _, task, plan = setup()
    other = copy.deepcopy(task); other['run_tag'] = 'other'
    with pytest.raises(ValueError, match='another execution'): p.handoff(plan, other)
    other = copy.deepcopy(task); other['trial'] = 1
    with pytest.raises(ValueError, match='identity'): p.handoff(plan, other)
    other = copy.deepcopy(task); other['evaluation']['knowledge_provenance']['path_reporting']['status'] = 'forged'
    with pytest.raises(ValueError, match='integrity'): p.handoff(plan, other)
    assert p.handoff({}, task) is None
    del task['evaluation']['knowledge_provenance']['path_reporting']
    assert p.handoff(plan, task)['evidence']['status'] == 'unavailable'


def test_version_freeze_preserves_resumes_without_changes():
    state = {'seed': 42, 'books': {'hypothesis': ['okf']}}
    before = copy.deepcopy(state); p.freeze(state, None)
    assert state == {**before, p.KEY: p.VERSION}
    p.freeze(state, before); assert state == before
    p.freeze(state, {p.KEY: p.VERSION}); assert p.enabled(state)


def test_disclosure_findings_nonblocking_and_not_semantic_certification():
    _, _, _, task, plan = setup(); h = p.handoff(plan, task)
    assert p.audit(h, 'Plain report')['status'] == 'review_required'
    good = 'source-A path-1: predicted relationships require independent validation.'
    assert p.audit(h, good)['status'] == 'lexical_check_passed'
    assert p.audit(h, good)['semantic_correctness'] == 'not_assessed'
    assert not p.audit(h, '')['blocking']
    assert p.audit(h, 'source-A path-1: no predicted paths. No validation is required.')['status'] == 'review_required'


def test_branch_same_common_evidence_and_legacy_report_delivery(tmp_path):
    from memstara.report_inputs import execute
    _, _, _, task, plan = setup()
    branch = copy.deepcopy(task); branch['task_id'] = 11
    branch['evaluation']['interpretation_branch'] = {'source_task_id': 10}
    assert p.handoff(plan, task) == p.handoff(plan, branch)
    task.update(result_id=30, model='logistic_regression', hypothesis='A question', interpretation='Original analysis')
    invoke = AsyncMock(return_value=('No disclosure in this report', {'status': 'completed'}))
    text, entry = asyncio.run(execute(plan, 1, tmp_path, ('agent',), {'registry':None},
                         invoke, AsyncMock(return_value={'results':[task]})))
    saved = json.loads((tmp_path/'report_io/loop-1-result-30-output.json').read_text())
    assert entry['status'] == 'completed' and saved['output'] == text
    assert saved['path_disclosure']['input'] == p.handoff(plan, task)
    assert saved['path_disclosure']['audit']['status'] == 'review_required'
    assert 'source-A' in invoke.call_args.args[1]
    assert invoke.await_count == 1


def test_specialist_interpreter_exact_handoff_and_old_shape(monkeypatch):
    from memstara import specialist_xai as xai
    from memstara.ml_configuration import MODEL_SKILLS
    _, _, _, task, plan = setup()
    skill = next(iter(xai.SKILLS)); ml_skill, model = next(iter(MODEL_SKILLS.items()))
    spec = {'skills': {skill: {'source_sha256': 'skillhash'}}}
    monkeypatch.setattr(xai, 'request', lambda *args: spec)
    monkeypatch.setattr(xai, 'verify_artifact', lambda *args: None)
    plan.update(config_hash='cfg', books={'interpreter':[skill], 'ml':[ml_skill], 'hypothesis':['okf']})
    task['evaluation']['model_results'] = {model:{'model':model,'auc':.7,'features':['FEATURE_A'],
        'data_quality':{},'evaluation':{'replicates':[]},
        'specialist_xai':{'status':'completed','request_sha256':xai.digest(spec),'items':[]}}}
    h = xai.handoff(plan, task, 'interpret#1')
    assert h['path_provenance'] == p.handoff(plan, task)
    old = dict(plan); old.pop(p.KEY)
    legacy = xai.handoff(old, task, 'interpret#1')
    assert 'path_provenance' not in legacy
    assert {k:v for k,v in h.items() if k != 'path_provenance'} == legacy


def test_task_provenance_reads_archived_annotations_and_preserves_legacy(tmp_path):
    original, mappings, claims, _, plan = setup()
    config = tmp_path/'config.json'; config.write_text('{}')
    (tmp_path/'knowledge_reads.jsonl').write_text(json.dumps({'results':[
        {'status':'read','id':'source-A','ref':'alias-A','knowledge_provenance':source()['provenance']}
    ]})+'\n')
    kwargs=dict(run_tag='run-a',trial=0,question_id=9,path_uses=claims)
    new=p.task_provenance(['alias-A'],str(config),snapshot=plan,mappings=mappings,columns=['FEATURE_A'],**kwargs)
    old=p.task_provenance(['alias-A'],str(config),snapshot={},**kwargs)
    assert {k:v for k,v in new.items() if k!='path_reporting'}==old
    assert new['path_reporting']['disclosure_required']
    assert new['path_reporting']['features'][0]['status']=='attributed'


def test_specialist_explanation_receives_direct_evidence_and_records_omission(tmp_path, monkeypatch):
    from memstara import specialist_explanation as e, specialist_xai as xai
    monkeypatch.setenv('MEMSTARA_OUTPUT_DIR', str(tmp_path))
    _, _, _, task, plan=setup()
    h=p.handoff(plan,task)
    model={'attributions':[{'explanation_id':'xai-1','method':'shap','status':'completed'}]}
    value={'source_task_id':10,'run_tag':'run-a','trial':0,'models':{'fixture':model},
           'method':'shap','skill':'shared-shap','path_provenance':h}
    task['hypothesis']='Fixture hypothesis'
    monkeypatch.setattr(xai,'handoff',lambda *args:value)
    payload={'task':task,'handoff':value,'worker':'interpret#1','interpretation':'No origin mentioned'}
    monkeypatch.setattr(e,'read_receipt',lambda receipt:payload)
    row={**task,'result_id':30,'evaluation':{**task['evaluation'],'interpretations_complete':True,
          'model_results':{'fixture':{'specialist_xai':{'items':model['attributions']}}},
          'interpretations':[{'status':'done','text':payload['interpretation'],'specialist':{'path':'fixture'}}]}}
    handed=e.handoffs(plan,[row],1)
    assert handed[0]['path_provenance']==h
    prepared={'payload':{'results':handed,'run_tag':'run-a','config_hash':'cfg','loop':1,'expert':'fixture'},
              'receipt':{'path':'input'},'prompt':'Fixture prompt'}
    entry=e.finish(prepared,'Plain output',{'status':'completed'},tmp_path)
    findings=entry['specialist_explanation']['path_disclosures']
    assert findings[0]['result_id']==30
    assert findings[0]['audit']['status']=='review_required'
    assert entry['specialist_explanation']['status']=='completed'


def test_complete_export_keeps_the_same_evidence(tmp_path, monkeypatch):
    import sys
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'viewer/api'))
    from export_files import evidence_rows
    _,_,_,task,_=setup()
    row={**task,'result_id':30}
    records=list(evidence_rows([{'run_tag':'run-a','results':[row]}]))
    saved=next(r for r in records if r['record_type']=='result')
    assert saved['record.evaluation']['knowledge_provenance']['path_reporting']==task['evaluation']['knowledge_provenance']['path_reporting']


def test_saved_explanation_exports_its_disclosure_without_rewriting_text(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'viewer/api'))
    from explanation_outputs import saved_outputs
    from memstara.report_inputs import execute
    _,_,_,task,plan=setup()
    task.update(result_id=30, hypothesis='Question',interpretation='Saved interpretation')
    asyncio.run(execute(plan,1,tmp_path,('agent',),{'registry':None},
                AsyncMock(return_value=('Original report',{'status':'completed'})),
                AsyncMock(return_value={'results':[task]})))
    out=saved_outputs(tmp_path,'run-a')[0]
    assert out['text']=='Original report'
    assert out['result_id']==30 and out['path_disclosure']['audit']['status']=='review_required'
