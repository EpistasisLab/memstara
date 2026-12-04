"""Run hypothesis exploration for each replicate. Discover concepts without dataset columns,
then match the registered concepts and select the final input features from the matched column names."""

from memstara.pipeline.experiment_policy import final_selection_record

import json
import logging
from dataclasses import dataclass, field
from functools import partial

import asyncpg

from memstara.combinations import task_books
from memstara.pipeline import empty_selection
from memstara.pipeline.exploration_session import ExplorationInterrupted, STRINGS, TEXT, model_turn, tool
from memstara.pipeline.exploration_sources import discovery_session
from memstara.pipeline.concept_feature_matching import handoff, process_pending, score_concept
from memstara.pipeline.final_feature_selection import select_final_features
from memstara.pipeline.hypothesis_storage import open_exploration


# Follow one replicate from explore() to session.discover(), process_pending(),
# select_final_features() and handoff(). Each step reads or writes the same exploration ID.
# The board receives a per-trial outcome: a data task ID, an interruption,
# or the reason a completed exploration produced no data task.
@dataclass
class ExplorationWave:
    tasks: dict[int, int] = field(default_factory=dict)
    failures: dict[int, dict] = field(default_factory=dict)
    no_task_reasons: dict[int, str] = field(default_factory=dict)
    no_task_details: dict[int, str] = field(default_factory=dict)


# For a worked input to explore_wave(), see test_no_proposal_requires_resolution in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
async def explore_wave(connect, root, plan, wave, trials, *, previous_failures=None, **options):
    # A connection failure can be retried with a fresh session. A model or tool
    # interruption is recorded against its trial so the wave can report it.
    result = ExplorationWave()
    for trial in trials:
        previous = (previous_failures or {}).get(str(trial), {})
        resume_database = previous.get("stage") == "database"
        for attempt in range(1, 4):
            conn = None
            try:
                conn = await connect()
                task = await explore(conn, root, plan, wave, trial, resume_database=resume_database,
                                     no_task_reasons=result.no_task_reasons, no_task_details=result.no_task_details, **options)
                if task is not None:
                    result.tasks[trial] = task
                break
            except ExplorationInterrupted as exc:
                result.failures[trial] = {"stage": exc.stage, "reason": str(exc)}
                break
            except (
                OSError,
                asyncpg.PostgresConnectionError,
                asyncpg.CannotConnectNowError,
                asyncpg.InterfaceError,
            ) as exc:
                if conn is not None and not conn.is_closed() and not isinstance(exc, asyncpg.PostgresConnectionError):
                    raise
                from memstara.pipeline.board_reads import record_stop

                record_stop(
                    root,
                    "exploration_database_disconnected",
                    stage="database",
                    loop=wave + 1,
                    trial=trial,
                    attempt=attempt,
                    error=exc,
                    run_tag=plan["run_tag"],
                )
                if attempt == 3:
                    result.failures[trial] = {"stage": "database", "reason": type(exc).__name__, "attempts": attempt}
            finally:
                if conn is not None and not conn.is_closed():
                    try:
                        await conn.close()
                    except (OSError, asyncpg.PostgresConnectionError) as exc:
                        # asyncpg aborts a failed close. The completed transaction is already durable.
                        logging.getLogger(__name__).warning(
                            "Trial %s: database close failed (%s)", trial, type(exc).__name__
                        )
    return result

# The final selection call receives this tool after concept matching.
FINAL_FEATURE_TOOL = tool(
    "submit_final_features",
    {"columns": STRINGS, "exclusion_reason": TEXT,
     "excluded_candidate_groups": {"type": "array", "items": {
         "type": "object", "properties": {"columns": STRINGS, "reason": TEXT,
             "category": {"type": "string", "enum": list(empty_selection.CATEGORIES)}},
         "required": ["columns", "reason", "category"]}}}, ["columns"],
)

# When tracing stored results from explore(), check memstara_hypothesis_concepts,
# memstara_hypothesis_explorations.
# For a worked input to explore(), see test_native_model_tool_boundary in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
async def explore(
    conn,
    root,
    plan,
    wave,
    trial,
    *,
    ask=None,
    select_features=None,
    read_source=None,
    registry=None,
    wait=None,
    score=None,
    resume_database=False,
    no_task_reasons=None,
    no_task_details=None,
):
    # One replicate owns one exploration ID. Use it to reconnect the transcript,
    # registered concepts, matches and eventual data task across retries.
    from memstara.pipeline.no_knowledge import scope

    plan = scope(plan, wave)
    eid = await open_exploration(conn, plan["run_tag"], root, plan.get("combination_plan"), trial + 1)
    # A dropped database session releases ownership. Concurrent resumes read the winner's durable state.
    await conn.execute("SELECT pg_advisory_lock(-$1::bigint)", eid)
    try:
        run = await conn.fetchrow("SELECT * FROM memstara_hypothesis_explorations WHERE exploration_id=$1", eid)
        if run["data_task_id"]:
            return run["data_task_id"]
        if resume_database:
            # Only a deliberate recovery reopens an exhausted reservation with no acknowledged commit.
            await conn.execute(
                """UPDATE memstara_hypothesis_concepts SET attempts=0
                WHERE exploration_id=$1 AND status='pending' AND attempts>=3""",
                eid,
            )
        # snapshot.freeze() stores the discovery instruction and assigned skill together
        # under board/hypothesis_exploration:<skill>. Resume uses the saved conversation.
        books = task_books(plan, trial).get("hypothesis") or [""]
        book = books[trial % len(books)]
        definition = plan["prompts"].get(f"board/hypothesis_exploration:{book}")
        if not definition:
            raise ValueError("Missing frozen concept exploration prompt")
        system = definition["system_prompt"]
        # Choose the reading implementation after applying the replicate's knowledge condition.
        session = discovery_session(conn, run, plan, wave, book, system, ask, wait,
                                    read_source=read_source, registry=registry)
        incomplete = await session.discover()
        if incomplete:
            reason, detail = incomplete
            if no_task_reasons is not None:
                no_task_reasons[trial] = reason
            if no_task_details is not None:
                no_task_details[trial] = detail
            return None

        # Prepare the eligible column set for the controller's later matcher call.
        # These column names are kept out of the discovery conversation.
        allowed = {row["column"] for row in plan["feature_context"]["features"]} - {plan["y_column"]}
        if policy := plan.get("feature_selection_policy"):
            allowed.intersection_update(policy["eligible_features"])
        # Historical policies without a cap accepted every eligible predictor.
        limit = plan["hypothesis_policy"].get("max_matches_per_concept")
        # score_concept always uses a cosine floor of 0.85, even when the saved policy omits it.
        scorer = score or partial(score_concept, limit=limit)
        recover_errors = bool(run["technical_error"])
        # The controller calls the matcher after exploration so that candidate column
        # names cannot influence which concepts the hypothesis agent proposes next.
        # Memstara controller: match registered concepts after the discovery loop exits.
        if not await process_pending(conn, eid, allowed, resume=recover_errors, score=scorer):
            raise ExplorationInterrupted("matcher", "Matching interrupted before data handoff")
        if final_selection_record(plan["hypothesis_policy"]) and run["final_feature_selection"] is None:
            if wait:
                await wait()
            try:
                # The hypothesis agent now selects features from one deduplicated list
                # of candidate columns across all registered concepts.
                # Hypothesis agent: make the final predictor selection in a separate model call.
                await select_final_features(conn, eid, plan, book, select_features or model_turn, FINAL_FEATURE_TOOL)
            except ValueError as exc:
                await conn.execute(
                    """UPDATE memstara_hypothesis_explorations SET technical_error=$2,
                       error_history=error_history || $3::jsonb WHERE exploration_id=$1""",
                    eid, str(exc), json.dumps([{"stage": "final_feature_selection", "error": str(exc)}]),
                )
                raise ExplorationInterrupted("final_feature_selection", str(exc)) from exc
        # Create or recover the data task using the final columns. If the selection
        # is empty, retain the reason and available audit details for this trial.
        task = await handoff(conn, eid, plan, trial)
        if task is None:
            outcome = await conn.fetchrow(
                "SELECT stop_reason, final_feature_selection FROM memstara_hypothesis_explorations WHERE exploration_id=$1", eid
            )
            if no_task_reasons is not None:
                no_task_reasons[trial] = outcome["stop_reason"]
            if outcome["stop_reason"] == "no_features_selected":
                decision = json.loads(outcome["final_feature_selection"])
                trace = decision.get("empty_selection_audit")
                if trace is not None:
                    from pathlib import Path
                    from memstara.pipeline.checkpoint import atomic_json

                    atomic_json(Path(root) / f"empty_feature_selection_loop_{wave + 1}_trial_{trial + 1}.json",
                                {"run_tag": plan["run_tag"], "exploration_id": eid, "columns": [],
                                 "exclusion_reason": decision.get("exclusion_reason"), **trace})
                count = len(decision["input"]["candidates"])
                reason = decision.get("exclusion_reason") or "No agent explanation was recorded."
                if no_task_details is not None:
                    no_task_details[trial] = f"Selected 0 of {count} candidate features. {reason}"
        return task
    finally:
        if not conn.is_closed():
            await conn.execute("SELECT pg_advisory_unlock(-$1::bigint)", eid)
