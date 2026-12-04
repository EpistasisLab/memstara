# This test imports local code from ../src/memstara/pipeline/repair_state.py and
# ../src/memstara/pipeline/question_repair.py.
import json


from memstara.pipeline.continuation_review import VERSION, enabled
from memstara.pipeline.repair_state import compact, MAX_FEEDBACK_BYTES


def test_bounded_feedback_does_not_embed_nested_history():
    nested = {'question': {'text':'CURRENT'}, 'failure':'minimum not met',
              'agent_response':'한글 "\\\n' * 10000, 'previous_history':['OLD'] * 10000}
    value = compact({'rejected':[{'code':'unmapped', 'why':nested}] * 1000})
    encoded = json.dumps(value, ensure_ascii=False).encode()
    assert len(encoded) <= MAX_FEEDBACK_BYTES
    assert 'OLD' not in encoded.decode() and 'CURRENT' in encoded.decode()
    assert value['omitted_items'] >= 996 and value['truncated']


def test_latest_input_replaces_feedback_but_originals_remain(tmp_path, monkeypatch):
    from memstara.pipeline.question_repair import save_feedback, retry_instructions
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(tmp_path/'config.json'))
    plan = {'run_tag':'r', 'config_hash':'h', 'continuation_review_policy':VERSION,
            'experiment_policy':{'version':'independent_replicates_v1'}}
    for reason in ['FIRST full reason', 'SECOND full reason']:
        save_feedback(plan, 0, 'hypothesis', {'rejected':[{'code':'unmapped', 'why':reason}]})
    prompt = retry_instructions(plan, 0, 'hypothesis')
    assert 'FIRST' not in prompt and 'SECOND' in prompt
    records = [json.loads(p.read_text()) for p in (tmp_path/'continuation_review').glob('*.json')]
    saved = [r for r in records if r['event']=='validator_feedback_saved']
    assert len(saved)==2 and 'FIRST' in json.dumps(saved)


def test_v1_does_not_silently_adopt_v2():
    plan={'experiment_policy':{'version':'independent_replicates_v1'}, 'continuation_review_policy':'independent_review_continuation_v1'}
    assert not enabled(plan)
    plan['continuation_review_policy']=VERSION
    assert enabled(plan)
