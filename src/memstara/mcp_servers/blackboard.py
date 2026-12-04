#!/usr/bin/env python3
# To trace how this module is used, follow its import in ../../../scripts/check_blackboard.py and
# ../../../scripts/check_v1_postgres.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_paired_ml.py and
# ../../../tests/test_board_columns.py.
"""MCP server — the only way an agent touches the shared work board."""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
from typing import Any
from memstara.board_records import BOARD_DETAIL_COLUMNS, decode_board_row
from memstara.combinations import task_books
from memstara.path_reporting import task_provenance
from memstara.pipeline.question_contract import QuestionProposal, FeatureMapping

import asyncpg  # PostgreSQL async driver
from mcp.server.fastmcp import FastMCP

# This is a child process, so the parent's debugger cannot reach it. It waits for a
# debugger only when MEMSTARA_DEBUGPY contains this server's name — otherwise it
# does nothing at all. See src/memstara/mcp_servers/debug_hook.py.
from memstara.mcp_servers.debug_hook import quiet_child, wait_for_debugger

quiet_child()  # silences the three startup messages a child prints
wait_for_debugger("memstara-blackboard")

mcp = FastMCP("memstara-blackboard")

# Who comes next once a stage finishes. A stage missing from this table (interpret)
# is the last one. submit_result reads this to decide whether status becomes
# 'ready' (there is a next stage) or 'done'.
NEXT_STAGE = {"hypothesis": "data", "data": "ml", "ml": "interpret"}


# The address used when the environment variable is unset. It points at the container
# compose.yml starts. Port 5463 — a **different database** from core's 5453.
DEFAULT_DSN = "postgresql://memstara:memstara@localhost:5463/memstara"


def _dsn() -> str:
    """Read the address the same way blackboard.py does — Memstara's database, not core's.

    Read lazily rather than at import time: `os.environ[...]` up top kills the server
    during startup, and core reports that only as "tools available: []".
    """
    url = os.environ.get("MEMSTARA_DATABASE_URL", "").strip() or DEFAULT_DSN
    # SQLAlchemy attaches the driver to the scheme, as in "postgresql+asyncpg://",
    # but asyncpg does not understand that form. Strip it off if it is there.
    return re.sub(r"^postgresql\+\w+://", "postgresql://", url)


def _err(e: Exception) -> str:
    """Turn an exception into JSON the agent can read, including the type's name.

    A tool never lets an exception out. Raised, it reads to the agent only as "the
    tool is broken", leaving nothing to reason about what should be fixed.
    """
    return json.dumps({"error": f"{type(e).__name__}: {e}"})


def _pipeline_run() -> str:
    from memstara.evaluation import active_plan

    config = active_plan() or {}
    primary = config.get("hypothesis_policy", {}).get("version") in ("knowledge_only_v1", "iterative_discovery_v1")
    return str(config.get("run_tag", "")) if config.get("pipeline_id") or primary else ""


@mcp.tool()
async def freeze_hybrid_candidate(
    questions: list[QuestionProposal], origin_run: str, origin_wave: int, writer: str = ""
) -> str:
    """Freeze one isolated model-knowledge candidate before graph retrieval.

    Use predictor_concepts, rationale, source_ids=[], okf_tags=[] and exact
    proposed_mapping rows with source_id="". This does not create a training task.
    """
    from memstara.evaluation import active_plan
    from memstara.pipeline.hybrid import save_baseline

    try:
        plan = active_plan() or {}
        if origin_run != plan.get("run_tag") or not isinstance(questions, list) or len(questions) != 1:
            raise ValueError("Freeze one candidate for this execution only")
        record = save_baseline(plan, origin_wave, questions[0])
        return json.dumps({"frozen": True, "baseline_sha256": record["sha256"], "columns": record["columns"]})
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return _err(exc)


@mcp.tool()
def review_candidate(trial: int, phase: str, mapping: list[FeatureMapping], text: str,
                     path_uses: list[dict[str, str]] | None = None) -> str:
    """Non-blocking local check before question/task submission; no model or retrieval.

    One preview per phase (question or hypothesis) and trial. For a question use
    origin_wave * trials. Returns reasons for at most one correction pass. Never
    changes the candidate or authorizes a source-policy exception.
    """
    from memstara.evaluation import active_plan
    from memstara.pipeline.evidence_review import preview
    try:
        return json.dumps(preview(active_plan() or {}, os.environ.get("MEMSTARA_RUN_CONFIG", ""),
                                  trial, phase, mapping, text, path_uses))
    except Exception:
        return json.dumps({"status": "review_unavailable", "execution_effect": "none"})


# For a worked input to create_task(), see test_task_carries_contract_into_evaluation in
# ../../../tests/test_question_contract.py.
@mcp.tool()
async def create_task(
    run_tag: str,
    trial: int,
    perspective: str,
    hypothesis: str,
    columns: list[str],
    y_column: str,
    okf_concept_ids: list[str] | None = None,
    question_id: int = 0,
    feature_mapping: list[FeatureMapping] | None = None,
    path_uses: list[dict[str, str]] | None = None,
) -> str:
    """Put a new task on the board. The hypothesis stage uses this.

    Args:
        run_tag: which pipeline run this belongs to.
        trial: trial number within that run.
        perspective: the angle this trial was asked to take.
        hypothesis: one sentence on why these columns should predict the outcome.
        columns: a JSON list of column names, spelled exactly as the matcher spelled
            them. Not a comma-joined string: 158 of this cohort's 1,393 column names
            contain a comma inside the name (`LAB__HDL CHOLESTEROL, DIRECT`), so a
            joined string cannot be split back apart.
        y_column: the outcome column these are meant to predict, spelled as the dataset
            spells it. Recorded on the task so every later stage reads it from the board
            rather than being told separately.
        okf_concept_ids: a JSON list of the knowledge-source concept ids relied on.
        feature_mapping: For each selected column, supply concept (exact assigned predictor),
            column, source_id (one of okf_concept_ids), and clinical rationale.
            Every assigned concept and selected column must be covered for new runs.
            With selection_search_policy, also copy retrieval_id and matcher_query
            from the matcher result; rationale explains selection and alternative choices.
        path_uses: Actual paths used, each with source_id, path_id and rationale.
            Copy IDs from okf_read knowledge_provenance.paths. Never invent IDs.
            Optional for literature, random or no-knowledge workflows.
            For explicit per-feature attribution, also record column and concept on each
            used path, or evidence_path_id on its feature mapping. This records use only;
            do not prefer predicted paths or invent a link to complete attribution.
        question_id: which question bank row this trial came from, if the driver gave
            you one. 0 means none — the run used the built-in perspective list instead.
            Recorded so a finished result can be traced back to what was asked, not
            just what was answered.

    Returns:
        JSON with the new task_id. The row starts as ready for the data stage.
    """
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    from memstara.pipeline.question_contract import enabled, validate_saved, hypothesis_text

    # A bare string is refused rather than iterated. Python would iterate it
    # character by character and store a JSON array of single letters — a task the
    # data stage then reports as 30-odd missing columns, which reads like a naming
    # problem and is not one.
    from memstara.evaluation import active_plan

    snapshot = active_plan()
    from memstara.pipeline.mapping_feedback import reject as mapping_rejection

    def reject_mapping(response):
        return mapping_rejection(snapshot, trial, question_id, response)
    if snapshot and (y_column != snapshot["y_column"] or run_tag != snapshot["run_tag"]):
        return json.dumps({"error": "Task target or run differs from the immutable run configuration"})
    if isinstance(columns, list) and (
        y_column in columns
        or (os.environ.get("MEMSTARA_OUTCOME_COLUMN") and os.environ["MEMSTARA_OUTCOME_COLUMN"] in columns)
    ):
        return json.dumps({"error": "The target must not be included as a feature"})
    if isinstance(columns, str) or isinstance(okf_concept_ids, str):
        return json.dumps(
            {
                "error": "columns and okf_concept_ids must be lists, not strings",
            }
        )

    # Surrounding whitespace is stripped and empty entries dropped; the name itself,
    # commas included, is left exactly as given.
    cols = [str(c).strip() for c in columns if str(c).strip()]
    ids = [str(c).strip() for c in (okf_concept_ids or []) if str(c).strip()]
    from memstara.pipeline.feature_selection import validate as validate_selection, scoped

    try:
        from memstara.pipeline.stage_contracts import hypothesis_mode
        if snapshot and hypothesis_mode(snapshot, trial // (snapshot.get("trials") or 1)) == "matcher_no_feedback":
            return json.dumps({"error": "The controller creates this replicate's task from its completed matches"})
        feature_selection = validate_selection(columns, snapshot, trial)
        snapshot = scoped(snapshot, trial)
        if (snapshot or {}).get("no_knowledge_condition") and (ids or path_uses):
            raise ValueError("No-knowledge tasks must not contain source IDs or knowledge paths")
    except ValueError as exc:
        return reject_mapping({"error": str(exc), "code": "invalid_feature_selection"})
    from memstara.pipeline.critic import review

    try:
        critic = review(cols, snapshot, question_id, trial)
    except (OSError, ValueError):
        return json.dumps({"error": "Critic audit unavailable; no training task created"})
    if critic and critic["verdict"] == "rejected":
        return json.dumps({"error": "Pre-training critic rejected this candidate", "critic": critic})
    from memstara.pipeline.question_contract import predictor_column_error

    column_error = predictor_column_error(cols, snapshot)
    if column_error:
        return reject_mapping(column_error)
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            # Changes to memstara_blackboard within this block commit together. An exception
            # leaving the block rolls them back.
            async with conn.transaction():
                # A new row always starts as status='ready', task_type='data' — ready
                # for the data stage to pick up the moment it is created.
                # Writing y_column here matters: every later stage reads that value off
                # the board rather than being told it separately in a prompt.
                contract = None
                if enabled(snapshot):
                    if not question_id:
                        return json.dumps({"error": "A new fixed-target question is required before creating a task"})
                    question = await conn.fetchrow(
                        "SELECT text, question_contract, origin_run, claimed_run FROM memstara_questions "
                        "WHERE question_id=$1",
                        question_id,
                    )
                    if not question or question["origin_run"] != run_tag or question["claimed_run"] != run_tag:
                        return json.dumps({"error": "The question must belong to and be claimed by this run"})
                    contract = question["question_contract"]
                    if isinstance(contract, str):
                        contract = json.loads(contract)
                    try:
                        validate_saved(contract, question["text"], snapshot)
                        if "origin_wave" in contract and (
                            type(trial) is not int
                            or trial < 0
                            or trial // snapshot["trials"] != contract["origin_wave"]
                        ):
                            raise ValueError("Task iteration does not match the assigned question")
                        if perspective != question["text"] or hypothesis != hypothesis_text(contract):
                            raise ValueError("Question and hypothesis must match the fixed-target contract exactly")
                        from memstara.pipeline.ablation import enabled as ablation_enabled

                        if ablation_enabled(snapshot) and ids:
                            raise ValueError("OKF ablation tasks must not claim knowledge source IDs")
                        baseline_only = bool(contract.get("hybrid")) and not contract["hybrid"]["augmentation_columns"]
                        from memstara.pipeline.continuation_review import record_and_proceed
                        if not cols or (not ids and not ablation_enabled(snapshot) and not baseline_only and not record_and_proceed(snapshot)):
                            raise ValueError("Grounded feature columns and knowledge concept IDs are required")
                    except ValueError as exc:
                        return reject_mapping({"error": str(exc), "code": "invalid_question_contract"})
                if snapshot and snapshot.get("recovery_policy", {}).get("version") == "artifact_checked_v1":
                    from memstara.pipeline.question_contract import validate_mapping

                    if contract:
                        try:
                            validate_mapping(feature_mapping, contract, cols, ids)
                        except ValueError as exc:
                            return reject_mapping({"error": str(exc), "code": "invalid_feature_mapping",
                                                   "details": getattr(exc, "details", {})})
                    await conn.execute("SET LOCAL lock_timeout = '3s'")
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"memstara:create:{run_tag}:{trial}"
                    )
                    existing = await conn.fetchrow(
                        "SELECT task_id, question_id, status, task_type FROM memstara_blackboard "
                        "WHERE run_tag=$1 AND trial=$2 ORDER BY task_id LIMIT 1",
                        run_tag,
                        trial,
                    )
                    if existing:
                        if existing["question_id"] != (int(question_id) or None):
                            return json.dumps({"error": "Trial already belongs to another question"})
                        return json.dumps({**dict(existing), "reused": True})
                from memstara.pipeline.selection_search import prepare as prepare_selection
                try:
                    selection_search, selection_error = await prepare_selection(
                        conn, snapshot, trial, cols, feature_mapping, question_id)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    return reject_mapping({"error": str(exc), "code": "invalid_selection_receipt"})
                if selection_error:
                    return reject_mapping(selection_error)
                from memstara.pipeline.evidence_review import final_review
                evidence_review = final_review(snapshot, os.environ.get("MEMSTARA_RUN_CONFIG", ""), trial,
                                               feature_mapping, perspective, path_uses)
                from memstara.pipeline.archived_concept_assessment import task_review
                semantic_review = task_review(os.environ.get("MEMSTARA_RUN_CONFIG", ""), question_id, run_tag)
                task_id = await conn.fetchval(
                    """
                    INSERT INTO memstara_blackboard
                        (run_tag, trial, perspective, status, task_type,
                         hypothesis, columns, y_column, okf_concept_ids, question_id, evaluation, hypothesis_id)
                    VALUES ($1, $2, $3, 'ready', 'data', $4, $5::jsonb, $6, $7::jsonb, $8, $9::jsonb,
                        COALESCE((SELECT writer FROM memstara_questions WHERE question_id=$8), 'hypothesis'))
                    RETURNING task_id
                    """,
                    run_tag,
                    trial,
                    perspective,
                    hypothesis,
                    json.dumps(cols),
                    y_column,
                    json.dumps(ids),
                    (int(question_id) or None),
                    json.dumps(
                        {
                            "config_hash": snapshot.get("config_hash"),
                            "plan": snapshot["evaluation"],
                            "skills": task_books(snapshot, trial),
                            "hypothesis_policy": {
                                **snapshot.get("hypothesis_policy", {}),
                                **({"kind": contract["kind"]} if contract and "kind" in contract else {}),
                            },
                            "question_contract": contract,
                            "feature_mapping": feature_mapping,
                            **({"selection_search": selection_search} if selection_search else {}),
                            **({"concept_evidence_review": semantic_review} if semantic_review is not None else {}),
                            **({"evidence_review": evidence_review} if evidence_review is not None else {}),
                            **({"hybrid": contract["hybrid"]} if contract and contract.get("hybrid") else {}),
                            "critic": critic,
                            "knowledge_provenance": task_provenance(
                                ids,
                                os.environ.get("MEMSTARA_RUN_CONFIG", ""),
                                run_tag=run_tag,
                                trial=trial,
                                question_id=question_id,
                                path_uses=path_uses,
                                snapshot=snapshot, mappings=feature_mapping, columns=cols,
                            ),
                            **({"feature_selection": feature_selection} if feature_selection else {}),
                        }
                        if snapshot
                        else {}
                    ),
                )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001 - the agent must see why
        return _err(e)
    return json.dumps({"task_id": task_id, "status": "ready", "task_type": "data"})


# For a worked input to lookup_predictor_catalog(), see
# test_full_catalog_lookup_includes_columns_omitted_from_preview in
# ../../../tests/test_executable_question.py.
@mcp.tool()
async def lookup_predictor_catalog(queries: list[str], offset: int = 0, limit: int = 20) -> str:
    """Search ALL frozen predictor names and label meanings, not a partial index.

    A row matches any literal query (case insensitive). Try clinical synonyms or
    diagnosis codes separately. Empty queries browse the full catalog. Follow
    next_offset for all matches. This exposes metadata only, never outcomes or rows.
    """
    from memstara.evaluation import active_plan

    plan = active_plan() or {}
    if plan.get("question_feasibility_policy") != "explicit_columns_v1":
        return json.dumps({"error": "Full catalog lookup is not enabled for this execution"})
    if (
        not isinstance(queries, list)
        or len(queries) > 12
        or any(not isinstance(q, str) or not q.strip() or len(q) > 160 for q in queries)
        or type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 40
    ):
        return json.dumps({"error": "Use up to 12 nonempty queries, a nonnegative offset, and limit 1–40"})
    # The catalog defines availability only. Frozen selection policy still
    # validates which columns may actually be used when the question is saved.
    features = (plan.get("feature_context") or {}).get("features", [])
    matches = [
        row
        for row in features
        if row.get("column") != plan.get("y_column")
        and (
            not queries
            or any(q.casefold() in (row["column"] + " " + row.get("meaning", "")).casefold() for q in queries)
        )
    ]
    return json.dumps(
        {
            "source": "full_frozen_predictor_catalog",
            "total": len(matches),
            "matches": matches[offset : offset + limit],
            "next_offset": offset + limit if offset + limit < len(matches) else None,
            "note": "Literal search only: zero matches is not proof that no synonym exists. "
            "Similarity alone is not clinical equivalence.",
        }
    )


# For a worked input to read_context_payload(), see
# test_mcp_reader_uses_only_active_execution_root in ../../../tests/test_context_payloads.py.
@mcp.tool()
async def read_context_payload(reference: str, pointer: str = "", offset: int = 0, limit: int = 8000) -> str:
    """Read omitted evidence from this execution using its opaque context_reference.

    Use JSON pointer paths from the index to select fields; page long content using
    next_offset, keeping the same reference and pointer. limit must be 1..12000.
    JSON objects stored inside text fields can be traversed directly, for example
    /interpretation_input/models. This never reruns a tool or changes a task. Only references issued
    in this execution are readable. Do not guess omitted evidence.
    """
    from pathlib import Path
    from memstara.evaluation import active_plan
    from memstara.pipeline.context_payloads import enabled, read

    try:
        source = os.environ.get("MEMSTARA_RUN_CONFIG")
        if not source or not enabled(active_plan()):
            raise ValueError("Context retrieval is not enabled for this execution")
        return json.dumps(read(Path(source).resolve().parent, reference, pointer, offset, limit))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        return json.dumps(
            {
                "error": "Context payload unavailable or invalid selection",
                "error_type": type(exc).__name__,
            }
        )


# For a worked input to claim_task(), see test_concurrent_claims_are_unique_and_scoped in
# ../../../tests/integration/test_postgres.py.
@mcp.tool()
# The worker asks for one ready row of its task type. Once claimed, that task ID is the handle
# the worker uses to submit its result.
async def claim_task(task_type: str, run_tag: str = "", worker: str = "", saved_columns: bool = False) -> str:
    """Take one waiting task of your type, so nobody else can take it.

    Args:
        saved_columns: for a named data worker, return a compact task reference and
            resume its existing claim. Use submit_result(extract_saved_columns=True).
        task_type: one of "data", "ml", "interpret" — the stage you are.
        run_tag: the run you are working. Pass the one you were told to work and you
            will only ever be handed tasks from it. Leaving it empty takes the oldest
            waiting task of your type from *any* run — which is how a task abandoned
            by some earlier, unrelated run ends up being done, and paid for, by this
            one. Do not leave it empty when you were given a run tag.
        worker: who you are — the name you were given in your instructions. It is
            written onto the task and is what ``submit_result`` compares against, so
            pass the **same** string to both. When two workers of one type are running
            it is the only thing that tells them apart: leave it empty and the board
            records the task as held by nobody, and a result submitted late, after the
            task was handed to somebody else, is no longer refused.

    Returns:
        JSON with the task and everything earlier stages left on it, including
        ``y_column`` — the outcome to predict, carried on the task so no stage has to be
        told it separately, and ``claimed_by``, the identity it was recorded under.
        When the board has nothing waiting for you it returns
        ``{"task_id": null}`` — that means
        there is no work for you right now, so stop. Do not invent a task and do not
        take one of another type.
    """
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    if saved_columns and (task_type != "data" or not worker or not run_tag):
        return json.dumps({"error": "Saved-column claims require a data worker and run tag"})
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            # The whole point of this server, in one statement. FOR UPDATE locks the
            # row we picked; SKIP LOCKED makes a second claimer step over it instead
            # of waiting, so two agents of the same type never end up on one task.
            # Without SKIP LOCKED the second claimer waits for the first and then
            # takes **the very same row** once the first is done.
            #
            # None of this is visible from a breakpoint — while execution is stopped
            # there is no contention. Seeing it takes two psql windows.
            #
            # The run_tag condition is what keeps one run out of another's work. Without
            # it this picks the oldest ready row of the type from the whole board, and
            # ORDER BY task_id means *oldest* — so a task abandoned by a run that died
            # weeks ago is the first thing the next run reaches for. It then does that
            # work, on that run's money, and files the result under the dead run's tag.
            # run_lock() does not cover this: it only stops two drivers on the *same* tag.
            # Changes to memstara_blackboard within this block commit together. An exception
            # leaving the block rolls them back.
            async with conn.transaction():
                owned_id = None
                if run_tag and worker and task_type in ("data", "ml", "interpret"):
                    await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1), hashtext($2))", run_tag, worker)
                    # Wait for a concurrent submission to finish before choosing another task.
                    owned_id = await conn.fetchval(
                        "SELECT task_id FROM memstara_blackboard WHERE run_tag=$1 AND claimed_by=$2 "
                        "AND task_type=$3 AND status='in_progress' ORDER BY task_id LIMIT 1 FOR UPDATE",
                        run_tag, worker, task_type,
                    )
                row = await conn.fetchrow(
                    """
                    UPDATE memstara_blackboard SET
                        status     = 'in_progress',
                        attempts   = attempts + CASE WHEN status = 'ready' THEN 1 ELSE 0 END,
                        claimed_at = now(),
                        -- Written in the same statement that takes the row, not in a
                        -- second one afterwards. Between two statements there is a
                        -- moment where the task is in_progress and held by nobody,
                        -- and that moment is exactly what the column exists to close.
                        claimed_by = $3,
                        updated_at = now()
                    WHERE task_id = COALESCE($5::bigint, (
                        SELECT task_id FROM memstara_blackboard
                        WHERE task_type = $1 AND status = 'ready'
                          -- An empty string reads the whole board, as before
                          -- (backward compatible).
                          AND ($2 = '' OR run_tag = $2)
                          AND (NOT (evaluation ? 'interpretation_branch')
                               OR evaluation->'interpretation_branch'->>'worker' = $3)
                        ORDER BY task_id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    ))
                    RETURNING task_id, run_tag, trial, perspective, hypothesis,
                              CASE WHEN NOT $4 THEN columns END AS columns, y_column, okf_concept_ids, subset_path,
                              columns_used, auc, feature_importance, model, claimed_by,
                              CASE WHEN NOT $4 THEN evaluation END AS evaluation, hypothesis_id,
                              question_id
                    """,
                    task_type,
                    run_tag,
                    worker,
                    saved_columns,
                    owned_id,
                )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)

    # None comes back when there is nothing to claim. Not turning this into an error
    # matters — "there is no work for me right now" is a normal state, and the agent
    # is supposed to stop here.
    if row is None:
        return json.dumps({"task_id": None})

    out: dict[str, Any] = dict(row)
    # These are stored as JSON strings in the database. They are unpacked into Python
    # values before being returned — left packed, the agent would have to parse JSON
    # out of a string a second time.
    # The empty default differs by field: [] for the lists, {} for the importances.
    for k in ("columns", "okf_concept_ids", "columns_used", "feature_importance", "evaluation"):
        out[k] = json.loads(out[k]) if out[k] else ([] if k != "feature_importance" else {})
    if task_type == "data":
        from memstara.evaluation import active_plan
        from memstara.data_allocation import request as allocation_request

        if saved_columns:
            out = {k: out[k] for k in ("task_id", "run_tag", "trial", "y_column", "claimed_by")}
            out["extract_saved_columns"] = True
        specification = allocation_request(active_plan(), out["trial"])
        if specification:
            out["data_allocation_request"] = specification
    if task_type == "interpret":
        from memstara.evaluation import active_plan
        from memstara.specialist_xai import handoff, record_io

        try:
            snapshot = active_plan()
            evidence = handoff(snapshot, out, worker)
            if evidence:
                out["evaluation"] = {
                    k: v for k, v in out["evaluation"].items() if k not in ("model_results", "specialist_xai")
                }
                out["interpretation_input"] = evidence
                out["interpretation_input_record"] = record_io(snapshot, out, worker, evidence)
        except (ValueError, KeyError, OSError) as exc:
            return json.dumps(
                {
                    "error": "Specialist Interpretation input rejected",
                    "error_type": type(exc).__name__,
                    "task_id": out["task_id"],
                }
            )
    if task_type == "interpret":
        from memstara.path_reporting import handoff as path_handoff
        provenance_input = path_handoff(active_plan(), out)
        if provenance_input is not None:
            out["path_provenance"] = provenance_input
    # default=str — JSON does not know values such as datetime, so they become strings.
    return json.dumps(out, ensure_ascii=False, default=str)


# For a worked input to recover_interpretation(), see
# test_interpretation_retry_is_bounded_and_keeps_ml_artifact in
# ../../../tests/test_iteration_recovery.py.
@mcp.tool()
async def recover_interpretation(task_id: int, worker: str) -> str:
    """Controller-only recovery after a worker has returned; never replays data/ML.

    Not granted to any agent role. One retry per task, scoped to its current owner
    and run. No recovery of completed, failed, unowned or actively running calls.
    The controller is responsible for verifying the agent call has returned.
    """
    scope = _pipeline_run()
    if not scope or not worker:
        return json.dumps({"error": "Run scope and worker are required"})
    try:
        conn = await asyncpg.connect(_dsn(), command_timeout=5)
        try:
            # Changes to memstara_blackboard within this block commit together. An exception
            # leaving the block rolls them back.
            async with conn.transaction():
                await conn.execute("SET LOCAL lock_timeout = '2s'")
                row = await conn.fetchrow(
                    "SELECT status, task_type, claimed_by, evaluation FROM memstara_blackboard "
                    "WHERE task_id=$1 AND run_tag=$2 FOR UPDATE",
                    task_id,
                    scope,
                )
                if not row or row["status"] != "in_progress" or row["task_type"] != "interpret":
                    return json.dumps({"ok": False, "reason": "No unfinished interpretation owned by this run"})
                if row["claimed_by"] != worker:
                    return json.dumps({"error": "Worker does not own this task"})
                from memstara.interpretation_fanout import metadata

                evaluation = metadata(row["evaluation"])
                count = evaluation.get("interpretation_recovery_count", 0)
                if count >= 1:
                    return json.dumps({"ok": False, "reason": "Interpretation recovery limit reached"})
                evaluation["interpretation_recovery_count"] = count + 1
                await conn.execute(
                    "UPDATE memstara_blackboard SET status='ready', claimed_by='', claimed_at=NULL, "
                    "evaluation=$2::jsonb WHERE task_id=$1",
                    task_id,
                    json.dumps(evaluation),
                )
                return json.dumps({"ok": True, "status": "ready", "task_id": task_id})
        finally:
            await conn.close()
    except Exception as exc:
        return _err(exc)


# For a worked input to recover_data_handoff(), see test_committed_data_handoff_is_never_requeued
# in ../../../tests/integration/test_data_handoff_recovery.py.
@mcp.tool()
async def recover_data_handoff(task_id: int, worker: str) -> str:
    """Controller-only recovery after a worker has returned; never infers a saved result from prose.

    Not granted to any agent role. At most five retries per task, scoped to its current owner
    and run. No recovery of completed, failed, unowned or actively running calls.
    The controller is responsible for verifying the agent call has returned.
    """
    scope = _pipeline_run()
    if not scope or not worker:
        return json.dumps({"error": "Run scope and worker are required"})
    try:
        conn = await asyncpg.connect(_dsn(), command_timeout=5)
        try:
            # Changes to memstara_blackboard within this block commit together. An exception
            # leaving the block rolls them back.
            async with conn.transaction():
                await conn.execute("SET LOCAL lock_timeout = '2s'")
                row = await conn.fetchrow(
                    "SELECT status, task_type, claimed_by, evaluation FROM memstara_blackboard "
                    "WHERE task_id=$1 AND run_tag=$2 FOR UPDATE",
                    task_id,
                    scope,
                )
                if not row or row["status"] != "in_progress" or row["task_type"] != "data":
                    return json.dumps({"ok": False, "reason": "No unfinished data handoff owned by this run"})
                if row["claimed_by"] != worker:
                    return json.dumps({"error": "Worker does not own this task"})
                from memstara.interpretation_fanout import metadata

                evaluation = metadata(row["evaluation"])
                count = evaluation.get("data_handoff_recovery_count", 0)
                if count >= 5:
                    return json.dumps({"ok": False, "reason": "Data handoff recovery limit reached"})
                evaluation["data_handoff_recovery_count"] = count + 1
                await conn.execute(
                    "UPDATE memstara_blackboard SET status='ready', claimed_by='', claimed_at=NULL, "
                    "evaluation=$2::jsonb WHERE task_id=$1",
                    task_id,
                    json.dumps(evaluation),
                )
                return json.dumps({"ok": True, "status": "ready", "task_id": task_id})
        finally:
            await conn.close()
    except Exception as exc:
        return _err(exc)


# When tracing stored results from submit_result(), check memstara_blackboard, memstara_results.
# For a worked input to submit_result(), see test_real_tool_pair_and_replay in
# ../../../tests/test_paired_ml.py.
@mcp.tool()
# Follow the stage branches below to see which inputs are validated, which fields are persisted
# and when the next worker becomes eligible.
async def submit_result(
    task_id: int,
    subset_path: str = "",
    columns_used: list[str] | None = None,
    columns_missing: list[str] | None = None,
    auc: float | None = None,
    feature_importance: str = "",
    model: str = "",
    interpretation: str = "",
    error: str = "",
    *,
    worker: str,
    data_plan: dict | None = None,
    limitations: str = "",
    execution_failed: bool = False,
    extract_saved_columns: bool = False,
) -> str:
    """Save a successful result. Put scientific caveats in limitations, not error.

    With extract_saved_columns=true, extract the owned data task directly and
    advance it to ML. Supply task_id, worker and any requested data_plan.

    error reports a technical inability to execute, never uncertain findings,
    changing SHAP directions, small samples, absent reference scales or low AUC.
    A genuine terminal failure requires execution_failed=true and no result text.
    """
    # A natural-language absence marker is not a failure report. Require the
    # caller to disambiguate without mutating the task or silently succeeding.
    if error and error.strip().casefold().rstrip(".") in {"", "none", "null", "n/a", "no error", "no errors"}:
        return json.dumps(
            {
                "error": "Ambiguous error field; task state was not changed.",
                "code": "ambiguous_error_field",
            }
        )
    if error and (not execution_failed or interpretation.strip() or limitations.strip()):
        return json.dumps(
            {
                "error": "Failure was not confirmed; task state was not changed.",
                "code": "failure_confirmation_required",
            }
        )
    if execution_failed and not error:
        return json.dumps({"error": "A confirmed technical failure requires an actual error description."})
    if isinstance(columns_used, str) or isinstance(columns_missing, str):
        return json.dumps(
            {
                "error": "columns_used and columns_missing must be lists, not strings",
            }
        )
    # `''` is the sentinel the UPDATE below reads as "this stage did not produce
    # this field" (the `$3 <> ''` cases). `None` means omitted; an empty list is a
    # real answer — it records that nothing was missing.
    used_json = json.dumps([str(c).strip() for c in columns_used if str(c).strip()]) if columns_used is not None else ""
    missing_json = (
        json.dumps([str(c).strip() for c in columns_missing if str(c).strip()]) if columns_missing is not None else ""
    )

    try:
        conn = await asyncpg.connect(_dsn())
        try:
            # Changes to memstara_blackboard and memstara_results within this block commit
            # together. An exception leaving the block rolls them back.
            async with conn.transaction():
                from memstara.interpretation_fanout import metadata, aggregate, expand

                scope = _pipeline_run()
                if (
                    scope
                    and await conn.fetchval("SELECT run_tag FROM memstara_blackboard WHERE task_id=$1", task_id)
                    != scope
                ):
                    return json.dumps({"error": "Task belongs to another pipeline run"})
                before = await conn.fetchval("SELECT evaluation FROM memstara_blackboard WHERE task_id=$1", task_id)
                branch = metadata(before).get("interpretation_branch")
                if branch:
                    await conn.execute("SELECT pg_advisory_xact_lock(72331, $1::integer)", branch["source_task_id"])
                cur = await conn.fetchrow(
                    "SELECT task_type, status, claimed_by, subset_path, evaluation, y_column, "
                    "perspective, hypothesis, columns, task_id, trial, run_tag, question_id FROM memstara_blackboard "
                    "WHERE task_id = $1 FOR UPDATE",
                    task_id,
                )
                if cur is None:
                    return json.dumps({"error": f"no task {task_id}"})
                if extract_saved_columns:
                    if error or not worker or subset_path or columns_used is not None or columns_missing is not None:
                        return json.dumps({"error": "Saved-column extraction requires a worker and no supplied result"})
                    if cur["task_type"] != "data":
                        receipt = metadata(cur["evaluation"]).get("data_extraction")
                        if receipt == {"worker": worker} and cur["task_type"] in ("ml", "interpret"):
                            return json.dumps({"ok": True, "task_id": task_id, "data_already_submitted": True})
                        return json.dumps({"error": "Expected a data task"})
                    if cur["claimed_by"] != worker:
                        return json.dumps({"error": "Only the assigned data worker may extract this task"})
                # Only Data publishes a subset. Later stages identify the task,
                # never rewrite its path (including accidental LLM transcription).
                if cur["task_type"] != "data":
                    subset_path = ""
                if branch and (worker != branch["worker"] or worker != cur["claimed_by"]):
                    return json.dumps({"error": "Only the assigned interpreter may submit this branch."})
                # Blocks writing a result to a task that was never claimed.
                if cur["status"] != "in_progress":
                    return json.dumps(
                        {"error": f"task {task_id} is '{cur['status']}', not in_progress — claim it first"}
                    )
                # And blocks writing it onto work somebody else is now holding, which
                # the status check above cannot do on its own — a task reclaimed after
                # a stall and taken by a second worker is in_progress again, and looks
                # from here exactly like the task the first worker still thinks is its
                # own. Comparing the holder is the only thing that tells those apart.
                #
                # **The guard is exactly as strong as the identities it is given.**
                # Both sides empty and this is a no-op, which is what keeps every
                # existing caller working — but it is a no-op, not a weaker check, and
                # a stage that does not name itself has no ownership protection at all.
                if cur["claimed_by"] and worker and cur["claimed_by"] != worker:
                    return json.dumps(
                        {
                            "error": f"task {task_id} is held by '{cur['claimed_by']}', not '{worker}' "
                            f"— it was reclaimed and taken by somebody else while you worked. "
                            f"Do not resubmit; claim a new task."
                        }
                    )

                if error:
                    if not worker or worker != cur["claimed_by"]:
                        return json.dumps({"error": "Reporting failure requires the current worker identity"})
                    await conn.execute(
                        "UPDATE memstara_blackboard SET status='failed', error=$2, claimed_by='', "
                        "claimed_at=NULL, updated_at=now() WHERE task_id=$1",
                        task_id,
                        error[:2000],
                    )
                    if branch:
                        await aggregate(conn, branch["source_task_id"])
                    return json.dumps(
                        {
                            "ok": True,
                            "task_id": task_id,
                            "status": "failed",
                            "task_type": cur["task_type"],
                            "reason": error[:2000],
                        }
                    )

                from memstara.evaluation import active_plan
                from memstara.pipeline.question_contract import enabled, validate_saved, hypothesis_text

                plan = active_plan()
                if enabled(plan):
                    try:
                        payload = cur["evaluation"] or {}
                        if isinstance(payload, str):
                            payload = json.loads(payload)
                        if payload.get("exploration_id"):
                            from memstara.pipeline.concept_feature_matching import verify_task
                            await verify_task(conn, cur, payload, plan, branch["source_task_id"] if branch else task_id)
                        else:
                            contract = validate_saved(payload.get("question_contract"), cur["perspective"], plan)
                            if cur["y_column"] != contract["target"] or cur["hypothesis"] != hypothesis_text(contract):
                                raise ValueError("Task no longer matches its fixed-target question")
                    except (ValueError, TypeError, KeyError) as exc:
                        return json.dumps({"error": f"Question contract rejected: {exc}"})

                stage = cur["task_type"]  # the stage this task is at now
                if (plan or {}).get("feature_selection_policy"):
                    # Only verified extraction/model artifacts can update these fields.
                    used_json = missing_json = ""
                if extract_saved_columns:
                    from memstara.mcp_servers.data import slice_columns

                    columns = cur["columns"]
                    if isinstance(columns, str):
                        columns = json.loads(columns)
                    # Data agent submission: the server extracts the predictor columns saved on the task.
                    extracted = json.loads(await asyncio.to_thread(
                        slice_columns, columns, cur["y_column"], f"board_{task_id}"
                    ))
                    if "error" in extracted:
                        return json.dumps({"error": extracted["error"], "task_id": task_id})
                    subset_path = extracted["path"]
                    used_json = json.dumps(extracted["columns_used"])
                    missing_json = json.dumps(extracted["columns_missing"])
                if stage == "data" and plan is not None and plan.get("comparison_policy"):
                    from memstara.comparisons import write_context

                    try:
                        from pathlib import Path
                        import shutil
                        from memstara.paths import DEFAULT_OUTPUT_DIR

                        source = Path(subset_path).resolve()
                        root = Path(os.environ.get("MEMSTARA_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR).resolve()
                        source.relative_to(root)
                        destination = source.with_name(f"task_{task_id}_{source.name}")
                        if source != destination:
                            shutil.copyfile(source, destination)
                        subset_path = str(destination)
                        from memstara.data_allocation import prepare as prepare_allocation

                        allocation = prepare_allocation(data_plan, dict(cur), plan, subset_path)
                        write_context(subset_path, dict(cur), plan, data_allocation=allocation)
                        if allocation:
                            previous = cur["evaluation"] or {}
                            if isinstance(previous, str):
                                previous = json.loads(previous)
                            await conn.execute(
                                "UPDATE memstara_blackboard SET evaluation=$2::jsonb WHERE task_id=$1",
                                task_id,
                                json.dumps({**previous, "data_allocation": allocation}),
                            )
                        if plan.get("feature_selection_policy"):
                            original = cur["columns"]
                            if isinstance(original, str):
                                original = json.loads(original)
                            used_json = json.dumps(original + [cur["y_column"]])
                            missing_json = "[]"
                    except (ValueError, OSError) as exc:
                        return json.dumps({"error": f"Comparison inputs rejected: {exc}"})
                # Interpretation agent submission: validate its write-up and record the evidence it used.
                if stage == "interpret" and not interpretation.strip():
                    return json.dumps({"error": "Interpretation must contain a nonempty evidence-based write-up"})
                if stage == "interpret":
                    # Store actual interpreter identity with the final result, so the
                    # report can distinguish skill-dependent perspectives across trials.
                    from pathlib import Path

                    previous = cur["evaluation"] or {}
                    if isinstance(previous, str):
                        previous = json.loads(previous)
                    # Preserve separately submitted caveats as metadata, never
                    # splice program-authored headings into the agent's output.
                    previous = {**previous, "interpretation_limitations": limitations}
                    identity = cur["claimed_by"] or worker
                    config_path = os.environ.get("MEMSTARA_RUN_CONFIG")
                    config = json.loads(Path(config_path).read_text()) if config_path else {}
                    books = task_books(config, cur["trial"]).get("interpreter") or [""]
                    suffix = identity.rsplit("#", 1)[-1]
                    slot = int(suffix) - 1 if "#" in identity and suffix.isdigit() else 0
                    skill = books[slot] if slot < len(books) else books[0]
                    from memstara.specialist_xai import handoff, record_io

                    from memstara.path_reporting import handoff as path_handoff, audit as audit_path
                    path_input = path_handoff(config, {**dict(cur), "evaluation": previous})
                    if path_input is not None:
                        previous["path_disclosure"] = {"input": path_input, "audit": audit_path(path_input, interpretation)}
                    evidence = handoff(config, {**dict(cur), "evaluation": previous}, identity)
                    if evidence:
                        receipt = record_io(config, dict(cur), identity, evidence, interpretation=interpretation)
                        previous = {**previous, "specialist_interpretation": receipt}
                    await conn.execute(
                        "UPDATE memstara_blackboard SET evaluation=$2::jsonb WHERE task_id=$1",
                        task_id,
                        json.dumps({**previous, "interpreter": {"worker": identity, "skill": skill}}),
                    )
                if stage == "ml":
                    from pathlib import Path
                    from memstara.paths import DEFAULT_OUTPUT_DIR

                    # ML agent submission: verify the measured result against the training artifact for this subset.
                    artifact = Path(cur["subset_path"]).resolve().with_suffix(".evaluation.json")
                    root = Path(os.environ.get("MEMSTARA_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR).resolve()
                    try:
                        artifact.relative_to(root)
                        measured = json.loads(artifact.read_text())
                    except (ValueError, OSError):
                        return json.dumps({"error": "Train the claimed subset before submitting its ML result"})
                    previous = cur["evaluation"]
                    if isinstance(previous, str):
                        previous = json.loads(previous)
                    import hashlib

                    if measured.get("y_column") != cur["y_column"]:
                        return json.dumps({"error": "The measured target differs from the claimed task"})
                    if previous and previous.get("config_hash") != measured.get("config_hash"):
                        return json.dumps({"error": "The measured artifact belongs to another run configuration"})
                    if (
                        measured["evaluation"]["dataset_sha256"]
                        != hashlib.sha256(Path(cur["subset_path"]).read_bytes()).hexdigest()
                    ):
                        return json.dumps({"error": "The subset changed after training; evaluate it again"})
                    if (previous or {}).get("data_allocation") != measured.get("data_allocation"):
                        return json.dumps({"error": "Measured Data allocation differs from the accepted plan"})
                    if measured.get("status") == "failed":
                        await conn.execute(
                            "UPDATE memstara_blackboard SET status='failed', error=$2, "
                            "evaluation=$3::jsonb, claimed_by='', claimed_at=NULL, updated_at=now() WHERE task_id=$1",
                            task_id,
                            measured["error"],
                            json.dumps({**(previous or {}), **measured}),
                        )
                        return json.dumps(
                            {
                                "ok": True,
                                "task_id": task_id,
                                "status": "failed",
                                "task_type": "ml",
                                "reason": measured["error"],
                            }
                        )
                    if (plan or {}).get("feature_selection_policy") or (previous or {}).get("exploration_id"):
                        from memstara.pipeline.feature_selection import validate_measured

                        try:
                            if previous.get("hybrid"):
                                from memstara.hybrid_evaluation import validate_receipt

                                fitted = validate_receipt(
                                    measured.get("features"),
                                    previous["hybrid"],
                                    previous["feature_selection"]["features"],
                                    measured.get("hybrid_selection"),
                                )
                            elif previous.get("exploration_id"):
                                original = cur["columns"]
                                expected = json.loads(original) if isinstance(original, str) else original
                                fitted = validate_measured(measured.get("features"), {"features": expected})
                            else:
                                fitted = validate_measured(measured.get("features"), previous["feature_selection"])
                        except (ValueError, KeyError) as exc:
                            return json.dumps({"error": str(exc)})
                        used_json = json.dumps(fitted + [cur["y_column"]])
                        missing_json = "[]"
                    auc, model = measured["auc"], measured["model"]
                    feature_importance = json.dumps(measured["feature_importance"])
                    await conn.execute(
                        "UPDATE memstara_blackboard SET evaluation=$2::jsonb WHERE task_id=$1",
                        task_id,
                        json.dumps({**(previous or {}), **measured}),
                    )
                if extract_saved_columns:
                    await conn.execute(
                        "UPDATE memstara_blackboard SET evaluation = COALESCE(evaluation, '{}'::jsonb) "
                        "|| jsonb_build_object('data_extraction', jsonb_build_object('worker', $2::text)) "
                        "WHERE task_id=$1",
                        task_id, worker,
                    )
                nxt = NEXT_STAGE.get(stage)  # the next stage (None = this was the last)
                new_status = "ready" if nxt else "done"  # waiting again if there is a next
                new_type = nxt or stage  # on the last stage the type stays

                if stage == "interpret":
                    # The task already holds measured ML results. A report may echo them
                    # as prose in optional tool arguments; never write those values back.
                    await conn.execute(
                        """
                        UPDATE memstara_blackboard
                        SET interpretation=$2, status=$3, task_type=$4,
                            claimed_at=NULL, claimed_by='', updated_at=now()
                        WHERE task_id=$1
                        """,
                        task_id, interpretation, new_status, new_type,
                    )
                else:
                    await conn.execute(
                        """
                        UPDATE memstara_blackboard SET
                            subset_path        = COALESCE(NULLIF($2, ''), subset_path),
                            columns_used       = CASE WHEN $3 <> '' THEN $3::jsonb ELSE columns_used END,
                            columns_missing    = CASE WHEN $4 <> '' THEN $4::jsonb ELSE columns_missing END,
                            auc                = COALESCE($5, auc),
                            feature_importance = CASE WHEN $6 <> '' THEN $6::jsonb ELSE feature_importance END,
                            -- $10 is last rather than beside $6 because appending a
                            -- parameter cannot renumber the nine that were already here.
                            model              = COALESCE(NULLIF($10, ''), model),
                            interpretation     = COALESCE(NULLIF($7, ''), interpretation),
                            status             = $8,
                            task_type          = $9,
                            claimed_at         = NULL,
                            -- Released with claimed_at. The task is either waiting for the
                            -- next stage or finished; either way the worker that just
                            -- submitted is no longer holding it, and a row that went back
                            -- to 'ready' still naming somebody would refuse that next
                            -- stage's own submission.
                            claimed_by         = '',
                            updated_at         = now()
                        WHERE task_id = $1
                        """,
                        task_id,
                        subset_path,
                        used_json,
                        missing_json,
                        auc,
                        feature_importance,
                        interpretation,
                        new_status,
                        new_type,
                        model,
                    )

                # The results table is separate on purpose: the board holds what is
                # still moving, this holds what was found. The copy happens **only at
                # this moment, when the last stage finishes** — which is why the
                # results table contains nothing but work that made it all the way
                # through. (Deleting the board row leaves this one standing: the
                # foreign key is ON DELETE SET NULL, so only task_id empties and the
                # content stays.)
                #
                #   The evidence columns travel with the conclusion on purpose. This
                #   copy used to carry nine columns — the hypothesis, the columns used,
                #   the outcome, the AUC and the write-up — which is what a report
                #   needs but not what a reader checking the work needs. Everything
                #   explaining *why* those columns (okf_concept_ids, match_trace) and
                #   *whether they earned their place* (feature_importance) stayed
                #   behind on a table designed to be cleared, so the record that
                #   outlived the run was exactly the part that could not be verified.
                if stage == "ml":
                    config_path = os.environ.get("MEMSTARA_RUN_CONFIG")
                    config = json.loads(Path(config_path).read_text()) if config_path else {}
                    await expand(conn, task_id, config, trial=cur["trial"])
                if new_status == "done" and branch:
                    await aggregate(conn, branch["source_task_id"])
                elif new_status == "done":
                    await conn.execute(
                        """
                        INSERT INTO memstara_results
                            (task_id, run_tag, trial, perspective, hypothesis,
                             columns, columns_used, columns_missing,
                             okf_concept_ids, match_trace, question_id,
                             y_column, auc, feature_importance, model, interpretation, evaluation, hypothesis_id)
                        SELECT task_id, run_tag, trial, perspective, hypothesis,
                               columns, columns_used, columns_missing,
                               okf_concept_ids, match_trace, question_id,
                               y_column, auc, feature_importance, model, interpretation, evaluation, hypothesis_id
                        FROM memstara_blackboard WHERE task_id = $1
                        """,
                        task_id,
                    )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)
    return json.dumps({"ok": True, "task_id": task_id, "status": new_status, "task_type": new_type})


@mcp.tool()
async def count_waiting(task_type: str = "", run_tag: str = "") -> str:
    """How many tasks are waiting, and how many are being worked on.

    Args:
        task_type: restrict to one stage; "" counts every stage.
        run_tag: restrict to one run; "" counts the whole board — including tasks left
            behind by runs that ended, which is almost never the number you want.

    Returns:
        JSON with counts per stage.
    """
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            rows = await conn.fetch(
                """
                SELECT task_type, status, count(*) AS n FROM memstara_blackboard
                WHERE ($1 = '' OR task_type = $1)
                  AND ($2 = '' OR run_tag = $2)
                GROUP BY task_type, status
                """,
                task_type,
                run_tag,
            )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)

    out: dict[str, dict[str, int]] = {}
    for r in rows:
        out.setdefault(r["task_type"], {})[r["status"]] = r["n"]
    return json.dumps(
        {
            "by_type": out,
            "ready": sum(v.get("ready", 0) for v in out.values()),
            "in_progress": sum(v.get("in_progress", 0) for v in out.values()),
        }
    )


@mcp.tool()
async def attach_match_trace(task_id: int, match_trace: str) -> str:
    """Record what the matcher was asked and what it offered back, for one task.

    The driver program calls this, not an agent. The matcher runs as a tool inside the
    hypothesis agent's turn, so every call it made is already in that run's trace with
    its arguments and its full result; the driver lifts them from there and files them
    against the task the agent created in the same turn.

    The two alternatives were both worse. Passing this through ``create_task`` would
    ask the agent to hand-copy hundreds of candidate rows into a tool argument with
    nothing to check the copy against — another place for it to invent things. Letting
    the matcher write here itself would give it board access, and the matcher is
    deliberately ignorant of the board so it can be reused by a pipeline that has none.

    Args:
        task_id: which task the trace belongs to.
        match_trace: JSON array of calls, each ``{"tool", "arguments", "result"}``.
            An empty array is accepted and means the agent matched nothing.

    Returns:
        ``{"ok": true, "task_id": N, "calls": M}``, or ``{"error": ...}`` if the JSON
        does not parse or no such task exists.
    """
    try:
        parsed = json.loads(match_trace or "[]")
    except json.JSONDecodeError as e:
        return json.dumps({"error": f"match_trace is not valid JSON: {e}"})
    if not isinstance(parsed, list):
        return json.dumps({"error": "match_trace must be a JSON array"})

    try:
        conn = await asyncpg.connect(_dsn())
        try:
            # Written straight over rather than appended to: the driver harvests the
            # whole run at once, so a second call for the same task is a re-harvest of
            # the same calls, not new ones. Appending would double them.
            updated = await conn.fetchval(
                """
                UPDATE memstara_blackboard
                SET match_trace = $2::jsonb, updated_at = now()
                WHERE task_id = $1
                RETURNING task_id
                """,
                task_id,
                json.dumps(parsed, ensure_ascii=False),
            )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)

    if updated is None:
        return json.dumps({"error": f"no task {task_id}"})
    return json.dumps({"ok": True, "task_id": task_id, "calls": len(parsed)})


# For a worked input to read_board(), see test_board_read_preserves_final_validation_candidate in
# ../../../tests/integration/test_postgres.py.
@mcp.tool()
async def read_board(
    run_tag: str = "",
    state_only: bool = False,
    trial_start: int | None = None,
    trial_end: int | None = None,
    feedback_before_trial: int | None = None,
) -> str:
    """Every task of a run, finished or not. The reporting stage uses this.

    Args:
        run_tag: which run; "" reads the whole board.
        trial_start: inclusive trial bound for current-loop scheduling.
        trial_end: exclusive trial bound for current-loop scheduling.
        feedback_before_trial: return only the latest 12 terminal tasks before this
            trial, matching the iterative-discovery feedback contract.

    Returns:
        JSON list of tasks with what each stage left on them, including the ones that
        did not finish and why.
    """
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    try:
        conn = await asyncpg.connect(_dsn(), timeout=10, command_timeout=20)
        try:
            if feedback_before_trial is not None:
                # Project only fields consumed by iteration_learning.summarize.
                # Select the same last 12 tasks in SQL, not after transporting all history.
                rows = await conn.fetch(
                    """SELECT task_id, run_tag, trial, status, question_id, perspective,
                              hypothesis, columns, columns_used, auc, feature_importance,
                              left(interpretation, 6000) AS interpretation, left(error, 1000) AS error,
                              jsonb_build_object(
                                  'question_contract', evaluation->'question_contract',
                                  'comparison', evaluation->'comparison',
                                  'explanation', COALESCE(evaluation->'explanation', '{}'::jsonb),
                                  'data_quality', COALESCE(evaluation->'data_quality', '{}'::jsonb)
                              ) AS evaluation
                       FROM memstara_blackboard
                       WHERE ($1 = '' OR run_tag = $1) AND status IN ('done', 'failed')
                         AND trial >= 0 AND trial < $2
                       ORDER BY trial DESC, task_id DESC LIMIT 12""",
                    run_tag,
                    feedback_before_trial,
                )
            elif state_only:
                # Driver scheduling must not resend all historical match traces,
                # fitted-model evidence and narratives on every one-second poll.
                rows = await conn.fetch(
                    """SELECT task_id, run_tag, trial, status, task_type, claimed_by,
                              question_id, attempts, error, auc, model,
                              jsonb_build_object('interpretation_branch',
                                  evaluation->'interpretation_branch') AS evaluation
                       FROM memstara_blackboard WHERE ($1 = '' OR run_tag = $1)
                         AND ($2::integer IS NULL OR trial >= $2)
                         AND ($3::integer IS NULL OR trial < $3)
                       ORDER BY trial, task_id""",
                    run_tag,
                    trial_start,
                    trial_end,
                )
            else:
                rows = await conn.fetch(
                    f"""SELECT {BOARD_DETAIL_COLUMNS} FROM memstara_blackboard
                        WHERE ($1 = '' OR run_tag = $1)
                          AND ($2::integer IS NULL OR trial >= $2)
                          AND ($3::integer IS NULL OR trial < $3)
                        ORDER BY trial, task_id""",
                    run_tag,
                    trial_start,
                    trial_end,
                )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": "Board storage read unavailable", "error_type": type(e).__name__})

    tasks = [decode_board_row(row) for row in rows]
    return json.dumps({"count": len(tasks), "tasks": tasks}, ensure_ascii=False, default=str)


@mcp.tool()
def get_feature_evidence(reference: str, feature: str | None = None) -> str:
    """Read the selected feature-to-concept mappings for a report's feature_evidence_reference.

    Omit feature for all selected predictors. Each concept carries its recorded source and citations.
    Match similarity compares a concept to a column. A predicted edge's scores describe the
    cited relationship. An empty citation list means no path citation was recorded.
    """
    from pathlib import Path
    from memstara.feature_evidence import lookup

    try:
        config = os.environ.get("MEMSTARA_RUN_CONFIG")
        if not config:
            raise ValueError("No active execution")
        data = lookup(Path(config).resolve().parent, _pipeline_run(), reference, feature)
        return json.dumps(data, ensure_ascii=False)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return json.dumps({"error": str(exc) if isinstance(exc, ValueError) else "Feature evidence unavailable"})


# For a worked input to read_results(), see test_receipt_omits_dataset_columns_and_handoff_is_idempotent in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
@mcp.tool()
async def read_results(
    run_tag: str = "", include_match_trace: bool = False, trial_start: int | None = None, trial_end: int | None = None
) -> str:
    """Every finished result of a run. The reporting stage reads this."""
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    try:
        conn = await asyncpg.connect(_dsn(), timeout=10, command_timeout=20)
        try:
            rows = await conn.fetch(
                """
                SELECT result_id, task_id, run_tag, trial, perspective, hypothesis,
                       columns, columns_used, columns_missing,
                       okf_concept_ids, question_id,
                       CASE WHEN $4 THEN match_trace ELSE '[]'::jsonb END AS match_trace,
                       jsonb_array_length(COALESCE(match_trace, '[]'::jsonb)) AS match_trace_calls,
                       y_column, auc, feature_importance, model, interpretation, created_at, evaluation, hypothesis_id
                FROM memstara_results
                WHERE ($1 = '' OR run_tag = $1)
                  AND ($2::integer IS NULL OR trial >= $2)
                  AND ($3::integer IS NULL OR trial < $3)
                ORDER BY trial, result_id
                """,
                run_tag,
                trial_start,
                trial_end,
                include_match_trace,
            )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": "Result storage read unavailable", "error_type": type(e).__name__})

    out = []
    for r in rows:
        d = dict(r)
        for k in (
            "columns",
            "columns_used",
            "columns_missing",
            "okf_concept_ids",
            "match_trace",
            "feature_importance",
            "evaluation",
        ):
            d[k] = json.loads(d[k]) if d[k] else ([] if k != "feature_importance" else {})
        # Summarised rather than dropped: a caller that cannot see the field at all has
        # no way to learn the record is there to ask for.
        d.setdefault("match_trace_calls", len(d["match_trace"]))
        if not include_match_trace:
            del d["match_trace"]
        out.append(d)
    return json.dumps({"count": len(out), "results": out}, ensure_ascii=False, default=str)


#: How a proposed question is reduced to a duplicate-detection key. Case and repeated
#: whitespace are the two ways the same question comes back looking different; nothing
#: cleverer is attempted, because a near-miss that gets through is a wasted trial while a
#: false collision silently loses a question nobody can see was lost.
def _question_key(text: str) -> str:
    key = " ".join(text.lower().split())
    canonical = re.fullmatch(r"do (.+) predict ([^?]+)\?", key)
    if canonical:
        concepts = sorted(c.strip() for c in canonical.group(1).split(";"))
        return "do " + "; ".join(concepts) + " predict " + canonical.group(2) + "?"
    return key


_NEAR_DUPLICATE_RATIO = 0.75


def _near_duplicate(
    text: str,
    tags: list[str],
    banked: list[tuple[int, str, list[str]]],
) -> tuple[int, float] | None:
    """Which banked question this one rewords, and how closely. None if it is new.

    Two guards, and both must fire. **The tag sets have to match exactly first.** A
    question grounded in different corpus branches is a different question however
    similar the sentence, and collapsing those would quietly cost the bank a branch
    nobody can see was lost. Only within one branch is the wording compared.

    ``difflib`` rather than an embedding on purpose. The matcher's embeddings are built
    for column names, not for English questions, and borrowing them here would make the
    bank depend on a cache built for something else.
    """
    key = _question_key(text)
    want = set(tags)
    for qid, other_text, other_tags in banked:
        if set(other_tags) != want:
            continue
        ratio = difflib.SequenceMatcher(None, key, _question_key(other_text)).ratio()
        if ratio >= _NEAR_DUPLICATE_RATIO:
            return qid, ratio
    return None


# For a worked input to read_question_catalog(), see
# test_primary_catalog_fails_closed_for_legacy_runs in ../../../tests/test_scientific_policy.py.
@mcp.tool()
async def read_question_catalog(limit: int = 200) -> str:
    """Duplicate avoidance for primary generation: current-run knowledge text only.

    No performance, importance, prior rationale or historical mixed-policy questions
    are exposed. Missing policy fails closed rather than reading the legacy bank.
    """
    from memstara.evaluation import active_plan

    plan = active_plan() or {}
    from memstara.pipeline.experiment_policy import enabled as independent_replicates

    if independent_replicates(plan):
        # This tool has no trusted replicate argument. Do not expose other
        # replicates' questions; propose_questions checks local duplicates in DB.
        return json.dumps(
            {
                "duplicate_scope": "current_replicate",
                "questions": [],
                "duplicate_check": "on_submission",
            }
        )
    if plan.get("hypothesis_policy", {}).get("version") not in ("knowledge_only_v1", "iterative_discovery_v1"):
        return json.dumps({"error": "A new knowledge-only run is required", "questions": []})
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            rows = await conn.fetch(
                "SELECT question_id, text, okf_tags, origin_wave FROM memstara_questions "
                "WHERE status <> 'cleared' AND origin_run=$1 ORDER BY question_id DESC LIMIT $2",
                plan["run_tag"],
                max(1, min(200, int(limit))),
            )
        finally:
            await conn.close()
        from memstara.pipeline.combination_questions import enabled as independent_questions

        return json.dumps(
            {
                "duplicate_scope": "current_loop" if independent_questions(plan) else "run",
                "questions": [
                    {
                        "question_id": row["question_id"],
                        **({"origin_wave": row.get("origin_wave")} if independent_questions(plan) else {}),
                        "text": row["text"],
                        "okf_tags": json.loads(row["okf_tags"])
                        if isinstance(row["okf_tags"], str)
                        else row["okf_tags"],
                    }
                    for row in rows
                ],
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        return _err(exc)


# For a worked input to read_questions(), see
# test_clear_preserves_evidence_and_releases_duplicate_memory in
# ../../../tests/integration/test_question_memory_postgres.py.
@mcp.tool()
async def read_questions(
    status: str = "open", limit: int = 200, origin_run: str = "", origin_wave: int | None = None
) -> str:
    """What this project has already thought to ask. Read this before proposing more.

    The question bank spans runs. That is the point of reading it: without it every run
    starts from nothing and re-proposes the questions the last run already worked
    through, which looks like progress and is not.

    Args:
        status: "open" for questions still worth using, "exhausted" for ones retired,
            or "" for both. Cleared memory is excluded; historical evidence keeps its question IDs.
        limit: how many to return, newest first. The default is high enough to be the
            whole open bank in practice — a caller that sees only the newest slice
            proposes against a partial memory and re-asks what fell off the end, which
            is the failure this tool exists to prevent. ``record_question_outcomes``
            retires used-up questions, so the open list does not grow without bound.

    Returns:
        JSON list. Each entry carries the question ``text``, the ``okf_tags`` it was
        grounded in, the ``rationale`` for asking it, and how it has done so far —
        ``times_used`` and ``best_auc``. The last two are empty until a question has
        been through a wave. ``claimed_run`` and ``claimed_by`` say whether some run is
        working it right now; both empty means nobody is.

        **A claimed question is still listed here.** This tool answers "what has this
        project thought to ask", which does not stop being true while somebody is asking
        it. Hiding claimed rows would make the bank look emptier than it is to the
        curator, which is exactly how it would propose a duplicate of the question
        another worker has in hand.
    """
    scope = _pipeline_run()
    if scope and origin_run and origin_run != scope:
        return json.dumps({"error": "This tool is scoped to its pipeline run"})
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            rows = await conn.fetch(
                """
                SELECT question_id, question_contract, text, okf_tags, rationale, origin_run, origin_wave,
                       times_used, best_auc, status, created_at, writer,
                       -- Shown for the same reason claimed_by is shown on the board: a
                       -- claim nobody can see is a claim nobody trusts, and "who is
                       -- working this" is the question worth asking the moment there are
                       -- two hypothesis workers. Plain TEXT, so no unpacking below.
                       claimed_run, claimed_by
                FROM memstara_questions
                WHERE status <> 'cleared' AND ($1 = '' OR status = $1) AND ($3 = '' OR origin_run = $3)
                  AND ($4::integer IS NULL OR origin_wave = $4)
                ORDER BY question_id DESC
                LIMIT $2
                """,
                status,
                max(1, int(limit)),
                scope or origin_run,
                origin_wave,
            )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)

    out = []
    for r in rows:
        d = dict(r)
        if isinstance(d.get("question_contract"), str):
            d["question_contract"] = json.loads(d["question_contract"])
        d["okf_tags"] = json.loads(d["okf_tags"]) if d["okf_tags"] else []
        out.append(d)
    return json.dumps({"count": len(out), "questions": out}, ensure_ascii=False, default=str)


# For a worked input to claim_question(), see
# test_clear_preserves_evidence_and_releases_duplicate_memory in
# ../../../tests/integration/test_question_memory_postgres.py.
@mcp.tool()
async def claim_question(run_tag: str = "", worker: str = "", stale_after: int = 600, question_id: int = 0) -> str:
    """Take one open question out of the bank, so no other agent sets out from it.

    The hypothesis stage's equivalent of ``claim_task``. The other three stages take work
    off the board; this stage **creates** the work, and what it needs to not collide over
    is the question it starts from. With two hypothesis agents seeding one wave, both
    would otherwise reach for the newest question in the bank and the wave would spend
    twice to investigate one thing.

    Args:
        run_tag: the run you are working. It is recorded as the holder, because the
            driver gives a whole run's questions back at once when its wave has finished
            seeding.
        worker: who you are — the name you were given in your instructions. Recorded
            beside the run so a person reading the bank can see which of that run's
            workers took which question.
        stale_after: seconds a claim may stand before it is treated as abandoned and the
            question may be taken again. This is what keeps a run that died mid-wave from
            removing its questions from the bank for good.

    Returns:
        JSON with ``question_id``, the question ``text``, and the ``okf_tags`` it is
        grounded in — pass the id and the text on to ``create_task``. When the bank has
        nothing open left it returns ``{"question_id": null}``: there is nothing to ask,
        so stop. Do not invent a question, and do not re-use one you were not handed.
    """
    from memstara.evaluation import active_plan

    plan = active_plan() or {}
    primary = plan.get("hypothesis_policy", {}).get("version") in ("knowledge_only_v1", "iterative_discovery_v1")
    scope = plan.get("run_tag", "") if primary else _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            # The same statement shape as claim_task, for the same reason: FOR UPDATE
            # SKIP LOCKED makes a second claimer step over the row the first one picked
            # rather than queue behind it and take the very same one.
            #
            # ORDER BY question_id DESC is read_questions' own order, and it matters here
            # rather than being a detail — the curator's freshly grounded questions are
            # the highest ids, so this hands out the new ones before falling back on the
            # bank's older stock. Claiming ascending would spend a wave re-asking the
            # oldest questions in the project while the ones just proposed sat untouched.
            #
            # The staleness arm of the WHERE is the crash path. release_questions() is
            # the normal ending and the driver calls it when a wave finishes seeding; a
            # run that dies in between would otherwise hold its questions for ever, and
            # this table has no run_tag to scope a cleanup by, so nothing else would ever
            # find them.
            # Changes to memstara_questions within this block commit together. An exception
            # leaving the block rolls them back.
            async with conn.transaction():
                row = await conn.fetchrow(
                    """
                    UPDATE memstara_questions SET
                        claimed_run = $1,
                        claimed_by  = $2,
                        claimed_at  = now()
                    WHERE question_id = (
                        SELECT question_id FROM memstara_questions
                        WHERE status = 'open' AND ($4 = 0 OR question_id = $4)
                          AND ($5 = '' OR origin_run = $5)
                          AND (claimed_at IS NULL
                               OR ($4 <> 0 AND claimed_run = $1 AND claimed_by = $2)
                               OR claimed_at < now() - make_interval(secs => $3))
                        ORDER BY question_id DESC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    RETURNING question_id, text, okf_tags, claimed_run, claimed_by, question_contract
                    """,
                    run_tag,
                    worker,
                    max(0, int(stale_after)),
                    question_id,
                    scope,
                )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)

    # None means the bank is empty of open, unclaimed questions. A normal state, not an
    # error — same contract as claim_task's null task_id, and the agent stops here.
    if row is None:
        return json.dumps({"question_id": None})

    out: dict[str, Any] = dict(row)
    out["okf_tags"] = json.loads(out["okf_tags"]) if out["okf_tags"] else []
    from memstara.evaluation import active_plan
    from memstara.pipeline.question_contract import enabled, validate_saved, hypothesis_text

    plan = active_plan() or {}
    if enabled(plan):
        contract = out.get("question_contract")
        if isinstance(contract, str):
            contract = json.loads(contract)
        try:
            contract = validate_saved(contract, out["text"], plan)
        except ValueError as exc:
            return json.dumps({"error": str(exc), "question_id": None})
        out["required_hypothesis"] = hypothesis_text(contract)
        # The mapping turn receives concepts/target, never a stored rationale.
        out["question_contract"] = {k: v for k, v in contract.items() if k != "rationale"}
    else:
        out.pop("question_contract", None)
    return json.dumps(out, ensure_ascii=False, default=str)


# For a worked input to propose_questions(), see test_array_tool_input_and_legacy_json_both_work
# in ../../../tests/test_iteration_recovery.py.
@mcp.tool()
async def propose_questions(
    questions: list[QuestionProposal] | str, origin_run: str = "", origin_wave: int = 0, writer: str = ""
) -> str:
    """Add questions to the bank. Duplicates are dropped, not rejected.

    Each question needs ``okf_tags``: which branches of the knowledge source it is
    grounded in. This is enforced rather than encouraged. A question no corpus branch
    can answer still gets answered by the hypothesis agent — with citations it had to
    invent, because being unable to find support is not an outcome the stage has. The
    tag requirement is where that becomes impossible instead of merely discouraged.

    Args:
        questions: Array of objects (a JSON-encoded array is also accepted).
            This required outer argument contains every proposal. Put rationale,
            predictor_concepts, proposed_mapping, source_ids, okf_tags and (for
            source-first OKF questions) concept_origins inside
            each proposal, not at the top level of the tool arguments. Keep
            rationale concise and complete the entire array before commentary.
            Supply predictor_concepts (concrete phenotype/measurement names),
            source_ids (exact document IDs from the permitted OKF reader), okf_tags (array of corpus tags), and rationale.
            Under okf_source_first_v1, concept_origins is required inside EACH question:
            one object per predictor_concept, in the same order, with concept,
            packet_id, source_id and evidence_quote copied from okf_browse.
            Do not put origins beside the outer questions array or inside rationale.
            No Knowledge questions omit concept_origins and use no OKF sources.
            Omit text and target:
            the server binds both to the fixed run outcome. For follow-up questions,
            also supply parent_task_ids from the provided feedback and learning_goal
            explaining what the new experiment tests. Never use graph edge types as
            predictor concepts. Check available tags with okf_list_domains.
        origin_run: which run proposed these. The driver fills this in.
        origin_wave: which wave within that run.

    Returns:
        ``{"added": [...], "duplicates": [...], "skipped": [...], "rejected": [...]}``.
        ``duplicates`` are word-for-word repeats. ``skipped`` are questions on the same
        tags whose wording is a reword of one already banked; each carries
        ``duplicate_of`` and ``similarity`` so the caller can see *which* question it
        collided with and go somewhere else instead of guessing. Neither is an error —
        both mean the generator converged on something already known, which is worth
        seeing. ``rejected`` is questions dropped for having no tags, with the reason.
    """
    scope = _pipeline_run()
    if scope:
        if origin_run and origin_run != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        origin_run = scope
    try:
        parsed = json.loads(questions or "[]") if isinstance(questions, str) else questions
    except json.JSONDecodeError as e:
        return json.dumps({"error": f"questions is not valid JSON: {e}"})
    if not isinstance(parsed, list):
        return json.dumps({"error": "questions must be a JSON array"})

    from memstara.evaluation import active_plan
    from memstara.pipeline.question_contract import enabled, make_contract
    from memstara.pipeline.question_repair import preflight_mapping, save_feedback

    from memstara.pipeline.feature_selection import scoped

    try:
        plan = scoped(active_plan() or {}, int(origin_wave))
    except ValueError as exc:
        return json.dumps({"error": str(exc)})
    from memstara.pipeline.combination_questions import enabled as independent_questions

    from memstara.pipeline.stage_contracts import hypothesis_mode

    if hypothesis_mode(plan, origin_wave) == "matcher_no_feedback":
        from memstara.pipeline.hypothesis_storage import register_proposals

        if not parsed:
            return json.dumps({"registered": [], "rejected": [{"reason": "Submit one or more proposals"}]})
        try:
            conn = await asyncpg.connect(_dsn())
            try:
                registration = await register_proposals(conn, plan, origin_wave, writer, parsed)
            finally:
                await conn.close()
        except ValueError as exc:
            return json.dumps({"error": str(exc)})
        except Exception:
            return json.dumps({"error": "Concept registration unavailable; retry the same submission"})
        return json.dumps(registration, ensure_ascii=False)

    comparison_wave = int(origin_wave) if independent_questions(plan) else None
    if not parsed:
        response: dict[str, Any] = {
            "added": [],
            "duplicates": [],
            "skipped": [],
            "rejected": [
                {
                    "code": "empty_question_batch",
                    "why": "No candidate was submitted, so no scientific or mapping validation occurred.",
                }
            ],
        }
        save_feedback(plan, origin_wave, writer, response)
        return json.dumps(response, ensure_ascii=False)
    # Model/candidate work must finish BEFORE opening a database transaction.
    prepared = []
    preflight_rejected = []
    for item in parsed:
        if isinstance(item, dict) and enabled(plan):
            try:
                contract = make_contract({**item, "origin_wave": int(origin_wave)}, plan)
                failure = await preflight_mapping(contract, plan)
            except ValueError as exc:
                failure = {"code": "invalid_question_contract", "why": str(exc)}
            except Exception as exc:
                # A cache/service failure is not evidence that a concept is absent.
                failure = {
                    "code": "mapping_preflight_unavailable",
                    "why": type(exc).__name__,
                    "retryable": True,
                }
            if failure:
                preflight_rejected.append(failure)
                continue
        prepared.append(item)
    parsed = prepared
    if not parsed and preflight_rejected:
        response = {"added": [], "duplicates": [], "skipped": [], "rejected": preflight_rejected}
        save_feedback(plan, origin_wave, writer, response)
        return json.dumps(response, ensure_ascii=False)
    added: list[dict] = []
    duplicates: list[str] = []
    skipped: list[dict] = []
    rejected: list[dict] = preflight_rejected
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            # Changes to memstara_questions within this block commit together. An exception
            # leaving the block rolls them back.
            async with conn.transaction(isolation="read_committed"):
                # Serialise the read/compare/insert decision across every writer and
                # run. The transaction lock releases on failure or disconnect.
                # A finite wait must not recreate an unbounded DB queue.
                await conn.execute("SET LOCAL lock_timeout = '3s'")
                await conn.execute("SELECT pg_advisory_xact_lock(180947, 53)")
                # Retired questions are included on purpose. A reword of a question this
                # project has already worked through and set aside is the same wasted trial
                # as a reword of an open one.
                banked: list[tuple[int, str, list[str]]] = [
                    (r["question_id"], r["text"], json.loads(r["okf_tags"]) if r["okf_tags"] else [])
                    for r in await conn.fetch(
                        "SELECT question_id, text, okf_tags FROM memstara_questions "
                        "WHERE status <> 'cleared' AND ($1 = '' OR origin_run = $1) "
                        "AND ($2::int IS NULL OR origin_wave = $2)",
                        _pipeline_run(),
                        comparison_wave,
                    )
                ]
                for item in parsed:
                    if not isinstance(item, dict):
                        rejected.append({"item": str(item), "why": "not an object"})
                        continue
                    from memstara.evaluation import active_plan
                    from memstara.pipeline.question_contract import enabled, make_contract, question_text

                    plan = scoped(active_plan() or {}, int(origin_wave))
                    contract = {}
                    if enabled(plan):
                        try:
                            contract = make_contract({**item, "origin_wave": int(origin_wave)}, plan)
                        except ValueError as exc:
                            rejected.append({"why": str(exc)})
                            continue
                    text = question_text(contract) if contract else str(item.get("text", "")).strip()
                    raw_tags = item.get("okf_tags", [])
                    if not isinstance(raw_tags, list) or any(not isinstance(t, str) for t in raw_tags):
                        rejected.append({"text": text, "why": "okf_tags must be an array of strings"})
                        continue
                    tags = [t.strip() for t in raw_tags if t.strip()]
                    if not text:
                        rejected.append({"text": text, "why": "empty text"})
                        continue
                    from memstara.pipeline.ablation import enabled as ablation_enabled

                    baseline_only = bool(contract.get("hybrid")) and not contract["hybrid"]["augmentation_columns"]
                    if not tags and not (
                        ablation_enabled(plan) or contract.get("kind") == "random_feature_control" or baseline_only
                    ):
                        rejected.append(
                            {
                                "text": text,
                                "why": "no okf_tags — a question the corpus cannot answer forces "
                                "the hypothesis stage to invent its citations",
                            }
                        )
                        continue
                    # The literal check runs first so that "duplicates" keeps meaning what
                    # it always meant — word-for-word repeat — and does not quietly turn
                    # into a subset of the reword check below. The unique index is still the
                    # backstop; this is only what decides which bucket the caller is told.
                    key = _question_key(text)
                    if any(_question_key(t) == key for _, t, _ in banked):
                        duplicates.append(text)
                        continue
                    # Checked before the insert, not after: the unique index below is a
                    # string comparison and would let this one through.
                    near = _near_duplicate(text, tags, banked)
                    if (
                        near is not None
                        and not contract.get("parent_task_ids")
                        and contract.get("kind") != "random_feature_control"
                    ):
                        near_qid, ratio = near
                        skipped.append(
                            {
                                "text": text,
                                "duplicate_of": near_qid,
                                "similarity": round(ratio, 3),
                                "why": "same okf_tags and near-identical wording — this is a "
                                "reword of a banked question, not a new one. Ask about "
                                "a neighbouring mechanism instead.",
                            }
                        )
                        continue
                    # ON CONFLICT DO NOTHING returns no row, which is how a duplicate is
                    # told apart from an insert without a second query.
                    qid = await conn.fetchval(
                        """
                        INSERT INTO memstara_questions
                            (text, text_key, okf_tags, rationale, origin_run, origin_wave, writer, question_contract)
                        VALUES ($1, $2, $3::jsonb, $4, $5, $6, $7, $8::jsonb)
                        ON CONFLICT (text_key) DO NOTHING
                        RETURNING question_id
                        """,
                        text,
                        (f"{scope}::" if scope else "")
                        + (f"combination-wave-{comparison_wave}::" if comparison_wave is not None else "")
                        + _question_key(text),
                        json.dumps(tags, ensure_ascii=False),
                        str(item.get("rationale", "")).strip(),
                        origin_run,
                        int(origin_wave),
                        writer,
                        json.dumps(contract),
                    )
                    if qid is None:
                        duplicates.append(text)
                    else:
                        added.append({"question_id": qid, "text": text, "okf_tags": tags})
                        # So that two rewords of each other inside one batch cannot both
                        # land — neither is in the table yet when the other is checked.
                        banked.append((qid, text, tags))
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        # Preserve storage failure so the driver cannot treat it as an empty
        # but verified research space and skip to another paid combination.
        failure_response = json.loads(_err(e))
        save_feedback(plan, origin_wave, writer, failure_response)
        return json.dumps(failure_response)

    response = {"added": added, "duplicates": duplicates, "skipped": skipped, "rejected": rejected}
    save_feedback(plan, origin_wave, writer, response)
    return json.dumps(response, ensure_ascii=False)


# For a worked input to record_question_outcomes(), see
# test_clear_preserves_evidence_and_releases_duplicate_memory in
# ../../../tests/integration/test_question_memory_postgres.py.
@mcp.tool()
async def record_question_outcomes(run_tag: str, retire_after: int = 3) -> str:
    """Fold a finished run's scores back into the question bank, and retire used-up ones."""
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": "This tool is scoped to its pipeline run"})
        run_tag = scope
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            updated = await conn.fetch(
                """
                UPDATE memstara_questions q
                   SET times_used = s.n,
                       best_auc   = GREATEST(q.best_auc, s.mx),
                       status     = CASE WHEN $2 > 0 AND s.n >= $2
                                         THEN 'exhausted' ELSE q.status END
                  FROM (SELECT question_id, count(*) AS n, max(auc) AS mx
                          FROM memstara_results
                         WHERE question_id IS NOT NULL
                         GROUP BY question_id) s
                 WHERE q.question_id = s.question_id AND q.status <> 'cleared'
                   AND EXISTS (SELECT 1 FROM memstara_results r
                                WHERE r.question_id = q.question_id
                                  AND ($1 = '' OR r.run_tag = $1))
                RETURNING q.question_id, q.status
                """,
                run_tag,
                max(0, int(retire_after)),
            )
        finally:
            await conn.close()
    except Exception as e:  # noqa: BLE001
        return _err(e)
    retired = sum(1 for r in updated if r["status"] == "exhausted")
    return json.dumps({"ok": True, "questions_updated": len(updated), "questions_retired": retired})


if __name__ == "__main__":
    mcp.run()
