# This test imports local code from ../src/memstara/pipeline/core.py and
# ../src/memstara/pipeline/failures.py.
# Cases include "recorded stage names resolve without renaming" and "reviewer json survives motoro
# output unwrapping".
import json
from types import SimpleNamespace

import pytest

from memstara.pipeline import core, stage_contracts as contracts
from memstara.pipeline.call_policy import prepare_call, response_text
from memstara.pipeline.failures import require_tools
from memstara.pipeline.scientific_policy import check_primary_tools


@pytest.mark.parametrize('stage,key', [('question0-1','question'), ('concept-evidence-review-7','concept_evidence_review'),
    ('hypothesis2','hypothesis'), ('data#1','data'), ('ml#1','ml'), ('interpret#2','interpreter'), ('report','report')])
def test_recorded_stage_names_resolve_without_renaming(stage,key):
    assert contracts.stage_key(stage) == key


def test_worker_compatibility_and_readable_inventory():
    assert set(core.BOARD_TOOLS) == {'hypothesis','data','ml','interpreter','report'}
    assert "describe_dataset" not in core.BOARD_TOOLS["hypothesis"]
    assert "describe_dataset" in core.BOARD_TOOLS["data"]
    for key in contracts.WORKER_KEYS:
        assert core.BOARD_TOOLS[key] == contracts.CONTRACTS[key].tools
        assert core.BOARD_SERVERS[key] == contracts.CONTRACTS[key].servers
        assert core.BOARD_AGENT_NAMES[key] == 'memstara-board-' + key
    assert len(json.loads(json.dumps(contracts.describe()))['stages']) == 7


@pytest.mark.parametrize('mode', ['legacy','isolated','no_okf'])
@pytest.mark.parametrize('report_only,no_curator', [(False,False),(True,False),(False,True)])
def test_provisioned_tools_satisfy_shared_startup_requirements(monkeypatch,tmp_path,mode,report_only,no_curator):
    plan = {} if mode=='legacy' else {'question_input_policy':contracts.QUESTION_INPUT_POLICY}
    if mode=='no_okf':plan['knowledge_policy']={'mode':'no_okf'}
    monkeypatch.setattr('memstara.evaluation.active_plan',lambda:plan)
    names = {n for stage in contracts.STAGES for n in stage.tools} | {'read_question_catalog'}
    registry = SimpleNamespace(servers={'s':SimpleNamespace(name='memstara-blackboard',owner_id=None)},
        get_all_tools=lambda **kw:[{'server':'memstara-blackboard','tool_name':n} for n in names])
    required=contracts.required_tools(plan,report_only=report_only,no_curator=no_curator)
    actual={key:core.tools_for(registry,{'memstara-blackboard'},only=tools) for key,tools in required.items()}
    require_tools(actual,required,tmp_path)
    if report_only:assert set(required)=={'report'}
    elif no_curator:assert 'question' not in required
    if mode=='no_okf':assert not any(n.startswith('okf_') for tools in required.values() for n in tools)


def test_question_and_reviewer_do_not_receive_mapping_metadata(monkeypatch):
    plan={'question_input_policy':contracts.QUESTION_INPUT_POLICY,
          'research_profile':{'configuration':{'predictor_types':{'SECRET':'numeric'}}}}
    for stage in ['question0-1','concept-evidence-review-7']:
        result=prepare_call(stage,'input',[],plan,1)
        assert result.prompt=='input'
        assert result.instruction_layers==('stage_driver_input',)
    with pytest.raises(ValueError,match='must not have tools'):
        prepare_call('concept-evidence-review-7','input',[{'tool_name':'okf_read'}],plan,1)


def test_final_boundary_uses_scoped_no_knowledge_plan():
    plan={'question_input_policy':contracts.QUESTION_INPUT_POLICY,'no_knowledge_condition':True}
    with pytest.raises(ValueError,match='boundary'):
        check_primary_tools('question0-1',[{'tool_name':'okf_read'}],plan)
    check_primary_tools('question0-1',[{'tool_name':'propose_questions'}],plan)
    with pytest.raises(ValueError,match='boundary'):
        check_primary_tools('concept-evidence-review-7',[{'tool_name':'propose_questions'}],plan)


def test_reviewer_json_survives_motoro_output_unwrapping():
    structured=json.dumps({'concepts':[{'concept':'X','status':'not_supported'}]})
    assert response_text(structured,'concept-evidence-review-7')==structured
    assert response_text(json.dumps({'result':structured}),'concept-evidence-review-7')==structured
    assert response_text(json.dumps({'result':'old report'}),'report')=='old report'
    assert response_text('plain report','report')=='plain report'
