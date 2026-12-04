# This test imports local code from ../../src/memstara/blackboard.py and
# ../../src/memstara/combinations.py.
# Cases include "resume and replicate isolation" and "propose questions registers only within
# assigned exploration".
import asyncpg
import pytest

from memstara import blackboard
from memstara.pipeline.hypothesis_storage import complete_matches, open_exploration, register_concept

pytestmark = pytest.mark.integration


async def test_resume_and_replicate_isolation(database, tmp_path):
    run = await open_exploration(database, "run", tmp_path, None, 1)
    other = await open_exploration(database, "run", tmp_path, None, 2)
    evidence = [{"source": "test", "quote": "example"}]
    a = await register_concept(database, run, 10, 0, "A", "reason", evidence)
    b = await register_concept(database, run, 10, 1, "B", "reason", evidence)
    other_a = await register_concept(database, other, 10, 0, "A", "reason", evidence)
    score = 0.9123456789012345
    await complete_matches(database, run, a, {"X": score})
    await complete_matches(database, run, b, {"X": 0.85})
    await complete_matches(database, other, other_a, {"X": 0.88})
    await database.execute("UPDATE memstara_hypothesis_explorations SET model_turns=4 WHERE exploration_id=$1", run)

    await blackboard.create()
    resumed = await asyncpg.connect(blackboard.dsn())
    try:
        assert await open_exploration(resumed, "run", tmp_path, None, 1) == run
        assert await resumed.fetchval(
            "SELECT model_turns FROM memstara_hypothesis_explorations WHERE exploration_id=$1", run
        ) == 4
        assert await register_concept(resumed, run, 10, 0, "A", "reason", evidence) == a
        with pytest.raises(ValueError, match="conflicts"):
            await register_concept(resumed, run, 10, 0, "changed", "reason", evidence)
        await complete_matches(resumed, run, a, {"X": 0.99})
        with pytest.raises(ValueError, match="does not belong"):
            await complete_matches(resumed, other, a, {"X": score})
        rows = await resumed.fetch(
            """SELECT exploration_id, concept_id, feature_name, cosine_similarity
               FROM memstara_hypothesis_concepts JOIN memstara_hypothesis_feature_matches USING (concept_id)
               ORDER BY concept_id"""
        )
        assert list(map(tuple, rows)) == [(run, a, "X", score), (run, b, "X", 0.85), (other, other_a, "X", 0.88)]
    finally:
        await resumed.close()


async def test_failed_write_and_completed_empty_result(database, tmp_path):
    run = await open_exploration(database, "run", tmp_path, None, 1)
    concept = await register_concept(database, run, 5, 0, "A", "reason", [])
    with pytest.raises(asyncpg.CheckViolationError):
        await complete_matches(database, run, concept, {"valid": 0.85, "invalid": 0.849999})
    status = "SELECT status FROM memstara_hypothesis_concepts WHERE concept_id=$1"
    assert await database.fetchval(status, concept) == "pending"
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 0
    await complete_matches(database, run, concept, {})
    await complete_matches(database, run, concept, {"late replay": 0.9})
    assert await database.fetchval(status, concept) == "completed"
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 0


async def test_scheduled_pipelines_have_independent_replicates(database, tmp_path):
    from memstara.combinations import STAGES

    schedule = {
        "total_loops": 4, "combinations": 2, "repetitions": 2,
        "execution_order": "pipeline_replicates_first",
        "skills": {stage: [{"id": stage}] for stage in STAGES},
    }
    schedule["skills"]["hypothesis"].append({"id": "second"})
    for ordinal in range(1, 5):
        await open_exploration(database, "run", tmp_path, schedule, ordinal)
    positions = await database.fetch(
        "SELECT pipeline_number, replicate FROM memstara_hypothesis_explorations ORDER BY exploration_id"
    )
    assert list(map(tuple, positions)) == [(1, 1), (1, 2), (2, 1), (2, 2)]


async def test_propose_questions_registers_only_within_assigned_exploration(database, tmp_path, monkeypatch):
    import json
    from memstara.mcp_servers.blackboard import propose_questions
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION, save_packet

    plan = {"run_tag": "run", "trials": 1, "y_column": "Y",
            "question_input_policy": "isolated_question_inputs_v1", "question_concept_origin_policy": VERSION,
            "hypothesis_policy": {"version": "knowledge_only_v1", "mode": "matcher_no_feedback",
                                  "question_contract": "fixed_target_v1"}}
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    run = await open_exploration(database, "run", tmp_path, None, 1)
    token = await database.fetchval("SELECT registration_writer::text FROM memstara_hypothesis_explorations WHERE exploration_id=$1", run)
    quote = "Sleep and fatigue were reported."
    packet = save_packet(config, 0, {"documents": [{"id": "doc", "text": quote}]})
    names = ["Sleep", "fatigue"]
    proposal = {"predictor_concepts": names, "rationale": "Reported symptoms", "source_tags": ["symptoms"],
                "source_ids": ["doc"], "concept_origins": [
                    {"concept": name, "packet_id": packet, "source_id": "doc", "evidence_quote": quote} for name in names]}
    assert "error" in json.loads(await propose_questions([proposal], writer="another writer"))
    assert "error" in json.loads(await propose_questions([proposal], writer=token, origin_wave=1))
    # Fail the second concept insert after the question and first concept have been written.
    await database.execute("ALTER TABLE memstara_hypothesis_concepts ADD CONSTRAINT fail_second CHECK (concept_position = 0)")
    assert "error" in json.loads(await propose_questions([proposal], writer=token))
    assert await database.fetchval("SELECT count(*) FROM memstara_questions") == 0
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_concepts") == 0
    await database.execute("ALTER TABLE memstara_hypothesis_concepts DROP CONSTRAINT fail_second")
    first = json.loads(await propose_questions([proposal], writer=token))
    assert first["rejected"] == []
    ids = first["registered"][0]["concept_ids"]
    assert len(set(ids)) == 2
    assert json.loads(await propose_questions([proposal], writer=token)) == first
    assert json.loads(await propose_questions([{**proposal, "concept_origins": []}], writer=token))["rejected"]
    rows = await database.fetch("SELECT concept_id, concept_name, status FROM memstara_hypothesis_concepts ORDER BY concept_position")
    assert list(map(tuple, rows)) == list(zip(ids, names, ["pending", "pending"]))
    assert await database.fetchval("SELECT count(*) FROM memstara_questions") == 1
