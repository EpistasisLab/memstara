import asyncio
import json
from types import SimpleNamespace

import pytest

from memstara.combinations import build_plan, loop_flavors, prepare_loop, validate_plan
from memstara.pipeline.specialties import assigned_books, EVIDENCE_LIMIT

CHOICES = {"hypothesis": ["addiction-substance-use", "addiction-sdoh", "addiction-psychiatric"],
           "interpreter": ["interpreter_factual_observations"], "report": ["report_clinical_explanations"]}


@pytest.mark.parametrize("stage", ["interpreter", "report"])
def test_downstream_variants_rejected_before_launch(stage):
    from memstara.control.catalog import catalog
    other = next(s["id"] for s in catalog() if s["stage"] == stage and s["id"] != CHOICES[stage][0])
    with pytest.raises(ValueError, match="exactly one shared skill"):
        build_plan({**CHOICES, stage: [*CHOICES[stage], other]})
    with pytest.raises(ValueError, match="exactly one shared skill"):
        assigned_books({**CHOICES, stage: [*CHOICES[stage], other]})


def test_one_skill_per_hypothesis_and_single_interpreter():
    with pytest.raises(ValueError, match="per hypothesis agent"):
        assigned_books({"hypothesis": ["addiction-sdoh"]}, hypotheses=3)
    with pytest.raises(ValueError, match="distinct skill"):
        assigned_books({"hypothesis": ["addiction-sdoh"] * 2})
    with pytest.raises(ValueError, match="one shared agent"):
        assigned_books(CHOICES, interpreters=2)


def test_cycle_changes_only_hypothesis_specialty():
    plan = build_plan(CHOICES, 2)
    assert plan["version"] == 3 and plan["combinations"] == 3 and plan["total_loops"] == 6
    assert validate_plan(json.loads(json.dumps(plan))) == plan
    rows = [loop_flavors(plan, i) for i in range(1, 7)]
    assert [r["agents"][0]["id"] for r in rows] == CHOICES["hypothesis"] * 2
    assert all(r["agents"][1:] == rows[0]["agents"][1:] for r in rows)


def test_specialists_share_actual_downstream_identities():
    pytest.importorskip("motoro")
    from memstara.pipeline.core import board_workers

    async def provision(**kwargs):
        return {key: name for key, (name, _) in board_workers(kwargs["playbooks"], kwargs["namespace"]).items()}

    async def run():
        plan = build_plan(CHOICES, 2)
        return [await prepare_loop(plan, i, provider="", model="", run_tag="synthetic", provision=provision)
                for i in range(1, 7)]

    rows = asyncio.run(run())
    assert len({r[0]["hypothesis"] for r in rows}) == 3
    assert len({r[0]["interpreter"] for r in rows}) == 1
    assert len({r[0]["report"] for r in rows}) == 1
    assert rows[0][0] == rows[3][0]


def test_frozen_policy_and_prompts_do_not_claim_combination_effects(tmp_path, monkeypatch):
    from memstara.pipeline.snapshot import freeze
    from memstara.pipeline.prompts import load_prompt
    from memstara.interpretation_fanout import expand
    from unittest.mock import AsyncMock

    cohort = tmp_path / "cohort.csv"
    cohort.write_text("signal,outcome\n" + "".join(f"{i},{i % 2}\n" for i in range(100)))
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(cohort))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", "")
    monkeypatch.setenv("MEMSTARA_OUTCOME_COLUMN", "")
    args = SimpleNamespace(run_tag="synthetic", question="", hypothesis_agents=3,
                           interpret_agents=1, y_column="outcome", evaluation="{}", trials=3, waves=1)
    config = freeze(args, tmp_path, CHOICES)
    assert config["interpretation_mode"] == "single_per_hypothesis"
    assert config["role_policy"]["hypothesis_specialists"] == 3
    assert config["role_policy"]["comparison_scope"] == "descriptive_hypothesis_outcomes"
    for role in ("interpreter", "report"):
        assert EVIDENCE_LIMIT in load_prompt(f"board/{role}", CHOICES[role][0])["system_prompt"]
    conn = AsyncMock()
    asyncio.run(expand(conn, 1, config))
    conn.execute.assert_not_awaited()


def test_legacy_cartesian_schedule_remains_readable_but_cannot_be_relaunched():
    plan = build_plan(CHOICES)
    plan.update(version=2, selection_policy="ordered_cycle_v1", start_index=0, max_loops=3)
    assert loop_flavors(plan, 1)["agents"][0]["id"] == CHOICES["hypothesis"][0]
    with pytest.raises(ValueError, match="legacy schedule"):
        validate_plan(plan)


def test_replicates_freeze_without_adaptive_ml_feedback(tmp_path, monkeypatch):
    from memstara.pipeline.snapshot import freeze
    from memstara.pipeline.iteration_learning import enabled
    cohort = tmp_path / "cohort.csv"
    cohort.write_text("signal,outcome\n" + "".join(f"{i},{i % 2}\n" for i in range(100)))
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(cohort))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", "")
    monkeypatch.setenv("MEMSTARA_OUTCOME_COLUMN", "")
    args = SimpleNamespace(run_tag="replicates", question="", hypothesis_agents=1,
                           interpret_agents=1, y_column="outcome", evaluation="{}",
                           trials=1, waves=3, pipeline_replicates=3)
    books = {stage: names[:1] for stage, names in CHOICES.items()}
    config = freeze(args, tmp_path, books)
    assert config["pipeline_replicates"] == 3
    assert config["hypothesis_policy"]["version"] == "knowledge_only_v1"
    assert config["hypothesis_policy"]["prior_ml_feedback"] is False
    assert not enabled(config)
    assert config["evaluation"]["replicates"] == 1
