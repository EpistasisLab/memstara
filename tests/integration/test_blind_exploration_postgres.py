"""Controller-to-data handoff with real PostgreSQL and scripted model turns."""

import asyncio
import json
from types import SimpleNamespace

import asyncpg
import pytest

from memstara import blackboard
from memstara.mcp_servers.data import slice_columns
from memstara.pipeline.blind_exploration import ExplorationInterrupted, explore
from memstara.pipeline.blind_matching import accepted_scores
from memstara.pipeline.okf_concept_origin import VERSION, save_packet

pytestmark = pytest.mark.integration


def call(name, args):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}],
    }


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    plan = {
        "run_tag": "sample",
        "trials": 1,
        "y_column": "Y",
        "question": "Study symptoms",
        "evaluation": {
            "engine": "logistic_regression",
            "seed": 42,
            "test_size": 0.25,
            "folds": 0,
            "replicates": 1,
            "search_trials": 1,
        },
        "config_hash": "fixture",
        "comparison_policy": {"baseline_columns": []},
        "prompts": {"board/question:": {"system_prompt": "Read evidence."}},
        "question_input_policy": "dataset_blind_questions_v1",
        "question_concept_origin_policy": VERSION,
        "feature_context": {"features": [{"column": name} for name in ("second", "first")]},
        "hypothesis_policy": {
            "version": "knowledge_only_v1",
            "mode": "matcher_no_feedback",
            "question_contract": "fixed_target_v1",
        },
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(path))
    dataset = tmp_path / "sample.csv"
    dataset.write_text("second,first,Y\n" + "".join(f"{i % 7},{i % 11},{i % 2}\n" for i in range(80)))
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(dataset))
    quote = "Fatigue and sleep are symptoms."
    packet = save_packet(path, 0, {"documents": [{"id": "doc", "text": quote}]})
    concepts = ["Fatigue", "sleep"]
    proposal = {
        "predictor_concepts": concepts,
        "source_ids": ["doc"],
        "rationale": "Reported symptoms",
        "okf_tags": ["symptoms"],
        "concept_origins": [
            {"concept": c, "packet_id": packet, "source_id": "doc", "evidence_quote": quote} for c in concepts
        ],
    }
    return plan, proposal


@pytest.mark.parametrize("match_count", [0, 1, 2])
async def test_receipt_is_blind_and_handoff_is_idempotent(database, tmp_path, scenario, match_count):
    plan, proposal = scenario
    turns = []

    async def ask(plan, messages):
        turns.append(messages[-1].copy())
        if len(turns) == 1:
            return call("propose_questions", {"questions": [proposal]})
        if len(turns) == 2:
            ids = json.loads(turns[-1]["content"])["registered"][0]["concept_ids"]
            return call("submit_to_matcher", {"concept_ids": ids})
        assert json.loads(turns[-1]["content"]) == {"accepted": True}
        assert "first" not in json.dumps(messages) and "second" not in json.dumps(messages)
        return {"role": "assistant", "content": "Done"}

    def score(concept, allowed):
        return dict(list({"first": 0.71, "second": 0.79}.items())[:match_count])

    async def run(conn):
        return await explore(conn, tmp_path, plan, 0, 0, ask=ask, score=score)

    second = await asyncpg.connect(blackboard.dsn())
    try:
        a, b = await asyncio.gather(run(database), run(second))
    finally:
        await second.close()
    assert len(turns) == 3 and a == b
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 2 * match_count
    if match_count:
        row = await database.fetchrow("SELECT * FROM memstara_blackboard")
        columns = json.loads(row["columns"])
        assert columns == (["first"] if match_count == 1 else ["second", "first"])
        sliced = json.loads(slice_columns(columns, "Y", "sample"))
        assert sliced["columns_used"] == columns + ["Y"]
        from memstara.mcp_servers.blackboard import submit_result

        await database.execute(
            "UPDATE memstara_blackboard SET status='in_progress',claimed_by='data#1' WHERE task_id=$1", a
        )
        reply = json.loads(await submit_result(a, subset_path=sliced["path"], worker="data#1"))
        assert reply.get("ok"), reply
        assert await database.fetchval("SELECT task_type FROM memstara_blackboard WHERE task_id=$1", a) == "ml"
        assert row["task_id"] == a and row["question_id"] is None
        if match_count == 2:
            from memstara.mcp_servers.blackboard import claim_task, read_results
            from memstara.mcp_servers.ml import train_and_score

            ml_task = json.loads(await claim_task("ml", plan["run_tag"], "ml-worker"))
            measured = json.loads(train_and_score(ml_task["subset_path"], "Y"))
            assert measured.get("features") == columns, measured
            assert json.loads(await submit_result(a, worker="ml-worker"))["ok"]
            assert json.loads(await claim_task("interpret", plan["run_tag"], "interpreter"))["task_id"] == a
            assert json.loads(await submit_result(a, interpretation="Synthetic result", worker="interpreter"))["ok"]
            output = json.loads(await read_results(plan["run_tag"]))["results"][0]
            assert output["evaluation"]["exploration_id"] and output["evaluation"]["features"] == columns
    else:
        assert a is None and await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0


async def test_final_turn_and_technical_error_recovery(database, tmp_path, scenario):
    plan, proposal = scenario
    from memstara.pipeline.hypothesis_storage import open_exploration

    eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
    await database.execute("UPDATE memstara_hypothesis_explorations SET model_turns=14")

    async def ask(plan, messages):
        return call("propose_questions", {"questions": [proposal]})

    attempts = []

    def fail(concept, allowed):
        attempts.append(concept)
        raise TimeoutError("temporary outage")

    with pytest.raises(ExplorationInterrupted):
        await explore(database, tmp_path, plan, 0, 0, ask=ask, score=fail)
    assert len(attempts) == 3
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0
    assert await explore(database, tmp_path, plan, 0, 0, ask=ask, score=lambda c, a: {"first": 0.73})
    row = await database.fetchrow("SELECT * FROM memstara_hypothesis_explorations")
    assert row["exploration_id"] == eid and row["model_turns"] == 15 and row["stop_reason"] == "turn_limit"
    assert len(json.loads(row["error_history"])) == 3


def test_unrounded_scores_and_full_scope():
    entries = [SimpleNamespace(feature_name=str(i), similarity=0.7) for i in range(120)]
    entries[0].similarity = 0.69996

    def match(concepts, top_k):
        assert top_k == len(entries)
        return [SimpleNamespace(matches=entries)]

    matcher = SimpleNamespace(entries=entries, match_many=match)
    assert set(accepted_scores(matcher, "symptom", {str(i) for i in range(119)})) == {str(i) for i in range(1, 119)}


async def test_source_to_matcher_and_interrupted_model_turn(database, tmp_path, scenario, monkeypatch):
    from memstara.mcp_servers import okf
    from memstara.matcher.service import VerifiedMatcher
    from memstara.matcher.catalog import build_catalog
    import numpy as np

    plan, proposal = scenario
    bundle = tmp_path / "bundle"
    doc = bundle / "symptoms" / "study.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("---\ntitle: Symptoms\n---\nFatigue and sleep are symptoms.")
    monkeypatch.setattr(okf, "_bundle_root", lambda: bundle)
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    matcher = VerifiedMatcher(
        build_catalog(["second", "first", "Y"], "Y"),
        np.eye(2),
        encoder=lambda strings: np.array([[1.0, 0.0]] * len(strings)),
    )

    async def read(name, args):
        return json.loads(getattr(okf, name)(**args))

    visits = []

    async def ask(plan, messages):
        visits.append(len(messages))
        if len(visits) == 1:
            return call("okf_browse", {})
        if len(visits) == 2:
            raise asyncio.CancelledError()
        if len(visits) == 3:
            packet = json.loads(messages[-1]["content"])
            source = packet["documents"][0]["id"]
            proposal["source_ids"] = [source]
            for origin in proposal["concept_origins"]:
                origin.update(packet_id=packet["packet_id"], source_id=source)
            return call("propose_questions", {"questions": [proposal]})
        return {"role": "assistant", "content": "Done"}

    kwargs = dict(ask=ask, read_okf=read, score=lambda c, allowed: accepted_scores(matcher, c, allowed))
    with pytest.raises(asyncio.CancelledError):
        await explore(database, tmp_path, plan, 0, 0, **kwargs)
    task = await explore(database, tmp_path, plan, 0, 0, **kwargs)
    assert task and visits == [2, 4, 4, 6]
    state = await database.fetchrow("SELECT model_turns,resume_state FROM memstara_hypothesis_explorations")
    assert state["model_turns"] == 4 and json.loads(state["resume_state"])["interrupted_turns"] == [2]
    assert json.loads(await database.fetchval("SELECT columns FROM memstara_blackboard WHERE task_id=$1", task)) == [
        "second"
    ]


@pytest.mark.parametrize("review_outcome", ["rejected", "service_failure"])
async def test_advisory_review_does_not_gate_handoff(database, tmp_path, scenario, monkeypatch, review_outcome):
    from unittest.mock import AsyncMock
    from memstara.pipeline import question_semantic_review as reviews
    from memstara.pipeline import core

    plan, proposal = scenario
    plan["question_semantic_review_policy"] = reviews.VERSION
    plan["prompts"]["board/question_review:"] = {"system_prompt": "Review the evidence"}
    reply = {
        "concepts": [
            {"concept": name, "reason": "Insufficient evidence", "status": "not_supported", "evidence": []}
            for name in proposal["predictor_concepts"]
        ]
    }
    board = SimpleNamespace(
        _TRACE_DIR=tmp_path / "trace",
        _CALLS=[],
        call_agent=AsyncMock(return_value=(json.dumps(reply), {"run_id": "review"})),
    )
    monkeypatch.setattr("memstara.stage_models.deployment_profiles", lambda: {})
    monkeypatch.setattr("memstara.stage_models.for_stage", lambda *args: {})
    monkeypatch.setattr(core, "_ensure_agent", AsyncMock(return_value=SimpleNamespace(id="reviewer")))

    if review_outcome == "service_failure":
        from memstara.pipeline.failures import stop_execution

        async def fail_review(*args, stage, **kwargs):
            stop_execution(tmp_path, stage, 1, TimeoutError("review service unavailable"))

        board.call_agent.side_effect = fail_review

    async def review(conn, eid, config, wave):
        await reviews.review_exploration(board, None, conn, eid, config, wave)

    async def ask(config, messages):
        if len(messages) == 2:
            return call("propose_questions", {"questions": [proposal]})
        return {"role": "assistant", "content": "Finished."}

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, review=review, score=lambda c, a: {"first": 0.75})
    assert task
    qid = await database.fetchval("SELECT question_id FROM memstara_questions")
    record = reviews.saved_review(tmp_path / "config.json", qid, "sample")
    expected = "not_supported" if review_outcome == "rejected" else "unable_to_assess"
    assert [r["status"] for r in record["concepts"]] == [expected, expected]
    assert not (tmp_path / "pipeline_failure.json").exists()
    assert record["source_receipt"]["exploration_id"] and "first" not in board.call_agent.call_args.args[1]


@pytest.mark.parametrize("succeeds,expected_attempts", [(True, 2), (False, 1)])
async def test_transient_and_permanent_errors(database, tmp_path, scenario, succeeds, expected_attempts):
    plan, proposal = scenario
    attempts = []

    async def ask(config, messages):
        if len(messages) == 2:
            return call("propose_questions", {"questions": [proposal]})
        return {"role": "assistant", "content": "Done"}

    def score(concept, allowed):
        attempts.append(concept)
        if not succeeds:
            raise ValueError("Catalog mismatch")
        if len(attempts) == 1:
            raise ConnectionError("Interrupted")
        return {"first": 0.75} if concept == "Fatigue" else {}

    if succeeds:
        assert await explore(database, tmp_path, plan, 0, 0, ask=ask, score=score)
        assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 1
    else:
        with pytest.raises(ExplorationInterrupted):
            await explore(database, tmp_path, plan, 0, 0, ask=ask, score=score)
        assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0
    assert attempts.count("Fatigue") == expected_attempts


async def test_native_model_tool_boundary(database, tmp_path, scenario, monkeypatch):
    from litellm import ModelResponse
    from motoro.services import llm_service
    from unittest.mock import AsyncMock
    from memstara.pipeline.blind_exploration import TOOLS

    plan, proposal = scenario
    profile = {"provider": "openai", "model": "gpt-4o-mini"}
    plan["stage_models"] = {"non_explanation_agents": profile, "explanation_agent": profile}
    monkeypatch.setattr(
        llm_service,
        "_resolve_connection_for_principal",
        AsyncMock(return_value={"model": "gpt-4o-mini", "api_key": "fixture", "api_base": None}),
    )
    requests = []

    async def completion(**kwargs):
        messages = kwargs["messages"]
        requests.append(messages[-1])
        assert {t["function"]["name"] for t in kwargs["tools"]} == {t["function"]["name"] for t in TOOLS}
        if len(requests) == 1:
            message = call("propose_questions", {"questions": [proposal]})
        elif len(requests) == 2:
            ids = json.loads(requests[-1]["content"])["registered"][0]["concept_ids"]
            message = call("submit_to_matcher", {"concept_ids": ids})
        else:
            assert json.loads(requests[-1]["content"]) == {"accepted": True}
            message = {"role": "assistant", "content": "Complete"}
        return ModelResponse(
            model="gpt-4o-mini",
            choices=[{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
        )

    monkeypatch.setattr(llm_service, "_acompletion", completion)
    task = await explore(database, tmp_path, plan, 0, 0, score=lambda c, a: {"second": 0.72})
    assert task and len(requests) == 3
    assert (
        len(
            json.loads(await database.fetchval("SELECT resume_state FROM memstara_hypothesis_explorations"))[
                "model_calls"
            ]
        )
        == 3
    )


@pytest.mark.parametrize(("disconnects", "after_commit"), [(1, False), (3, False), (1, True)])
async def test_database_reconnect_at_match_save(database, tmp_path, scenario, monkeypatch, disconnects, after_commit):
    from memstara.pipeline import blind_matching
    from memstara.pipeline.blind_exploration import explore_wave

    plan, proposal = scenario
    plan["trials"] = 2
    complete = blind_matching.complete_matches
    remaining = disconnects

    async def interrupted_save(conn, eid, concept, scores):
        nonlocal remaining
        if remaining:
            remaining -= 1
            if after_commit:
                await complete(conn, eid, concept, scores)
            conn.terminate()
        await complete(conn, eid, concept, scores)

    async def ask(config, messages):
        if len(messages) == 2:
            return call("propose_questions", {"questions": [proposal]})
        return {"role": "assistant", "content": "Finished"}

    monkeypatch.setattr(blind_matching, "complete_matches", interrupted_save)
    options = dict(ask=ask, score=lambda c, allowed: {"first": 0.75})

    def connect():
        return asyncpg.connect(blackboard.dsn())

    result = await explore_wave(connect, tmp_path, plan, 0, [0, 1], **options)
    assert 1 in result.tasks
    if disconnects == 3:
        assert result.failures[0]["stage"] == "database" and 0 not in result.tasks
        result = await explore_wave(
            connect, tmp_path, plan, 0, [0, 1], previous_failures={"0": result.failures[0]}, **options
        )
    events = [json.loads(line) for line in (tmp_path / "stop_events.jsonl").read_text().splitlines()]
    assert [(event["stage"], event["trial"], event["attempt"]) for event in events] == [
        ("database", 0, n + 1) for n in range(disconnects)
    ]
    assert not result.failures and set(result.tasks) == {0, 1}
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 2
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 4
    assert await database.fetchval("SELECT sum(model_turns) FROM memstara_hypothesis_explorations") == 4


async def test_model_interruption_has_own_stage(database, tmp_path, scenario):
    from memstara.pipeline.blind_exploration import explore_wave

    plan, _ = scenario

    async def fail(*args):
        raise TimeoutError("model timeout")

    result = await explore_wave(lambda: asyncpg.connect(blackboard.dsn()), tmp_path, plan, 0, [0], ask=fail)
    assert result.failures[0]["stage"] == "model"
    assert not result.tasks
    assert await database.fetchval("SELECT model_turns FROM memstara_hypothesis_explorations") == 3


@pytest.mark.parametrize("failure", ["close", "okf"])
async def test_replicate_isolation_at_external_boundaries(database, tmp_path, scenario, failure):
    from memstara.pipeline.blind_exploration import explore_wave

    plan, proposal = scenario
    plan["trials"] = 2
    connections = 0
    reads = 0

    class DisconnectOnClose(asyncpg.Connection):
        async def close(self):
            await super().close()
            raise ConnectionResetError("lost connection on close")

    async def connect():
        nonlocal connections
        connections += 1
        cls = DisconnectOnClose if failure == "close" and connections == 1 else asyncpg.Connection
        return await asyncpg.connect(blackboard.dsn(), connection_class=cls)

    async def read_okf(name, arguments):
        nonlocal reads
        reads += 1
        if failure == "okf" and reads == 1:
            raise RuntimeError("OKF transport disconnected")
        return {"domains": []}

    async def ask(config, messages):
        if len(messages) == 2:
            return call("okf_list_domains", {})
        if messages[-1].get("tool_call_id") == "okf_list_domains":
            return call("propose_questions", {"questions": [proposal]})
        return {"role": "assistant", "content": "Finished"}

    options = dict(ask=ask, read_okf=read_okf, score=lambda c, allowed: {"first": 0.75})
    result = await explore_wave(connect, tmp_path, plan, 0, [0, 1], **options)
    assert connections == 2 and 1 in result.tasks
    if failure == "okf":
        assert set(result.tasks) == {1} and result.failures[0]["stage"] == "okf"
        assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 1
        second_task = result.tasks[1]
        result = await explore_wave(connect, tmp_path, plan, 0, [0, 1], **options)
        assert result.tasks[1] == second_task
    assert set(result.tasks) == {0, 1} and not result.failures
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 2
    assert await database.fetchval("SELECT sum(model_turns) FROM memstara_hypothesis_explorations") == 6
