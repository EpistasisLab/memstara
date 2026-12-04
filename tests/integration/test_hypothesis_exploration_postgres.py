# This test imports local code from ../../src/memstara/blackboard.py and
# ../../src/memstara/pipeline/core.py.
# Cases include "receipt omits dataset columns and handoff is idempotent" and "forced okf prediction reaches
# selected column".
# Some cases replace okf._bundle_root and core._ensure_agent with test doubles; follow those
# substitutions when interpreting the assertions.
"""Controller-to-data handoff with real PostgreSQL and scripted model turns."""

import asyncio
import json
from types import SimpleNamespace

import asyncpg
import pytest

from memstara import blackboard
from memstara.mcp_servers.data import slice_columns
from memstara.pipeline.hypothesis_exploration import ExplorationInterrupted, explore
from memstara.pipeline.concept_feature_matching import accepted_scores
from memstara.knowledge_sources.okf.okf_concept_origin import VERSION, save_packet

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
        "knowledge_mode": "okf",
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
        "prompts": {"board/hypothesis_exploration:": {"system_prompt": "Read evidence."}},
        "question_input_policy": "isolated_question_inputs_v1",
        "question_concept_origin_policy": VERSION,
        "feature_context": {"features": [{"column": name} for name in ("second", "first")]},
        "hypothesis_policy": {
            "version": "knowledge_only_v1",
            "mode": "matcher_no_feedback",
            "question_contract": "fixed_target_v1",
        },
    }
    from memstara.pipeline import hypothesis_exploration
    from memstara.pipeline.prompts import load_prompt

    plan["hypothesis_policy"]["final_feature_selection"] = {
        "prompt": load_prompt("board/final_feature_selection")["system_prompt"],
    }
    async def select_candidates(plan, messages, *, tools):
        assert tools[0]["function"]["name"] == "submit_final_features"
        return call("submit_final_features", {"columns": json.loads(messages[-1]["content"])["candidates"]})

    monkeypatch.setattr(hypothesis_exploration, "model_turn", select_candidates)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(path))
    dataset = tmp_path / "sample.csv"
    dataset.write_text("second,first,Y\n" + "".join(f"{i % 7},{i % 11},{i % 2}\n" for i in range(80)))
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(dataset))
    quote = "Fatigue and sleep are symptoms."
    edge = {"path_id": "line-4", "status": "predicted", "row": {"source": "Fatigue", "target": "sleep"}}
    packet = save_packet(path, 0, {"documents": [{"id": "doc", "text": quote, "visible_paths": [edge]}]})
    citation = dict(packet_id=packet, source_id="doc", path_id="line-4", reason="Suggests a symptom association.")
    concepts = ["Fatigue", "sleep"]
    proposal = {
        "predictor_concepts": concepts,
        "source_ids": ["doc"],
        "rationale": "Reported symptoms",
        "source_tags": ["symptoms"],
        "concept_origins": [
            {"concept": c, "packet_id": packet, "source_id": "doc", "evidence_quote": quote,
             "path_citations": [citation] if c == "Fatigue" else []} for c in concepts
        ],
    }
    return plan, proposal


@pytest.mark.parametrize("condition", ["okf", "no_knowledge_skill", "llm_only"])
@pytest.mark.parametrize("match_count", [0, 1, 2])
async def test_receipt_omits_dataset_columns_and_handoff_is_idempotent(database, tmp_path, scenario, match_count, condition):
    general = condition != "okf"
    plan, proposal = scenario
    from memstara.pipeline import no_knowledge
    from memstara.pipeline.prompts import load_prompt

    skill = "hiv-no-knowledge" if general else "hiv-medication-treatment-pathways"
    template = "board/exploration_instruction"
    if general:
        if condition == "llm_only":
            skill = "hypothesis_general"
        template = "board/exploration_instruction_no_knowledge"
        plan["knowledge_mode"] = "llm_only"
        plan["knowledge_policy"] = {"mode": "no_okf", "retrieval_enabled": False}
    plan["books"] = {"hypothesis": [skill]}
    definition = load_prompt(template, skill, include_skill_body=True)
    plan["prompts"][f"board/hypothesis_exploration:{skill}"] = definition
    if general:
        plan.update(no_knowledge_isolation=no_knowledge.VERSION)
        plan["hypothesis_policy"]["no_knowledge_matching"] = "concept_feature_matching_v1"
        proposal = {"predictor_concepts": proposal["predictor_concepts"], "rationale": "General knowledge of symptoms"}
    (tmp_path / "config.json").write_text(json.dumps(plan))
    from memstara.pipeline.experiment_policy import freeze
    freeze(plan, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    review_calls = []
    async def choose(scoped, messages, *, tools):
        review_calls.append(messages)
        assert definition["skill_body"] in messages[0]["content"]
        assert messages[0]["content"].endswith(plan["hypothesis_policy"]["final_feature_selection"]["prompt"])
        assert bool(scoped.get("no_knowledge_condition")) == general
        assert [tool["function"]["name"] for tool in tools] == ["submit_final_features"]
        data = json.loads(messages[-1]["content"])
        assert set(data) == {"objective", "target", "hypothesis_skill", "candidates"}
        return call("submit_final_features", {"columns": data["candidates"]})

    if not general:
        packet_id = proposal["concept_origins"][0]["packet_id"]
        packet = json.loads((tmp_path / "question_source_packets" / f"{packet_id}.json").read_text())
        for entry in proposal["concept_origins"]:
            excluded = [] if entry["path_citations"] else [
                dict(packet_id=packet_id, source_id="doc", path_ids=["line-4"], reason="Different exposure")]
            entry["path_review"] = dict(declaration="reviewed", excluded=excluded)

    async def browse(name, args):
        assert name == "okf_browse"
        return {"documents": packet["documents"], "packet_id": packet_id}

    turns = []

    async def ask(plan, messages):
        assert definition["skill_body"] in messages[0]["content"]
        if general:
            assert plan["no_knowledge_condition"]
            assert "Procedure for this blind replicate" in messages[0]["content"]
        turns.append(messages[-1].copy())
        if not general and len(turns) == 1:
            return call("okf_browse", {})
        if len(turns) == (1 if general else 2):
            return call("register_concepts", {"proposals": [proposal]})
        assert json.loads(turns[-1]["content"])["registered"][0]["concept_ids"]
        assert not scored
        assert "first" not in json.dumps(messages[1:]) and "second" not in json.dumps(messages[1:])
        return {"role": "assistant", "content": "Done"}

    scored = []

    def score(concept, allowed):
        scored.append(concept)
        return dict(list({"first": 0.85, "second": 0.92}.items())[:match_count])

    async def run(conn):
        return await explore(conn, tmp_path, plan, 0, 0, ask=ask, read_source=browse, score=score, select_features=choose)

    second = await asyncpg.connect(blackboard.dsn())
    try:
        a, b = await asyncio.gather(run(database), run(second))
    finally:
        await second.close()
    saved = await database.fetch("SELECT source_citations FROM memstara_hypothesis_concepts")
    assert len(saved) == 2
    for concept in saved:
        citations = json.loads(concept["source_citations"])
        if general:
            assert citations == []
        else:
            assert [(c["source_id"], c["evidence_quote"]) for c in citations] == [("doc", "Fatigue and sleep are symptoms.")]
    assert len(review_calls) == int(bool(match_count))
    assert len(turns) == (2 if general else 3) and a == b
    assert sorted(scored) == sorted(proposal["predictor_concepts"])
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 2 * match_count
    if match_count:
        row = await database.fetchrow("SELECT * FROM memstara_blackboard")
        if general:
            assert json.loads(row["okf_concept_ids"]) == []
            mappings = json.loads(row["evaluation"])["feature_mapping"]
            assert all(not m["concept_origin"] and not m["source_id"] for m in mappings)
        else:
            mappings = json.loads(row["evaluation"])["feature_mapping"]
            from memstara.path_reporting import VERSION, handoff
            report = handoff({**plan, "path_reporting_policy": VERSION}, dict(row))
            assert "instructions" not in report
            assert all(o["path_review"]["offered_count"] == 1 for o in report["evidence"]["concept_origins"])
            for mapping in mappings:
                paths = mapping["concept_origin"]["path_citations"]
                if mapping["concept"] == "Fatigue":
                    assert paths[0]["status"] == "predicted" and paths[0]["reason"]
                else:
                    assert paths == []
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
            reply = json.loads(await submit_result(a, worker="ml-worker"))
            assert reply.get("ok"), reply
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
        return call("register_concepts", {"proposals": [proposal]})

    attempts = []

    def fail(concept, allowed):
        attempts.append(concept)
        raise TimeoutError("temporary outage")

    with pytest.raises(ExplorationInterrupted):
        await explore(database, tmp_path, plan, 0, 0, ask=ask, score=fail)
    assert len(attempts) == 3
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0
    assert await explore(database, tmp_path, plan, 0, 0, ask=ask, score=lambda c, a: {"first": 0.85})
    row = await database.fetchrow("SELECT * FROM memstara_hypothesis_explorations")
    assert row["exploration_id"] == eid and row["model_turns"] == 15 and row["stop_reason"] == "turn_limit"
    assert len(json.loads(row["error_history"])) == 3


def test_unrounded_scores_and_full_scope():
    entries = [SimpleNamespace(feature_name=str(i), similarity=0.85) for i in range(120)]
    entries[0].similarity = 0.849999
    entries[1].similarity = 0.99
    entries[119].similarity = 1.0

    def match(concepts, top_k):
        assert top_k == len(entries)
        return [SimpleNamespace(matches=sorted(entries, key=lambda m: (-m.similarity, m.feature_name)))]

    matcher = SimpleNamespace(entries=entries, match_many=match)
    allowed = {str(i) for i in range(119)}
    assert list(accepted_scores(matcher, "symptom", allowed)) == ["1", "10", "100", "101", "102"]
    assert accepted_scores(matcher, "symptom", {"0", "10"}) == {"10": 0.85}
    assert accepted_scores(matcher, "symptom", {"0"}) == {}


@pytest.mark.parametrize("saved_minimum", [None, 0.70, 0.99])
async def test_source_to_matcher_and_interrupted_model_turn(database, tmp_path, scenario, monkeypatch, saved_minimum):
    from memstara.mcp_servers import okf
    from memstara.matcher.service import VerifiedMatcher
    from memstara.matcher.catalog import build_catalog
    import numpy as np

    plan, proposal = scenario
    if saved_minimum is None:
        plan["hypothesis_policy"].pop("minimum_cosine_similarity", None)
    else:
        plan["hypothesis_policy"]["minimum_cosine_similarity"] = saved_minimum
    bundle = tmp_path / "bundle"
    doc = bundle / "symptoms" / "study.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("---\ntitle: Symptoms\n---\nFatigue and sleep are symptoms.")
    monkeypatch.setattr(okf, "_bundle_root", lambda: bundle)
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    matcher = VerifiedMatcher(
        build_catalog(["second", "first", "Y"], "Y"),
        np.array([[0.9, (1 - 0.9**2)**0.5], [0.8, 0.6]]),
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
            return call("register_concepts", {"proposals": [proposal]})
        return {"role": "assistant", "content": "Done"}

    monkeypatch.setattr("memstara.matcher.service.get_matcher", lambda: matcher)
    kwargs = dict(ask=ask, read_source=read)
    with pytest.raises(asyncio.CancelledError):
        await explore(database, tmp_path, plan, 0, 0, **kwargs)
    task = await explore(database, tmp_path, plan, 0, 0, **kwargs)
    assert task and visits == [2, 4, 4, 6]
    state = await database.fetchrow("SELECT model_turns,resume_state FROM memstara_hypothesis_explorations")
    assert state["model_turns"] == 4 and json.loads(state["resume_state"])["interrupted_turns"] == [2]
    assert json.loads(await database.fetchval("SELECT columns FROM memstara_blackboard WHERE task_id=$1", task)) == [
        "second"
    ]


async def test_frozen_reviewer_is_skipped_at_handoff(database, tmp_path, scenario):
    plan, proposal = scenario
    plan["concept_evidence_review_policy"] = "concept_evidence_review_v1"

    async def ask(config, messages):
        if len(messages) == 2:
            return call("register_concepts", {"proposals": [proposal]})
        return {"role": "assistant", "content": "Finished."}

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, score=lambda c, a: {"first": 0.85})
    assert task
    assert not (tmp_path / "concept_evidence_review").exists()


@pytest.mark.parametrize("succeeds,expected_attempts", [(True, 2), (False, 1)])
async def test_transient_and_permanent_errors(database, tmp_path, scenario, succeeds, expected_attempts):
    plan, proposal = scenario
    attempts = []

    async def ask(config, messages):
        if len(messages) == 2:
            return call("register_concepts", {"proposals": [proposal]})
        return {"role": "assistant", "content": "Done"}

    def score(concept, allowed):
        attempts.append(concept)
        if not succeeds:
            raise ValueError("Catalog mismatch")
        if len(attempts) == 1:
            raise ConnectionError("Interrupted")
        return {"first": 0.85} if concept == "Fatigue" else {}

    if succeeds:
        assert await explore(database, tmp_path, plan, 0, 0, ask=ask, score=score)
        assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == 1
    else:
        with pytest.raises(ExplorationInterrupted):
            await explore(database, tmp_path, plan, 0, 0, ask=ask, score=score)
        assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0
    assert attempts.count("Fatigue") == expected_attempts


async def test_native_model_tool_boundary(database, tmp_path, scenario, monkeypatch):
    registration, field = "register_concepts", "proposals"
    from litellm import ModelResponse
    from motoro.services import llm_service
    from unittest.mock import AsyncMock

    plan, proposal = scenario
    from memstara.pipeline.prompts import load_prompt

    with monkeypatch.context() as fresh:
        fresh.delenv("MEMSTARA_RUN_CONFIG")
        plan["prompts"]["board/hypothesis_exploration:"] = load_prompt("board/exploration_instruction")
    plan["hypothesis_policy"]["concept_registration_tool"] = registration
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
        assert {t["function"]["name"] for t in kwargs["tools"]} == {"okf_list_domains", "okf_browse", registration}
        fn = next(t["function"] for t in kwargs["tools"] if t["function"]["name"] == registration)
        assert fn["parameters"]["required"] == [field]
        if len(requests) == 1:
            message = {"role": "assistant", "content": ""}
        elif len(requests) == 2:
            assert json.loads(messages[-1]["content"])["registered"] == 0
            assert not any(m["role"] == "assistant" for m in messages)
            message = call(registration, {})
        elif len(requests) == 3:
            assert messages[-1]["role"] == "user" and json.loads(messages[-1]["content"])["status"] == "invalid_tool_arguments"
            message = call(registration, {field: [proposal]})
        else:
            assert json.loads(requests[-1]["content"])["registered"][0]["concept_ids"]
            message = {"role": "assistant", "content": "Complete"}
        return ModelResponse(
            model="gpt-4o-mini",
            choices=[{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
        )

    monkeypatch.setattr(llm_service, "_acompletion", completion)
    task = await explore(database, tmp_path, plan, 0, 0, score=lambda c, a: {"second": 0.85})
    assert task and len(requests) == 4
    assert (
        len(
            json.loads(await database.fetchval("SELECT resume_state FROM memstara_hypothesis_explorations"))[
                "model_calls"
            ]
        )
        == 4
    )


@pytest.mark.parametrize(("disconnects", "after_commit"), [(1, False), (3, False), (1, True)])
async def test_database_reconnect_at_match_save(database, tmp_path, scenario, monkeypatch, disconnects, after_commit):
    from memstara.pipeline import concept_feature_matching
    from memstara.pipeline.hypothesis_exploration import explore_wave

    plan, proposal = scenario
    plan["trials"] = 2
    complete = concept_feature_matching.complete_matches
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
            return call("register_concepts", {"proposals": [proposal]})
        return {"role": "assistant", "content": "Finished"}

    monkeypatch.setattr(concept_feature_matching, "complete_matches", interrupted_save)
    options = dict(ask=ask, score=lambda c, allowed: {"first": 0.85})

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
    from memstara.pipeline.hypothesis_exploration import explore_wave

    plan, _ = scenario

    async def fail(*args):
        raise TimeoutError("model timeout")

    result = await explore_wave(lambda: asyncpg.connect(blackboard.dsn()), tmp_path, plan, 0, [0], ask=fail)
    assert result.failures[0]["stage"] == "model"
    assert not result.tasks
    assert await database.fetchval("SELECT model_turns FROM memstara_hypothesis_explorations") == 3


@pytest.mark.parametrize("failure", ["close", "okf"])
async def test_replicate_isolation_at_external_boundaries(database, tmp_path, scenario, failure):
    from memstara.pipeline.hypothesis_exploration import explore_wave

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
            return call("register_concepts", {"proposals": [proposal]})
        return {"role": "assistant", "content": "Finished"}

    options = dict(ask=ask, read_source=read_okf, score=lambda c, allowed: {"first": 0.85})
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


async def test_rejected_arguments_get_a_user_turn_before_recovery(database, tmp_path, scenario):
    from memstara.pipeline.exploration_session import REJECTED_TOOL_ARGUMENTS

    plan, proposal = scenario
    visits = 0

    async def ask(plan, messages):
        nonlocal visits
        visits += 1
        if visits == 1:
            return {"role": "assistant", "content": REJECTED_TOOL_ARGUMENTS, "invalid_arguments": True}
        if visits in (2, 3):
            assert [m["role"] for m in messages][-2:] == ["assistant", "user"]
            if visits == 2:
                raise asyncio.CancelledError()
            return call("register_concepts", {"proposals": [proposal]})
        return {"role": "assistant", "content": "Done"}

    options = dict(ask=ask, score=lambda concept, allowed: {"first": 0.85})
    with pytest.raises(asyncio.CancelledError):
        await explore(database, tmp_path, plan, 0, 0, **options)
    assert await explore(database, tmp_path, plan, 0, 0, **options)
    assert visits == 4


async def test_handoff_requires_saved_selection(database, scenario, tmp_path):
    from memstara.pipeline.concept_feature_matching import handoff, verify_task
    from memstara.pipeline.hypothesis_storage import open_exploration, register_concept, complete_matches

    plan, proposal = scenario
    names = ["column_a", "column_b"]
    plan["feature_context"]["features"] = [{"column": name} for name in names]
    eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
    for i, concept in enumerate(proposal["predictor_concepts"]):
        cid = await register_concept(database, eid, 1, i, concept, "test", proposal["concept_origins"][i])
        await complete_matches(database, eid, cid, dict.fromkeys(names, 0.9))
    await database.execute("UPDATE memstara_hypothesis_explorations SET exploration_finished=true WHERE exploration_id=$1", eid)
    with pytest.raises(ValueError, match="Missing final hypothesis agent selection"):
        await handoff(database, eid, plan, 0)
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0
    await database.execute("UPDATE memstara_hypothesis_explorations SET final_feature_selection=$2 WHERE exploration_id=$1",
                           eid, json.dumps({"columns": [names[1]]}))
    task_id = await handoff(database, eid, plan, 0)
    assert await handoff(database, eid, plan, 0) == task_id
    row = dict(await database.fetchrow("SELECT * FROM memstara_blackboard WHERE task_id=$1", task_id))
    evaluation = json.loads(row["evaluation"])
    columns = json.loads(row["columns"])
    assert columns == [names[1]]
    assert len(evaluation["feature_mapping"]) == len(columns) * 2
    assert {item["column"] for item in evaluation["feature_mapping"]} == set(columns)
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches") == len(names) * 2
    await verify_task(database, row, evaluation, plan, task_id)
    with pytest.raises(ValueError, match="predictors differ"):
        await verify_task(database, {**row, "columns": []}, evaluation, plan, task_id)


@pytest.mark.parametrize("ending", ["recover", "abstain", "empty", "limit"])
async def test_no_proposal_requires_resolution(database, tmp_path, scenario, ending):
    from memstara.pipeline.hypothesis_exploration import explore_wave
    from memstara.pipeline.hypothesis_storage import open_exploration

    plan, proposal = scenario
    if ending == "limit":
        eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
        await database.execute("UPDATE memstara_hypothesis_explorations SET model_turns=14 WHERE exploration_id=$1", eid)
    calls = 0

    async def ask(plan, messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"role": "assistant", "content": ""}
        if messages[-1]["role"] == "user":
            assert json.loads(messages[-1]["content"])["registered"] == 0
            if ending == "recover":
                return call("register_concepts", {"proposals": [proposal]})
            if ending == "abstain":
                return {"role": "assistant", "content": "INSUFFICIENT_EVIDENCE: Sources do not support the relationship."}
        return {"role": "assistant", "content": ""}

    result = await explore_wave(
        lambda: asyncpg.connect(blackboard.dsn()), tmp_path, plan, 0, [0],
        ask=ask, score=lambda concept, allowed: {"first": 0.85},
    )
    if ending == "recover":
        assert result.tasks[0] and not result.no_task_reasons and calls == 3
    else:
        reason, expected = {
            "abstain": ("insufficient_evidence", 2),
            "empty": ("ended_without_proposal", 3),
            "limit": ("turn_limit_without_proposal", 1),
        }[ending]
        assert not result.tasks and result.no_task_reasons == {0: reason} and calls == expected
        replay = await explore_wave(lambda: asyncpg.connect(blackboard.dsn()), tmp_path, plan, 0, [0], ask=ask)
        assert replay.no_task_reasons == result.no_task_reasons and calls == expected


async def test_top_five_matches_per_concept_reach_final_review(database, scenario, tmp_path, monkeypatch):
    from memstara.matcher import service
    from memstara.pipeline.experiment_policy import freeze
    from memstara.pipeline.hypothesis_storage import open_exploration, register_concept

    plan, proposal = scenario
    freeze(plan, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    names = [f"feature_{i}" for i in range(9)]
    plan["feature_context"]["features"] = [{"column": name} for name in reversed(names)]
    concepts = proposal["predictor_concepts"]
    rankings = {concepts[0]: names[:5], concepts[1]: names[3:8]}

    def match_many(queries, *, top_k):
        concept, = queries
        ranked = ["Y", *rankings[concept], names[8]]
        assert top_k >= len(ranked)
        return [SimpleNamespace(matches=[SimpleNamespace(feature_name=n, similarity=1 - i / 100)
                                         for i, n in enumerate(ranked)])]

    monkeypatch.setattr(service, "get_matcher", lambda: SimpleNamespace(entries=[*names, "Y"], match_many=match_many))
    eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
    for i, concept in enumerate(concepts):
        await register_concept(database, eid, 1, i, concept, "test", proposal["concept_origins"][i])
    await database.execute("UPDATE memstara_hypothesis_explorations SET exploration_finished=true WHERE exploration_id=$1", eid)

    async def choose(plan, messages, *, tools):
        candidates = json.loads(messages[-1]["content"])["candidates"]
        assert candidates == list(reversed(names[:8]))
        return call("submit_final_features", {"columns": candidates})

    task = await explore(database, tmp_path, plan, 0, 0, select_features=choose)
    evaluation = json.loads(await database.fetchval("SELECT evaluation FROM memstara_blackboard WHERE task_id=$1", task))
    mappings = evaluation["feature_mapping"]
    assert len(mappings) == 10
    assert {(m["concept"], m["column"]): m["similarity_score"] for m in mappings} == {
        (concept, name): 1 - i / 100 for concept, ranked in rankings.items() for i, name in enumerate(ranked, 1)
    }


@pytest.mark.parametrize("count,selected_count", [(0, 0), (1, 0), (64, 2), (65, 65), (100, 1)])
async def test_final_selection_controls_data_handoff(database, scenario, tmp_path, count, selected_count):
    from memstara.pipeline.concept_feature_matching import verify_task
    from memstara.pipeline.experiment_policy import freeze
    from memstara.pipeline.hypothesis_storage import open_exploration, register_concept, complete_matches

    plan, proposal = scenario
    freeze(plan, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    names = [f"feature_{i}" for i in range(count)]
    plan["feature_context"]["features"] = [{"column": name, "meaning": name} for name in names]
    eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
    for i, concept in enumerate(proposal["predictor_concepts"]):
        cid = await register_concept(database, eid, 1, i, concept, "test", proposal["concept_origins"][i])
        await complete_matches(database, eid, cid, dict.fromkeys(names, 0.85 + i * 0.1))
    await database.execute(
        "UPDATE memstara_hypothesis_explorations SET exploration_finished=true WHERE exploration_id=$1", eid
    )
    selected = list(reversed(names))[:selected_count]
    calls = 0

    async def choose(plan, messages, *, tools):
        nonlocal calls
        calls += 1
        assert [t["function"]["name"] for t in tools] == ["submit_final_features"]
        data = json.loads(messages[-1]["content"])
        assert data["candidates"] == names
        assert set(data) == {"objective", "target", "hypothesis_skill", "candidates"}
        return call("submit_final_features", {"columns": selected, "exclusion_reason": "Candidates measure a different outcome."})

    reasons = {}
    details = {}
    options = {"select_features": choose, "no_task_reasons": reasons, "no_task_details": details}
    task = await explore(database, tmp_path, plan, 0, 0, **options)
    assert await explore(database, tmp_path, plan, 0, 0, **options) == task
    assert calls == int(bool(count))
    if not selected_count:
        if count:
            assert details[0] == f"Selected 0 of {count} candidate features. Candidates measure a different outcome."
            exported = json.loads((tmp_path / "empty_feature_selection_loop_1_trial_1.json").read_text())
            assert exported["columns"] == [] and exported["without_individual_reason"] == names
            assert len(exported["concepts"]) == 2
        assert task is None and reasons[0] == ("no_features_selected" if count else "no_features")
        return
    row = dict(await database.fetchrow("SELECT * FROM memstara_blackboard WHERE task_id=$1", task))
    evaluation = json.loads(row["evaluation"])
    assert json.loads(row["columns"]) == selected
    from memstara.audits.feature_audit import match_evidence

    mapping = evaluation["feature_mapping"][0]
    evidence = match_evidence(evaluation, plan, mapping, mapping["column"])
    assert evidence == ["Semantic matcher; hypothesis agent final selection", mapping["concept"],
                        mapping["column"], mapping["similarity_score"], 0.85]
    assert len(evaluation["feature_mapping"]) == len(selected) * 2
    assert evaluation["final_feature_selection"] == {"candidate_count": count, "selected_count": selected_count}
    await verify_task(database, row, evaluation, plan, task)
    with pytest.raises(ValueError, match="predictors differ"):
        await verify_task(database, {**row, "columns": []}, evaluation, plan, task)


@pytest.mark.parametrize(("invalid", "expected"), [
    (["unknown"], "outside the 1 supplied candidates"), (["first", "first"], "repeats feature"),
    (["Y"], "prediction target"), ("first", "must be an array"), ([3], "received int"),
])
async def test_selection_failure_and_resume_after_saved_decision(database, scenario, tmp_path, monkeypatch, invalid, expected):
    from memstara.pipeline import hypothesis_exploration
    from memstara.pipeline.experiment_policy import freeze
    from memstara.pipeline.hypothesis_storage import open_exploration, register_concept, complete_matches

    plan, proposal = scenario
    freeze(plan, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
    cid = await register_concept(database, eid, 1, 0, "Fatigue", "test", proposal["concept_origins"][0])
    await complete_matches(database, eid, cid, {"first": 0.9})
    await database.execute(
        "UPDATE memstara_hypothesis_explorations SET exploration_finished=true WHERE exploration_id=$1", eid
    )
    decisions = iter([invalid, ["first"]])

    async def choose(plan, messages, *, tools):
        return call("submit_final_features", {"columns": next(decisions)})

    async def interrupt(*args):
        raise asyncio.CancelledError()

    async def run():
        return await explore(database, tmp_path, plan, 0, 0, select_features=choose)

    with pytest.raises(ExplorationInterrupted) as error:
        await run()
    assert expected in str(error.value)
    assert error.value.stage == "final_feature_selection"
    assert await database.fetchval("SELECT final_feature_selection FROM memstara_hypothesis_explorations") is None
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 0
    with monkeypatch.context() as patch:
        patch.setattr(hypothesis_exploration, "handoff", interrupt)
        with pytest.raises(asyncio.CancelledError):
            await run()
    assert await run()
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard") == 1


def test_selection_budget_counts_complete_messages_and_tool_schema(monkeypatch):
    import litellm
    from memstara.pipeline.final_feature_selection import check_input_size, SelectionInputTooLarge
    from memstara.pipeline.hypothesis_exploration import FINAL_FEATURE_TOOL

    messages = [{"role": "user", "content": "all candidates"}]
    tools = [FINAL_FEATURE_TOOL]
    model = "review-test"
    monkeypatch.setitem(litellm.model_cost, model, {"max_input_tokens": 10})

    def count(**request):
        assert request == {"model": model, "messages": messages, "tools": tools}
        return 11

    monkeypatch.setattr(litellm, "token_counter", count)
    with pytest.raises(SelectionInputTooLarge):
        check_input_size(model, messages, tools)


@pytest.mark.parametrize("citation_mode", ["predicted", "text_only", "invalid_id"])
async def test_forced_okf_prediction_reaches_selected_column(database, scenario, tmp_path, monkeypatch, citation_mode):
    """Replay one fixed concept and column; vary only the graph citation."""
    import os
    from pathlib import Path
    from memstara import path_reporting
    from memstara.mcp_servers import okf
    from memstara.pipeline.experiment_policy import freeze

    plan, _ = scenario
    source = "addiction-kb/predictions/edges/diseaseassociateswithdisease-p9"
    column = "DX__F31.9__Bipolar disorder, unspecified"
    concept = "Bipolar disorder"
    # Optional read-only copy of the actual input document; CI uses its test row.
    graph = tmp_path / "okf" / (source + ".md")
    graph.parent.mkdir(parents=True)
    corpus = os.environ.get("MEMSTARA_TEST_PREDICTION_OKF")
    if corpus:
        graph.write_bytes((Path(corpus) / (source + ".md")).read_bytes())
    else:
        graph.write_text("---\ntitle: Test predictions\ntype: Predicted Edges\n---\n"
                         "| overall rank | source | target |\n|---|---|---|\n"
                         "| 1490 | bipolar disorder | Bipolar disorder in partial remission |\n")
    monkeypatch.setattr(okf, "_bundle_root", lambda: tmp_path / "okf")
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    plan["feature_context"]["features"] = [{"column": column}]
    plan["path_reporting_policy"] = path_reporting.VERSION
    freeze(plan, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    (tmp_path / "config.json").write_text(json.dumps(plan))
    reference = {}

    async def browse(name, args):
        assert name == "okf_browse"
        return json.loads(okf.okf_browse(**args))

    async def ask(plan, messages):
        last = messages[-1]
        if last["role"] == "user":
            return call("okf_browse", {"source_id": source})
        reply = json.loads(last["content"])
        if "documents" in reply:
            doc, = reply["documents"]
            path, = [p for p in doc["visible_paths"] if p["row"]["overall rank"] == "1490"]
            assert path["status"] == "predicted" and concept.lower() in path["row"]["source"].lower()
            quote = next(line for line in doc["text"].splitlines() if line.startswith("| 1490 |"))
            reference.update(packet_id=reply["packet_id"], source_id=source, path_id=path["path_id"],
                             reason="The candidate diagnosis occurs in this predicted disease association.")
            used = citation_mode != "text_only"
            citation = {**reference, "path_id": "absent-row"} if citation_mode == "invalid_id" else reference
            origin = dict(concept=concept, packet_id=reply["packet_id"], source_id=source,
                          evidence_quote=quote, path_citations=[citation] if used else [],
                          path_review={"declaration": "reviewed", "excluded": [] if used else [{
                              "packet_id": reply["packet_id"], "source_id": source, "path_ids": [path["path_id"]],
                              "reason": "Only the diagnosis label was used, independently of this relationship."}]})
            proposal = dict(predictor_concepts=[concept], rationale="Test diagnosis coding",
                            source_ids=[source], source_tags=["diagnosis"], concept_origins=[origin])
            return call("register_concepts", {"proposals": [proposal]})
        if "registered" in reply:
            if citation_mode == "invalid_id":
                assert not reply["registered"] and "path_id" in reply["rejected"][0]["reason"]
                return {"role": "assistant", "content": "INSUFFICIENT_EVIDENCE: invalid reference"}
        assert reply["registered"][0]["concept_ids"]
        return {"role": "assistant", "content": "Done"}

    def replay_match(name, allowed):
        assert name == concept and column in allowed
        # Fixed match from experiment 31, pipeline 1. Isolate attribution from embedding variability.
        return {column: 0.9323092699050903}

    async def select(plan, messages, *, tools):
        assert json.loads(messages[-1]["content"])["candidates"] == [column]
        return call("submit_final_features", {"columns": [column]})

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, read_source=browse,
                         score=replay_match, select_features=select)
    if citation_mode == "invalid_id":
        assert task is None
        assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_concepts") == 0
        return

    row = dict(await database.fetchrow("SELECT * FROM memstara_blackboard WHERE task_id=$1", task))
    mapping, = json.loads(row["evaluation"])["feature_mapping"]
    assert (mapping["column"], mapping["concept"]) == (column, concept)
    evidence = path_reporting.handoff(plan, row)["evidence"]
    origin, = evidence["concept_origins"]
    assert origin == mapping["concept_origin"]
    assert evidence["disclosure_required"] == (citation_mode == "predicted")
    if citation_mode == "predicted":
        saved, = origin["path_citations"]
        assert saved["source_id"] == source and saved["path_id"] == reference["path_id"]
        assert saved["status"] == "predicted"
    else:
        assert origin["path_citations"] == []


async def test_multi_source_candidate_is_one_stored_concept(database, scenario, tmp_path):
    from unittest.mock import AsyncMock
    from memstara.knowledge_sources.okf import source_discovery as sd, source_extraction as extraction
    from memstara.pipeline.exploration_session import tool
    from memstara.pipeline.hypothesis_storage import complete_matches, open_exploration

    plan, _ = scenario
    plan["hypothesis_policy"].update(source_candidate_extraction=extraction.VERSION,
        source_discovery=sd.PER_SOURCE, source_followup=sd.TYPED_READ,
        concept_path_citations=True, concept_path_review="review")
    eid = await open_exploration(database, plan["run_tag"], tmp_path, None, 1)
    messages = [{"role": "system", "content": "assigned guidance"}]
    for source, status in [("paper", None), ("addiction-kb/mechanisms/test", "observed"),
                           ("addiction-kb/predictions/edges/test", "predicted")]:
        doc = {"id": source, "document_type": "Literature Evidence", "text": "Fatigue and sleep."}
        if status:
            doc["visible_paths"] = [{"path_id": "line-4", "status": status}]
        packet = {"documents": [doc]}
        packet["packet_id"] = save_packet(tmp_path / "config.json", 0, packet)
        messages.append({"role": "user", "name": "controller_source_read", "content": json.dumps(packet)})
    state = {"messages": messages, "source_group": "all", "source_start": 0}
    run = await database.fetchrow("UPDATE memstara_hypothesis_explorations SET resume_state=$1 WHERE exploration_id=$2 RETURNING *",
                                  json.dumps(state), eid)
    async def ask(plan, history, *, tools):
        refs = [r["source_ref"] for r in json.loads(history[1]["content"])["evidence"]]
        return call(extraction.TOOL, {"all_candidates": [{"concept": "Fatigue", "rationale": "Reported symptoms", "sources": refs}]})
    ids = await extraction.collect(database, run, state, plan, 0, ask, AsyncMock(), tool, None)
    assert len(ids) == 1, state["source_candidate_extraction"]
    stored = json.loads(await database.fetchval("SELECT concept_evidence FROM memstara_hypothesis_concepts WHERE concept_id=$1", ids[0]))
    sources = [stored, *stored["additional_sources"]]
    citations = json.loads(await database.fetchval(
        "SELECT source_citations FROM memstara_hypothesis_concepts WHERE concept_id=$1", ids[0]))
    assert [(c["source_id"], c["evidence_quote"]) for c in citations] == [
        (s["source_id"], s["evidence_quote"]) for s in sources]
    assert [s["discovery_source"] for s in sources] == list(sd.SEARCH)
    assert [p["status"] for s in sources for p in s["path_citations"]] == ["observed", "predicted"]
    await complete_matches(database, eid, ids[0], {"first": 0.91})
    assert await database.fetchval("SELECT count(*) FROM memstara_hypothesis_feature_matches WHERE concept_id=$1", ids[0]) == 1


async def test_registered_json_reader_reaches_data_and_result_evidence(database, tmp_path, monkeypatch, scenario):
    """An external reader supplies a JSON record key, without Markdown packets or graph paths."""
    import hashlib
    from pathlib import Path
    from memstara import feature_evidence, research_inputs
    from memstara.env import missing_vars
    from memstara.knowledge_sources import model_only
    from memstara.knowledge_sources.exploration_sources import PROVIDERS
    from memstara.pipeline.exploration_session import ModelKnowledgeSession, proposal_tool, tool, STRINGS, TEXT

    class JsonSession(ModelKnowledgeSession):
        def tools(self, plan):
            schema = {"type": "object", "properties": {"predictor_concepts": STRINGS, "rationale": TEXT, "record": TEXT},
                      "required": ["predictor_concepts", "rationale", "record"]}
            return [proposal_tool(schema), tool("read_entry", {})]

        async def dispatch(self, conn, run, plan, wave, name, args):
            if name == "read_entry":
                return json.loads((Path(self.plan["knowledge_path"]) / "entries.json").read_text())
            return await super().dispatch(conn, run, plan, wave, name, args)

    plan, _ = scenario
    records = {"r17": "Bearing vibration"}
    folder = tmp_path / "records"
    folder.mkdir()
    (folder / "entries.json").write_text(json.dumps(records))

    def inventory(root, issue):
        file = root / "entries.json"
        return {"documents": len(json.loads(file.read_text())), "domains": [],
                "hashes": {"entries.json": hashlib.sha256(file.read_bytes()).hexdigest()}}

    def origins(item, concepts, plan):
        record = item["record"]
        entries = json.loads((Path(plan["knowledge_path"]) / "entries.json").read_text())
        if [entries.get(record)] != concepts:
            raise ValueError("Concept does not match its record")
        return {"concept_origins": [{"record": record, "value": entries[record]}]}

    reader = SimpleNamespace(
        external=True, server=None, bundle_env="MEMSTARA_TEST_JSON_LIBRARY", required_files=("entries.json",),
        display_name="JSON records", inspect_bundle=inventory,
        discovery_session=lambda *args, **kwargs: JsonSession(*args),
        validate_label=model_only.validate_label, registration_context=model_only.registration_context,
        evidence_mode=lambda plan: {}, source_ids=lambda item, plan: [item["record"]],
        origin_fields=origins, registration=lambda item, contract, plan: ([], contract["concept_origins"], ""),
        cited_source_ids=lambda origin: [origin["record"]],
        feature_evidence=lambda origin, match: [{"source_id": origin["record"], "evidence_quote": origin["value"]}],
    )
    monkeypatch.setitem(PROVIDERS, "records", reader)
    monkeypatch.setenv("MEMSTARA_RESEARCH_INPUTS_DIR", str(tmp_path / "input-registry"))
    import os
    dataset = tmp_path / "records-study.csv"
    dataset.write_text("vibration_rms,temperature,load,speed,fault\n" + "".join(f"{i%7},{i%11},{i%3},{i%13},{i%2}\n" for i in range(80)))
    config = {"name": "Records test", "knowledge_mode": "records", "knowledge_path": str(folder),
              "dataset_path": str(dataset),
              "target": {"column": "fault", "positive_label": "1", "negative_label": "0", "description": "Equipment failure"}}
    record = research_inputs.register(config)
    assert record["input_checks_passed"], record["issues"]
    prepared = research_inputs.prepare(record["id"])
    research_inputs.activate(prepared)
    saved = Path(os.environ[reader.bundle_env])
    assert (saved / "entries.json").is_file() and not (saved / "index.md").exists()
    assert not any(reader.bundle_env in p or "AGENTIC_OKF" in p for p in missing_vars(knowledge_mode="records"))
    plan.update(knowledge_mode="records", knowledge_path=str(saved), y_column="fault",
                question="Predict equipment failure", feature_context={"features": [
                    {"column": col} for col in ("vibration_rms", "temperature", "load", "speed")]})
    turns = iter(("read", "register", "finish"))

    async def ask(plan, messages):
        turn = next(turns)
        if turn == "read":
            return call("read_entry", {})
        if turn == "register":
            assert json.loads(messages[-1]["content"]) == records
            return call("register_concepts", {"proposals": [{"predictor_concepts": ["Bearing vibration"],
                        "record": "r17", "rationale": "Recorded sensor measurement"}]})
        assert json.loads(messages[-1]["content"])["registered"]
        return {"role": "assistant", "content": "Done"}

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, score=lambda concept, allowed: {"vibration_rms": 0.91})
    row = dict(await database.fetchrow("SELECT * FROM memstara_blackboard WHERE task_id=$1", task))
    row.update(columns=json.loads(row["columns"]), evaluation=json.loads(row["evaluation"]), result_id=1)
    assert json.loads(row["okf_concept_ids"]) == ["r17"]
    mapping, = row["evaluation"]["feature_mapping"]
    assert (mapping["concept"], mapping["column"], mapping["source_id"]) == ("Bearing vibration", "vibration_rms", "r17")
    # Exercise the production read_results projection, including decoded JSONB columns.
    from memstara.mcp_servers.blackboard import claim_task, submit_result, read_results
    from memstara.mcp_servers.ml import train_and_score
    from memstara import report_inputs
    (tmp_path / "config.json").write_text(json.dumps(plan))
    data = json.loads(await claim_task("data", plan["run_tag"], "data-worker"))
    assert data["task_id"] == task, data
    subset = json.loads(slice_columns(row["columns"], "fault", plan["run_tag"]))
    assert json.loads(await submit_result(task, subset_path=subset["path"], worker="data-worker"))["ok"]
    ml = json.loads(await claim_task("ml", plan["run_tag"], "ml-worker"))
    fitted = json.loads(train_and_score(ml["subset_path"], "fault"))
    assert fitted["features"] == ["vibration_rms"], fitted
    assert json.loads(await submit_result(task, worker="ml-worker"))["ok"]
    assert json.loads(await claim_task("interpret", plan["run_tag"], "interpreter"))["task_id"] == task
    assert json.loads(await submit_result(task, interpretation="Synthetic interpretation", worker="interpreter"))["ok"]

    async def read(registry, name, query):
        assert name == "read_results"
        return json.loads(await read_results(**query))

    async def explain(system, prompt, **kwargs):
        record = json.loads(prompt)
        assert record["interpretation"] == "Synthetic interpretation"
        evidence = feature_evidence.lookup(tmp_path, plan["run_tag"], record["feature_evidence_reference"], "vibration_rms")
        citation, = evidence["features"]["vibration_rms"]
        assert (citation["concept"], citation["source_id"], citation["evidence_quote"]) == ("Bearing vibration", "r17", "Bearing vibration")
        return "Synthetic report from r17.", {"status": "completed"}

    report_tool = {"server": "memstara-blackboard", "tool_name": feature_evidence.TOOL}
    text, receipt = await report_inputs.execute(plan, 1, tmp_path, ("report",),
                                                {"registry": None, "tools": [report_tool]}, explain, read)
    assert receipt["status"] == "completed" and "r17" in text
    from memstara.audits.feature_audit import audit_rows
    saved_result, = (await read(None, "read_results", {"run_tag": plan["run_tag"]}))["results"]
    rows, _ = audit_rows([saved_result], {plan["run_tag"]: (tmp_path, plan)})
    saved_origin, = json.loads(rows[0]["Cited concept sources JSON"])
    assert saved_origin["source_id"] == "r17" and rows[0]["Actual feature"] == "vibration_rms"
    assert rows[0]["Concept source category"] == "JSON records"


async def test_text_documents_with_unseen_names_register_and_match_without_a_plugin(database, tmp_path, scenario):
    from memstara.knowledge_sources import text_files

    plan, _ = scenario
    root = tmp_path / "source"
    root.mkdir()
    (root / "test-bench.log").write_text("Motor vibration indicates bearing wear.")
    (root / "calibration.csv").write_text("speed,load\n10,15\n")
    plan.update(knowledge_mode="text_files", knowledge_path=str(root), y_column="fault",
                question="Predict equipment failure",
                feature_context={"features": [{"column": "vibration_rms"}]},
                knowledge_hashes=text_files.inspect_bundle(root, lambda *issue: pytest.fail(str(issue)))["hashes"])
    actions = iter(["list", "read", "register", "finish"])

    async def ask(plan, messages):
        action = next(actions)
        if action == "list":
            return call("list_documents", {})
        if action == "read":
            assert json.loads(messages[-1]["content"])["documents"] == ["calibration.csv", "test-bench.log"]
            return call("read_document", {"source_id": "test-bench.log"})
        if action == "register":
            page = json.loads(messages[-1]["content"])
            return call("register_concepts", {"proposals": [{"predictor_concepts": ["Motor vibration"],
                        "rationale": "Sensor evidence of wear", "source_id": page["source_id"],
                        "offset": page["offset"], "quote": page["text"]}]})
        assert json.loads(messages[-1]["content"])["registered"]
        return {"role": "assistant", "content": "Done"}

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, score=lambda *_: {"vibration_rms": 0.91})
    result = await database.fetchval("SELECT evaluation FROM memstara_blackboard WHERE task_id=$1", task)
    mapping, = json.loads(result)["feature_mapping"]
    assert mapping["source_citations"] == [{"source_id": "test-bench.log", "offset": 0,
                                           "evidence_quote": "Motor vibration indicates bearing wear."}]
    stored = await database.fetchval("SELECT source_citations FROM memstara_hypothesis_concepts WHERE concept_id=$1",
                                     mapping["concept_id"])
    assert json.loads(stored) == mapping["source_citations"]
