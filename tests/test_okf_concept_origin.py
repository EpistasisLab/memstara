# This test imports local code from ../src/memstara/mcp_servers/blackboard.py and
# ../src/memstara/pipeline/stage_contracts.py.
# Cases include "origin is bound to actual returned text and position" and "interpreted label
# keeps verified quote and roundtrips".
import json

import pytest

from memstara.pipeline import okf_concept_origin as origin
from memstara.pipeline import question_isolation as isolation
from memstara.pipeline.stage_contracts import question_tool_names


@pytest.fixture
def receipt(tmp_path, monkeypatch):
    plan={'run_tag':'run-a','question_input_policy':isolation.VERSION,
          'question_concept_origin_policy':origin.VERSION,'y_column':'outcome'}
    config=tmp_path/'config.json';config.write_text(json.dumps(plan))
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG',str(config))
    packet=origin.save_packet(config,2,{'documents':[{'id':'source/a','text':'Condition Alpha is linked to Condition Beta.'}]})
    item={'origin_wave':2,'predictor_concepts':['Condition Alpha'],'source_ids':['source/a'],
          'concept_origins':[{'concept':'Condition Alpha','packet_id':packet,'source_id':'source/a',
                              'evidence_quote':'Condition Alpha is linked to Condition Beta.'}]}
    return plan,item


def test_origin_is_bound_to_actual_returned_text_and_position(receipt):
    plan,item=receipt
    checked=origin.validate(item,plan)
    assert checked[0]['source_text_sha256']
    assert origin.validate({**item,'concept_origins':checked},plan)==checked
    for bad in [{'run_tag':'other'}, {'run_tag':None}]:
        with pytest.raises(ValueError,match='belong'):origin.validate(item,{**plan,**bad})
    with pytest.raises(ValueError,match='belong'):origin.validate({**item,'origin_wave':3},plan)


@pytest.mark.parametrize('change',[
    {'evidence_quote':'Invented Condition Alpha'},
    {'source_id':'source/b'},
    {'packet_id':'../escape'},
    {'concept':'Condition Alpha history'},
])
def test_unreturned_sources_and_added_concepts_are_rejected(receipt,change):
    plan,item=receipt
    item['concept_origins'][0].update(change)
    with pytest.raises(ValueError):origin.validate(item,plan)


def test_older_plan_accepts_interpreted_label_and_preserves_original_quote(receipt):
    plan,item=receipt
    item['predictor_concepts']=['Condition Alpha history']
    item['concept_origins'][0]['concept']='Condition Alpha history'
    checked, = origin.validate(item, plan)
    assert checked['concept_label_basis'] == 'agent_interpretation'
    assert checked['evidence_quote'] == 'Condition Alpha is linked to Condition Beta.'


def test_new_stage_cannot_search_or_read_arbitrary_ids_and_nk_unchanged(receipt):
    plan,_=receipt
    names=origin.TOOLS|isolation.TOOLS|{'match_concepts','describe_dataset','read_file'}
    tools=isolation.tools_for([{'tool_name':n} for n in names],plan)
    assert {t['tool_name'] for t in tools}==origin.TOOLS
    assert question_tool_names(plan)==origin.TOOLS
    nk={**plan,'no_knowledge_condition':True}
    assert question_tool_names(nk)=={'propose_questions'}
    assert not origin.enabled(nk)
    assert isolation.allowed_tools(plan) == origin.TOOLS
    assert isolation.allowed_tools(nk) == {'propose_questions'}


def test_historical_policies_stay_frozen():
    assert origin.frozen_policy(None)==origin.VERSION
    assert origin.frozen_policy({}) is None
    assert origin.frozen_policy({'question_concept_origin_policy':origin.VERSION})==origin.VERSION


def test_question_contract_roundtrip_keeps_origin_receipts(receipt):
    from test_question_contract import PLAN, ITEM
    from memstara.pipeline.question_contract import make_contract, validate_saved, question_text
    plan,item=receipt
    plan={**PLAN,**plan}
    item={**ITEM,**item, 'target':plan['y_column'], 'rationale':'The source describes Condition Alpha linked to Condition Beta.'}
    item.pop('proposed_mapping',None)
    contract=make_contract(item,plan)
    assert contract['concept_origins'][0]['packet_id']==item['concept_origins'][0]['packet_id']
    assert validate_saved(contract,question_text(contract),plan)==contract


def test_browse_receipt_is_used_by_semantic_review_only_before_submission(tmp_path):
    import hashlib
    from memstara.pipeline.concept_evidence_review import receipt_evidence
    trace={'run_id':'writer','stage':'question0-1','loop':1,'steps':[
        {'tool_call':{'tool':'okf_browse','result':{'documents':[{'id':'s','text':'Source concept.'}]}}},
        {'tool_call':{'tool':'propose_questions','result':{'added':[{'question_id':1}]}}},
        {'tool_call':{'tool':'okf_browse','result':{'documents':[{'id':'late','text':'Do not use.'}]}}}]}
    path=tmp_path/'trace.json';path.write_text(json.dumps(trace))
    call={**{k:trace[k] for k in ('run_id','stage','loop')},'step_evidence':{'path':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}}
    assert [r['source_id'] for r in receipt_evidence(tmp_path,call,1)]==['s']


def test_published_mcp_schema_exposes_origin_fields():
    import asyncio
    from memstara.mcp_servers.blackboard import mcp
    tool=next(t for t in asyncio.run(mcp.list_tools()) if t.name=='propose_questions')
    definitions=tool.inputSchema['$defs']
    assert 'concept_origins' in definitions['QuestionProposal']['properties']
    assert 'concept_origins' not in definitions['QuestionProposal']['required']  # NK compatibility
    assert set(definitions['ConceptOrigin']['required'])=={'concept','packet_id','source_id','evidence_quote'}


@pytest.mark.parametrize('json_encoded',[False,True])
def test_real_mcp_argument_validation_preserves_concept_origins(receipt,monkeypatch,json_encoded):
    import asyncio
    from test_question_contract import PLAN
    from memstara.mcp_servers.blackboard import mcp
    plan,item=receipt
    plan={**PLAN,**plan}
    item={**item,'okf_tags':['synthetic'],'rationale':'The source links Condition Alpha to Condition Beta.'}
    captured=[]
    async def inspect_contract(contract,active):
        captured.append(contract)
        # Stop before DB access: this test targets the actual MCP transport validation.
        return {'code':'test_probe','why':'Captured validated contract; no database write'}
    monkeypatch.setattr('memstara.evaluation.active_plan',lambda:plan)
    monkeypatch.setattr('memstara.pipeline.question_repair.preflight_mapping',inspect_contract)
    monkeypatch.setattr('memstara.pipeline.question_repair.save_feedback',lambda *args:None)
    arguments={'questions':json.dumps([item]) if json_encoded else [item], 'origin_run':plan['run_tag'], 'origin_wave':2,'writer':'question'}
    asyncio.run(mcp.call_tool('propose_questions',arguments))
    assert len(captured)==1, 'MCP validation must retain origins before preflight'
    assert captured[0]['concept_origins'][0]['packet_id']==item['concept_origins'][0]['packet_id']
    assert captured[0]['concept_origins'][0]['evidence_quote']==item['concept_origins'][0]['evidence_quote']


def test_saved_review_revalidates_from_original_packets(receipt):
    plan, item = receipt
    entry = item["concept_origins"][0]
    plan["hypothesis_policy"] = {"concept_path_citations": True, "concept_path_review": "concept_path_review_v1"}
    visible = {entry["packet_id"]: set()}
    entry.update(path_citations=[], path_review={"declaration": "none_reviewed", "excluded": []})
    checked = origin.validate(item, {**plan, "offered_review_paths": visible})
    assert checked[0]["path_review"]["status"] == "no_paths_offered"
    assert origin.validate({**item, "concept_origins": checked}, {**plan, "_revalidate_saved_review": True}) == checked
    with pytest.raises(ValueError, match="not offered"):
        origin.validate(item, {**plan, "offered_review_paths": {}})


def test_interpreted_label_keeps_verified_quote_and_roundtrips(receipt):
    from memstara.pipeline.source_discovery import AGENT_LABEL

    plan, item = receipt
    plan["hypothesis_policy"] = {"concept_label_policy": AGENT_LABEL}
    item["predictor_concepts"] = ["Alpha symptoms"]
    item["concept_origins"][0]["concept"] = "Alpha symptoms"
    checked = origin.validate(item, plan)
    assert checked[0]["concept_label_basis"] == "agent_interpretation"
    assert checked[0]["evidence_quote"] == item["concept_origins"][0]["evidence_quote"]
    assert origin.validate({**item, "concept_origins": checked}, plan) == checked
    item["concept_origins"][0]["evidence_quote"] = "Unreported claim."
    with pytest.raises(ValueError, match="exactly"):
        origin.validate(item, plan)
