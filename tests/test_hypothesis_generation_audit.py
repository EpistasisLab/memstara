# This test imports local code from ../viewer/api/main.py and ../viewer/api/run_artifacts.py.
# Cases include "no knowledge uses its recorded inputs without claiming internal reasoning" and
# "review calls link their own frozen prompt".
# Some cases replace Path.glob and main.result with test doubles; follow those substitutions when
# interpreting the assertions.
"""Generation provenance must never cross execution boundaries or invent evidence."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'viewer/api'))
import hypothesis_audit as audit
import run_artifacts as archive
from memstara.pipeline.generation_audit import record


def fixture(tmp_path, *, nk=False, tag='original', loop=1):
    skill = 'hiv-no-knowledge' if nk else 'addiction-psychiatric'
    config = {'run_tag': tag, 'pipeline_id': 'study', 'pipeline_name': 'Study', 'trials': 1,
              'waves': 2, 'y_column': 'target', 'prompts': {f'board/hypothesis:{skill}': {
                  'system_prompt': ('General-knowledge-only evidence boundary' if nk else 'OKF-only evidence boundary')}}}
    mapping = [{'concept': 'Marker', 'column': 'marker', 'rationale': 'General knowledge rationale' if nk else 'Declared document rationale',
                'source_id': '' if nk else 'doc'}]
    row = {'run_tag': tag, 'result_id': 4, 'task_id': 9, 'trial': loop-1, 'hypothesis': 'Marker predicts target',
           'perspective': 'Does marker predict target?', 'columns_used': ['marker'], 'okf_concept_ids': [] if nk else ['doc'],
           'evaluation': {'skills': {'hypothesis': [skill]}, 'question_contract': {'source_ids': [] if nk else ['doc']},
                          'feature_mapping': mapping}}
    call = {'run_id': str(uuid4()), 'run_tag': tag, 'stage': 'hypothesis0', 'loop': loop, 'seq': 0,
            'skill': {'id': skill, 'hash': 'saved-version'}, 'status': 'completed',
            'knowledge_condition': 'no_okf' if nk else 'okf', 'allowed_tools': ['lookup_predictor_catalog','create_task']}
    read = {'server': 'memstara-okf', 'tool': 'okf_read', 'arguments': {'refs': 'doc'}, 'success': True,
            'result': json.dumps({'documents': [{'id': 'doc', 'text': 'Saved passage', 'knowledge_provenance': {'paths': [{'id': 'p1'}]}}]})}
    submit = {'server': 'memstara-blackboard', 'tool': 'create_task', 'success': True,
              'arguments': {'run_tag': tag, 'trial': loop-1, 'question_id': 7, 'columns': ['marker'],
                            'feature_mapping': mapping, 'path_uses': [] if nk else [{'source_id':'doc','path_id':'p1','rationale':'Declared use'}]},
              'result': json.dumps({'task_id': 9, 'status': 'ready'})}
    tools = [submit] if nk else [read, submit]
    steps = [{'id': 'step', 'sequence': 0, 'input': 'PRIVATE_THINKING', 'output': 'PRIVATE_THINKING',
              'llm_call': {'reasoning': 'PRIVATE_THINKING'}, 'tool_call': {'calls': tools}}]
    payload = {'run_id': call['run_id'], 'stage': call['stage'], 'loop': loop,
               'input': 'Actual supplied question and CSV definitions', 'allowed_tools': call['allowed_tools'], 'steps': steps}
    path = tmp_path/'trace.json'
    path.write_text(json.dumps(payload))
    call['step_evidence'] = {'path': path.name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    (tmp_path/'execution.json').write_text(json.dumps({'calls':[call]}))
    return config, row, call, payload


def test_no_knowledge_uses_its_recorded_inputs_without_claiming_internal_reasoning(tmp_path):
    config,row,call,_ = fixture(tmp_path,nk=True)
    value = audit.assemble(row,config,audit.loop_context('original',1,config,tmp_path))
    assert value['condition']=='general_knowledge_only' and value['status']=='recorded'
    assert value['question_ids']==[7] and value['predictor_evidence'][0]['source_read_status']=='not_applicable'
    assert value['boundary_review']['flags']==[]
    assert value['boundary_review']['prompt_contamination']=='not_semantically_assessed'
    assert 'PRIVATE_THINKING' not in json.dumps(value)
    assert value['calls'][0]['input'].startswith('Actual supplied')


def test_okf_read_is_not_claim_entailment_and_path_uses_remain_declared(tmp_path):
    config,row,_,_ = fixture(tmp_path)
    value=audit.assemble(row,config,audit.loop_context('original',1,config,tmp_path))
    assert value['source_ids_read']==['doc']
    assert value['predictor_evidence'][0]['source_read_status']=='recorded_read_in_this_loop'
    assert value['predictor_evidence'][0]['semantic_support']=='not_assessed'
    assert value['path_uses'][0][0]['path_id']=='p1'


def test_missing_and_tampered_evidence_never_pass_as_complete(tmp_path):
    config,row,_,_ = fixture(tmp_path)
    (tmp_path/'trace.json').write_text('{}')
    value=audit.assemble(row,config,audit.loop_context('original',1,config,tmp_path))
    assert value['status']=='partial' and value['source_ids_read']==[] and value['question_ids']==[]
    assert value['calls'][0]['coverage']=='not_recorded'


@pytest.mark.parametrize('change',[{'run_id':'different'},{'loop':2},{'stage':'ml'}])
def test_even_valid_hashes_cannot_relabel_other_agent_evidence(tmp_path,change):
    config,row,call,payload=fixture(tmp_path)
    payload.update(change)
    path=tmp_path/'trace.json'; path.write_text(json.dumps(payload))
    call['step_evidence']['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path/'execution.json').write_text(json.dumps({'calls':[call]}))
    assert audit.loop_context('original',1,config,tmp_path)['calls'][0]['coverage']=='not_recorded'


def test_symlink_and_absolute_paths_cannot_escape_run(tmp_path):
    run=tmp_path/'run';run.mkdir()
    (tmp_path/'outside.json').write_text('{}')
    (run/'escape').symlink_to(tmp_path/'outside.json')
    for path in ['escape','../outside.json',str(tmp_path/'outside.json')]:
        with pytest.raises(ValueError): audit.confined(run,path)


def test_no_knowledge_flags_attempts_even_if_tool_was_denied(tmp_path):
    config,row,call,payload=fixture(tmp_path,nk=True)
    payload['steps'][0]['tool_call']['calls'].append({'tool':'okf_search','success':False,'result':{'error':'Denied'}})
    path=tmp_path/'trace.json';path.write_text(json.dumps(payload))
    call['step_evidence']['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path/'execution.json').write_text(json.dumps({'calls':[call]}))
    value=audit.assemble(row,config,audit.loop_context('original',1,config,tmp_path))
    assert value['boundary_review']['status']=='review_required'
    assert value['boundary_review']['flags'][0]['tool']=='okf_search'


def test_task_receipt_never_links_by_task_number_alone(tmp_path):
    config,row,_,_=fixture(tmp_path)
    context=audit.loop_context('original',1,config,tmp_path)
    row['trial']=1
    value=audit.assemble(row,config,context)
    assert value['question_ids']==[] and value['status']=='partial'
    assert audit.audit_id('original',4)!=audit.audit_id('continued',4)


def test_rejections_and_catalog_checks_remain_in_order_without_private_payloads():
    value=audit.tools_from_steps([{'sequence':2,'tool_call':{'calls':[
        {'tool':'propose_questions','success':True,'arguments':{'questions':[]},'result':'{"rejected":[{"reason":"No mapping"}]}'},
        {'tool':'lookup_predictor_catalog','arguments':{'queries':['Marker'],'api_key':'secret-value'},'result':{'columns':['marker']}},
        {'tool':'read_file','arguments':{'path':'.env'},'result':'SECRET_CONTENT'},
    ]}}])
    assert [v['tool'] for v in value]==['propose_questions','lookup_predictor_catalog','read_file']
    assert value[0]['result']['rejected'][0]['reason']=='No mapping'
    assert 'secret-value' not in json.dumps(value) and 'SECRET_CONTENT' not in json.dumps(value)
    assert value[2]['payload_coverage']=='metadata_only'


def test_writer_is_per_call_and_does_not_read_prior_history(tmp_path,monkeypatch):
    config,_,call,_=fixture(tmp_path)
    monkeypatch.setattr(Path,'glob',lambda *a,**kw:pytest.fail('No history scan during recording'))
    record(tmp_path,call,'original')
    ref=call['generation_audit'];path=tmp_path/ref['path']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==ref['sha256']
    assert path.stat().st_mode & 0o777 == 0o600
    saved=json.loads(path.read_text())
    assert saved['run_tag']=='original' and saved['loop']==1 and saved['step_evidence']==call['step_evidence']
    other=dict(call,run_id=str(uuid4()),loop=2)
    record(tmp_path,other,'original')
    assert other['generation_audit']['path']!=ref['path']


def test_endpoint_rejects_result_from_another_execution(monkeypatch):
    import main
    monkeypatch.setattr(main,'result',AsyncMock(return_value={'result':{'run_tag':'original'}}))
    with pytest.raises(main.HTTPException) as error:
        asyncio.run(main.generation_audit(4,'continued'))
    assert error.value.status_code==404


def test_partial_archive_does_not_invent_a_catalog_or_tool_history(monkeypatch):
    monkeypatch.setattr(archive,'directory_for',lambda tag:None)
    value=audit.for_result({'run_tag':'old','result_id':1,'trial':0},config={})
    assert value['status']=='partial' and value['calls']==[] and value['question_ids']==[]
    assert value['boundary_review']['status']=='not_assessed'


def test_bulk_export_reads_each_manifest_once_without_cross_loop_receipts(tmp_path,monkeypatch):
    config,row,_,_=fixture(tmp_path)
    monkeypatch.setattr(archive,'directory_for',lambda tag:tmp_path)
    original=archive.read_json
    reads=[]
    def read(path):
        reads.append(path.name)
        return original(path)
    monkeypatch.setattr(archive,'read_json',read)
    contexts={}
    first=audit.for_result(row,config,contexts)
    later=audit.for_result(dict(row,result_id=5,trial=1),config,contexts)
    assert first['question_ids']==[7]
    assert later['question_ids']==[] and later['calls']==[]
    assert reads.count('execution.json')==1


def test_recording_failure_cannot_replay_or_change_a_scientific_action(tmp_path,monkeypatch):
    import memstara.pipeline.generation_audit as writer
    _,_,call,_=fixture(tmp_path)
    before=dict(call)
    def unavailable(*args):
        raise OSError('Disk full')
    monkeypatch.setattr(writer,'write_private',unavailable)
    writer.record(tmp_path,call,'original')
    assert call==before


@pytest.mark.parametrize("stage,prompt", [
    ("concept-evidence-review-7", "board/concept_evidence_review:"),
    ("question-review-7", "board/question_review:"),
])
def test_review_calls_link_their_own_frozen_prompt(tmp_path, stage, prompt):
    config, _, call, _ = fixture(tmp_path)
    call["stage"] = stage
    config["prompts"][prompt] = {"system_prompt": "Assess the supplied evidence"}
    context = audit.loop_context("original", 1, config, tmp_path, candidates=[call])
    instructions = context["calls"][0]["frozen_instructions"]
    assert [entry["key"] for entry in instructions] == [prompt]
