# This test imports local code from ../src/memstara/comparisons.py and
# ../src/memstara/mcp_servers/blackboard.py.
# Cases include "nonempty guided count exception is explicit" and "cannot change fixed target or
# lose mapping identity".
# Some cases replace bb._pipeline_run with test doubles; follow those substitutions when
# interpreting the assertions.
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from test_feature_selection import plan
from memstara.pipeline import feature_selection as fs, question_contract as qc
from memstara.pipeline.continuation_review import VERSION
from memstara.pipeline.evidence_review import VERSION as EVIDENCE_VERSION


def configured():
    p = plan()
    p.update(continuation_review_policy=VERSION,
             experiment_policy={'version':'independent_replicates_v1'},
             question_feasibility_policy='explicit_columns_v1', evidence_review_policy=EVIDENCE_VERSION)
    return p


def proposal(p):
    return qc.make_contract({'origin_wave':0, 'predictor_concepts':['Concept A','Concept B'],
        'rationale':'Only two measurements could be mapped; support remains unverified.', 'source_ids':[],
        'proposed_mapping':[{'concept':c, 'column':f'x{i}', 'source_id':'',
            'rationale':'Proposed proxy; no retrieved evidence verifies equivalence.', 'mapping_kind':'unsupported'}
            for i,c in enumerate(['Concept A','Concept B'])]}, p)


@pytest.mark.parametrize('count',[1,2,3,21])
def test_nonempty_guided_count_exception_is_explicit(count):
    p=configured()
    result=fs.validate([f'x{i}' for i in range(count)],p,0)
    assert result['requirement_exception']['actual_count']==count
    assert result['requirement_exception']['execution_effect']=='continue_with_recorded_exception'


@pytest.mark.parametrize('columns',[[],['x0','x0'],['x0','Y'],['not_a_column']])
def test_unusable_inputs_still_rejected(columns):
    with pytest.raises(ValueError): fs.validate(columns,configured(),0)


def test_historical_and_controlled_contracts_are_not_silently_relaxed():
    p=configured()
    p['continuation_review_policy']='independent_review_continuation_v1'
    with pytest.raises(ValueError): fs.validate(['x0','x1'],p,0)
    p=configured();p['controlled_comparison']={'feature_count':4}
    with pytest.raises(ValueError): fs.validate(['x0','x1'],p,0)


def test_question_task_and_data_handoff_keep_exceptions(tmp_path,monkeypatch):
    from memstara.mcp_servers import blackboard as bb
    from memstara.pipeline.question_repair import preflight_mapping
    from memstara.comparisons import write_context
    p=configured(); contract=proposal(p)
    assert qc.validate_saved(contract,qc.question_text(contract),p)==contract
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG',str(tmp_path/'config.json'))
    monkeypatch.setenv('MEMSTARA_OUTPUT_DIR',str(tmp_path))
    monkeypatch.setattr('memstara.evaluation.active_plan',lambda:p)
    monkeypatch.setattr(bb,'_pipeline_run',lambda:'test')
    assert asyncio.run(preflight_mapping(contract,p)) is None
    conn=AsyncMock();conn.transaction=MagicMock(return_value=AsyncMock());conn.fetchval.return_value=7
    conn.fetchrow.side_effect=[{'text':qc.question_text(contract),'question_contract':contract,
                               'origin_run':'test','claimed_run':'test'},None]
    monkeypatch.setattr(bb.asyncpg,'connect',AsyncMock(return_value=conn))
    result=json.loads(asyncio.run(bb.create_task('test',0,qc.question_text(contract),qc.hypothesis_text(contract),
                 ['x0','x1'],'Y',[],7,contract['proposed_mapping'])))
    assert result.get('task_id')==7,result
    evaluation=json.loads(conn.fetchval.call_args.args[-1])
    codes={f['code'] for f in evaluation['evidence_review']['findings']}
    assert {'feature_count_outside_requested_range','declared_unsupported','source_excerpt_unavailable'} <= codes
    assert evaluation['feature_mapping']==contract['proposed_mapping']
    csv=tmp_path/'subset.csv';csv.write_text('x0,x1,Y\n1,2,0\n')
    task={'trial':0,'columns':['x0','x1'],'y_column':'Y','evaluation':evaluation}
    write_context(csv,task,p)  # no count rejection between Data and ML
    assert fs.validate_measured(['x0','x1'],evaluation['feature_selection'])==['x0','x1']


def test_cannot_change_fixed_target_or_lose_mapping_identity():
    p=configured(); c=proposal(p)
    c['target']='OTHER'
    with pytest.raises(ValueError): qc.validate_saved(c,qc.question_text(c),p)
    c=proposal(p)
    with pytest.raises(ValueError): qc.validate_mapping(c['proposed_mapping'],c,['x0','x2'],[])
