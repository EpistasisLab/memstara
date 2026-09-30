"""Pilot planning is offline and cannot claim execution or configuration validation."""
import pytest
from memstara.pilot_plan import build_plan


def test_twenty_attempts_and_asaree_design_are_consistent():
    plan = build_plan('local-qwen', 'configured-sonnet', 10)
    assert plan['owner_application'] == 'ASAREE'
    assert len(plan['schedule']) == 20
    assert sum(r['model'] == 'local-qwen' for r in plan['schedule']) == 10
    assert sum(r['model'] == 'configured-sonnet' for r in plan['schedule']) == 10
    assert plan['design_patch']['design_spec']['replicates'] == 10
    assert plan['status'] == 'draft_not_executed'
    assert plan['execution_blockers']
    assert sum(m['primary'] for m in plan['analysis_metrics']) == 1
    assert all(m['kind'] == 'custom' and not m['primary']
               for m in plan['design_patch']['design_spec']['metrics'])


def test_missing_models_and_budget_remain_blockers():
    plan = build_plan()
    assert len(plan['execution_blockers']) == 5
    assert plan['max_cost_usd'] is None


@pytest.mark.parametrize('budget', [0, -1, float('nan'), float('inf')])
def test_invalid_budget_rejected(budget):
    with pytest.raises(ValueError):
        build_plan('qwen', 'sonnet', budget)
