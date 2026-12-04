# This test imports local code from ../src/memstara/pipeline/exploration.py and
# ../src/memstara/pipeline/question_repair.py.

import pytest

from memstara.pipeline.continuation_review import VERSION, enabled


def test_only_frozen_independent_policy_can_continue():
    assert not enabled({})
    assert not enabled({'continuation_review_policy': VERSION})
    assert enabled({'continuation_review_policy': VERSION,
                    'experiment_policy': {'version': 'independent_replicates_v1'}})


@pytest.mark.asyncio
async def test_preflight_rejects_too_few_columns_before_mapping(monkeypatch):
    from memstara.pipeline.question_repair import preflight_mapping
    monkeypatch.setattr('memstara.pipeline.feature_selection.context', lambda *a: {'mode':'guided'})
    def validate(*args):
        raise ValueError('Select 4–20 distinct original predictor columns')
    monkeypatch.setattr('memstara.pipeline.feature_selection.validate', validate)
    plan = {'continuation_review_policy': VERSION, 'experiment_policy': {'version':'independent_replicates_v1'},
            'question_feasibility_policy':'explicit_columns_v1', 'feature_context':{'features':[{'column':'A'}]}}
    value = await preflight_mapping({'origin_wave':0, 'proposed_mapping':[{'column':'A'}]}, plan)
    assert value['code'] == 'unmapped_predictor_concepts' and '4–20' in value['why']
