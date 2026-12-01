#!/usr/bin/env python3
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

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("shared/mcp_tools")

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


@mcp.tool(description=_guidance_text("freeze_hybrid_candidate"))
async def freeze_hybrid_candidate(
    questions: list[QuestionProposal], origin_run: str, origin_wave: int, writer: str = ""
) -> str:
    from memstara.evaluation import active_plan
    from memstara.pipeline.hybrid import save_baseline

    try:
        plan = active_plan() or {}
        if origin_run != plan.get("run_tag") or not isinstance(questions, list) or len(questions) != 1:
            raise ValueError(_guidance_text("freeze_one_candidate_for_this_execution"))
        record = save_baseline(plan, origin_wave, questions[0])
        return json.dumps({"frozen": True, "baseline_sha256": record["sha256"], "columns": record["columns"]})
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return _err(exc)


@mcp.tool(description=_guidance_text("review_candidate"))
def review_candidate(
    trial: int, phase: str, mapping: list[FeatureMapping], text: str, path_uses: list[dict[str, str]] | None = None
) -> str:
    from memstara.evaluation import active_plan
    from memstara.pipeline.evidence_review import preview
    try:
        return json.dumps(preview(active_plan() or {}, os.environ.get("MEMSTARA_RUN_CONFIG", ""),
                                  trial, phase, mapping, text, path_uses))
    except Exception:
        return json.dumps(
            {
                "status": "review_unavailable",
                "execution_effect": "none",
                "instruction": _guidance_text("submit_with_the_review_limitation_recorded"),
            }
        )


@mcp.tool(description=_guidance_text("create_task"))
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
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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
        return json.dumps({"error": _guidance_text("task_target_or_run_differs_from")})
    if isinstance(columns, list) and (
        y_column in columns
        or (os.environ.get("MEMSTARA_OUTCOME_COLUMN") and os.environ["MEMSTARA_OUTCOME_COLUMN"] in columns)
    ):
        return json.dumps({"error": _guidance_text("the_target_must_not_be_included")})
    if isinstance(columns, str) or isinstance(okf_concept_ids, str):
        return json.dumps(
            {
                "error": _guidance_text("columns_and_okf_concept_ids_must"),
                "hint": _guidance_text("pass_bmi_lab_hdl_cholesterol_direct"),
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
            return json.dumps({"error": _guidance_text("the_controller_creates_this_replicate_s")})
        feature_selection = validate_selection(columns, snapshot, trial)
        snapshot = scoped(snapshot, trial)
        if (snapshot or {}).get("no_knowledge_condition") and (ids or path_uses):
            raise ValueError(_guidance_text("no_knowledge_tasks_must_not_contain_source"))
    except ValueError as exc:
        return reject_mapping({"error": str(exc), "code": "invalid_feature_selection"})
    from memstara.pipeline.critic import review

    try:
        critic = review(cols, snapshot, question_id, trial)
    except (OSError, ValueError):
        return json.dumps({"error": _guidance_text("critic_audit_unavailable_no_training_task")})
    if critic and critic["verdict"] == "rejected":
        return json.dumps({"error": _guidance_text("pre_training_critic_rejected_this_candidate"), "critic": critic})
    from memstara.pipeline.question_contract import predictor_column_error

    column_error = predictor_column_error(cols, snapshot)
    if column_error:
        return reject_mapping(column_error)
    try:
        conn = await asyncpg.connect(_dsn())
        try:
            async with conn.transaction():
                # A new row always starts as status='ready', task_type='data' — ready
                # for the data stage to pick up the moment it is created.
                # Writing y_column here matters: every later stage reads that value off
                # the board rather than being told it separately in a prompt.
                contract = None
                if enabled(snapshot):
                    if not question_id:
                        return json.dumps({"error": _guidance_text("a_new_fixed_target_question_is")})
                    question = await conn.fetchrow(
                        "SELECT text, question_contract, origin_run, claimed_run FROM memstara_questions "
                        "WHERE question_id=$1",
                        question_id,
                    )
                    if not question or question["origin_run"] != run_tag or question["claimed_run"] != run_tag:
                        return json.dumps({"error": _guidance_text("the_question_must_belong_to_and")})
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
                            raise ValueError(_guidance_text("task_iteration_does_not_match_the_assigned"))
                        if perspective != question["text"] or hypothesis != hypothesis_text(contract):
                            raise ValueError(_guidance_text("question_and_hypothesis_must_match_the_fixed"))
                        from memstara.pipeline.ablation import enabled as ablation_enabled

                        if ablation_enabled(snapshot) and ids:
                            raise ValueError(_guidance_text("okf_ablation_tasks_must_not_claim_knowledge"))
                        baseline_only = bool(contract.get("hybrid")) and not contract["hybrid"]["augmentation_columns"]
                        from memstara.pipeline.continuation_review import record_and_proceed
                        if not cols or (not ids and not ablation_enabled(snapshot) and not baseline_only and not record_and_proceed(snapshot)):
                            raise ValueError(_guidance_text("grounded_feature_columns_and_knowledge_concept_ids"))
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
                            return json.dumps({"error": _guidance_text("trial_already_belongs_to_another_question")})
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
                from memstara.pipeline.concept_evidence_review import task_review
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


@mcp.tool(description=_guidance_text("lookup_predictor_catalog"))
async def lookup_predictor_catalog(queries: list[str], offset: int = 0, limit: int = 20) -> str:
    from memstara.evaluation import active_plan

    plan = active_plan() or {}
    if plan.get("question_feasibility_policy") != "explicit_columns_v1":
        return json.dumps({"error": _guidance_text("full_catalog_lookup_is_not_enabled")})
    if (
        not isinstance(queries, list)
        or len(queries) > 12
        or any(not isinstance(q, str) or not q.strip() or len(q) > 160 for q in queries)
        or type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 40
    ):
        return json.dumps({"error": _guidance_text("use_up_to_12_nonempty_queries")})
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


@mcp.tool(description=_guidance_text("read_context_payload"))
async def read_context_payload(reference: str, pointer: str = "", offset: int = 0, limit: int = 8000) -> str:
    from pathlib import Path
    from memstara.evaluation import active_plan
    from memstara.pipeline.context_payloads import enabled, read

    try:
        source = os.environ.get("MEMSTARA_RUN_CONFIG")
        if not source or not enabled(active_plan()):
            raise ValueError(_guidance_text("context_retrieval_is_not_enabled_for_this"))
        return json.dumps(read(Path(source).resolve().parent, reference, pointer, offset, limit))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        return json.dumps(
            {
                "error": _guidance_text("context_payload_unavailable_or_invalid_selection"),
                "error_type": type(exc).__name__,
                "hint": _guidance_text("use_the_original_context_reference_and"),
            }
        )


@mcp.tool(description=_guidance_text("claim_task"))
async def claim_task(task_type: str, run_tag: str = "", worker: str = "", saved_columns: bool = False) -> str:
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
        run_tag = scope
    if saved_columns and (task_type != "data" or not worker or not run_tag):
        return json.dumps({"error": _guidance_text("saved_column_claims_require_a_data")})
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
                    "error": _guidance_text("specialist_interpretation_input_rejected"),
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


@mcp.tool(description=_guidance_text("recover_interpretation"))
async def recover_interpretation(task_id: int, worker: str) -> str:
    scope = _pipeline_run()
    if not scope or not worker:
        return json.dumps({"error": _guidance_text("run_scope_and_worker_are_required")})
    try:
        conn = await asyncpg.connect(_dsn(), command_timeout=5)
        try:
            async with conn.transaction():
                await conn.execute("SET LOCAL lock_timeout = '2s'")
                row = await conn.fetchrow(
                    "SELECT status, task_type, claimed_by, evaluation FROM memstara_blackboard "
                    "WHERE task_id=$1 AND run_tag=$2 FOR UPDATE",
                    task_id,
                    scope,
                )
                if not row or row["status"] != "in_progress" or row["task_type"] != "interpret":
                    return json.dumps(
                        {"ok": False, "reason": _guidance_text("no_unfinished_interpretation_owned_by_this")}
                    )
                if row["claimed_by"] != worker:
                    return json.dumps({"error": _guidance_text("worker_does_not_own_this_task")})
                from memstara.interpretation_fanout import metadata

                evaluation = metadata(row["evaluation"])
                count = evaluation.get("interpretation_recovery_count", 0)
                if count >= 1:
                    return json.dumps({"ok": False, "reason": _guidance_text("interpretation_recovery_limit_reached")})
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


@mcp.tool(description=_guidance_text("recover_data_handoff"))
async def recover_data_handoff(task_id: int, worker: str) -> str:
    scope = _pipeline_run()
    if not scope or not worker:
        return json.dumps({"error": _guidance_text("run_scope_and_worker_are_required")})
    try:
        conn = await asyncpg.connect(_dsn(), command_timeout=5)
        try:
            async with conn.transaction():
                await conn.execute("SET LOCAL lock_timeout = '2s'")
                row = await conn.fetchrow(
                    "SELECT status, task_type, claimed_by, evaluation FROM memstara_blackboard "
                    "WHERE task_id=$1 AND run_tag=$2 FOR UPDATE",
                    task_id,
                    scope,
                )
                if not row or row["status"] != "in_progress" or row["task_type"] != "data":
                    return json.dumps({"ok": False, "reason": _guidance_text("no_unfinished_data_handoff_owned_by")})
                if row["claimed_by"] != worker:
                    return json.dumps({"error": _guidance_text("worker_does_not_own_this_task")})
                from memstara.interpretation_fanout import metadata

                evaluation = metadata(row["evaluation"])
                count = evaluation.get("data_handoff_recovery_count", 0)
                if count >= 5:
                    return json.dumps({"ok": False, "reason": _guidance_text("data_handoff_recovery_limit_reached")})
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


@mcp.tool(description=_guidance_text("submit_result"))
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
    # A natural-language absence marker is not a failure report. Require the
    # caller to disambiguate without mutating the task or silently succeeding.
    if error and error.strip().casefold().rstrip(".") in {"", "none", "null", "n/a", "no error", "no errors"}:
        return json.dumps(
            {
                "error": _guidance_text("ambiguous_error_field_task_state_was"),
                "code": "ambiguous_error_field",
                "hint": _guidance_text("if_successful_omit_error_or_pass"),
            }
        )
    if error and (not execution_failed or interpretation.strip() or limitations.strip()):
        return json.dumps(
            {
                "error": _guidance_text("failure_was_not_confirmed_task_state"),
                "code": "failure_confirmation_required",
                "hint": _guidance_text("for_completed_analysis_move_caveats_to"),
            }
        )
    if execution_failed and not error:
        return json.dumps({"error": _guidance_text("a_confirmed_technical_failure_requires_an")})
    if isinstance(columns_used, str) or isinstance(columns_missing, str):
        return json.dumps(
            {
                "error": _guidance_text("columns_used_and_columns_missing_must"),
                "hint": _guidance_text("pass_slice_columns_own_columns_used"),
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
            async with conn.transaction():
                from memstara.interpretation_fanout import metadata, aggregate, expand

                scope = _pipeline_run()
                if (
                    scope
                    and await conn.fetchval("SELECT run_tag FROM memstara_blackboard WHERE task_id=$1", task_id)
                    != scope
                ):
                    return json.dumps({"error": _guidance_text("task_belongs_to_another_pipeline_run")})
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
                    return json.dumps({"error": _guidance_text("no_task").format(task_id=task_id)})
                if extract_saved_columns:
                    if error or not worker or subset_path or columns_used is not None or columns_missing is not None:
                        return json.dumps({"error": _guidance_text("saved_column_extraction_requires_a_worker")})
                    if cur["task_type"] != "data":
                        receipt = metadata(cur["evaluation"]).get("data_extraction")
                        if receipt == {"worker": worker} and cur["task_type"] in ("ml", "interpret"):
                            return json.dumps({"ok": True, "task_id": task_id, "data_already_submitted": True})
                        return json.dumps({"error": _guidance_text("expected_a_data_task")})
                    if cur["claimed_by"] != worker:
                        return json.dumps({"error": _guidance_text("only_the_assigned_data_worker_may")})
                # Only Data publishes a subset. Later stages identify the task,
                # never rewrite its path (including accidental LLM transcription).
                if cur["task_type"] != "data":
                    subset_path = ""
                if branch and (worker != branch["worker"] or worker != cur["claimed_by"]):
                    return json.dumps({"error": _guidance_text("only_the_assigned_interpreter_may_submit")})
                # Blocks writing a result to a task that was never claimed.
                if cur["status"] != "in_progress":
                    return json.dumps(
                        {
                            "error": _guidance_text("task_is_not_in_progress_claim").format(
                                task_id=task_id, status=cur["status"]
                            )
                        }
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
                            "error": _guidance_text("task_is_held_by_not_it").format(
                                task_id=task_id, claimed_by=cur["claimed_by"], worker=worker
                            )
                        }
                    )

                if error:
                    if not worker or worker != cur["claimed_by"]:
                        return json.dumps({"error": _guidance_text("reporting_failure_requires_the_current_worker")})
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
                            from memstara.pipeline.blind_matching import verify_task
                            await verify_task(conn, cur, payload, plan, branch["source_task_id"] if branch else task_id)
                        else:
                            contract = validate_saved(payload.get("question_contract"), cur["perspective"], plan)
                            if cur["y_column"] != contract["target"] or cur["hypothesis"] != hypothesis_text(contract):
                                raise ValueError(_guidance_text("task_no_longer_matches_its_fixed_target"))
                    except (ValueError, TypeError, KeyError) as exc:
                        return json.dumps({"error": _guidance_text("question_contract_rejected").format(exc=exc)})

                stage = cur["task_type"]  # the stage this task is at now
                if (plan or {}).get("feature_selection_policy"):
                    # Only verified extraction/model artifacts can update these fields.
                    used_json = missing_json = ""
                if extract_saved_columns:
                    from memstara.mcp_servers.data import slice_columns

                    columns = cur["columns"]
                    if isinstance(columns, str):
                        columns = json.loads(columns)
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
                        return json.dumps({"error": _guidance_text("comparison_inputs_rejected").format(exc=exc)})
                if stage == "interpret" and not interpretation.strip():
                    return json.dumps({"error": _guidance_text("interpretation_must_contain_a_nonempty_evidence")})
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

                    artifact = Path(cur["subset_path"]).resolve().with_suffix(".evaluation.json")
                    root = Path(os.environ.get("MEMSTARA_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR).resolve()
                    try:
                        artifact.relative_to(root)
                        measured = json.loads(artifact.read_text())
                    except (ValueError, OSError):
                        return json.dumps({"error": _guidance_text("train_the_claimed_subset_before_submitting")})
                    previous = cur["evaluation"]
                    if isinstance(previous, str):
                        previous = json.loads(previous)
                    import hashlib

                    if measured.get("y_column") != cur["y_column"]:
                        return json.dumps({"error": _guidance_text("the_measured_target_differs_from_the")})
                    if previous and previous.get("config_hash") != measured.get("config_hash"):
                        return json.dumps({"error": _guidance_text("the_measured_artifact_belongs_to_another")})
                    if (
                        measured["evaluation"]["dataset_sha256"]
                        != hashlib.sha256(Path(cur["subset_path"]).read_bytes()).hexdigest()
                    ):
                        return json.dumps({"error": _guidance_text("the_subset_changed_after_training_evaluate")})
                    if (previous or {}).get("data_allocation") != measured.get("data_allocation"):
                        return json.dumps({"error": _guidance_text("measured_data_allocation_differs_from_the")})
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

                # Each stage fills in different fields, so **only what was given is
                # overwritten and the rest is left alone.** The COALESCE / NULLIF /
                # CASE below is what does that.
                #   NULLIF($2, '')  an empty string becomes NULL
                #   COALESCE(a, b)  b when a is NULL (= keep the original value)
                # Without it, the ml stage submitting its result would wipe the path
                # the data stage wrote, replacing it with an empty string.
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


@mcp.tool(description=_guidance_text("count_waiting"))
async def count_waiting(task_type: str = "", run_tag: str = "") -> str:
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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


@mcp.tool(description=_guidance_text("attach_match_trace"))
async def attach_match_trace(task_id: int, match_trace: str) -> str:
    try:
        parsed = json.loads(match_trace or "[]")
    except json.JSONDecodeError as e:
        return json.dumps({"error": _guidance_text("match_trace_is_not_valid_json").format(e=e)})
    if not isinstance(parsed, list):
        return json.dumps({"error": _guidance_text("match_trace_must_be_a_json")})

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
        return json.dumps({"error": _guidance_text("no_task").format(task_id=task_id)})
    return json.dumps({"ok": True, "task_id": task_id, "calls": len(parsed)})


@mcp.tool(description=_guidance_text("read_board"))
async def read_board(
    run_tag: str = "",
    state_only: bool = False,
    trial_start: int | None = None,
    trial_end: int | None = None,
    feedback_before_trial: int | None = None,
) -> str:
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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
        return json.dumps({"error": _guidance_text("board_storage_read_unavailable"), "error_type": type(e).__name__})

    tasks = [decode_board_row(row) for row in rows]
    return json.dumps({"count": len(tasks), "tasks": tasks}, ensure_ascii=False, default=str)


@mcp.tool(description=_guidance_text("read_results"))
async def read_results(
    run_tag: str = "", include_match_trace: bool = False, trial_start: int | None = None, trial_end: int | None = None
) -> str:
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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
        return json.dumps({"error": _guidance_text("result_storage_read_unavailable"), "error_type": type(e).__name__})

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


@mcp.tool(description=_guidance_text("read_question_catalog"))
async def read_question_catalog(limit: int = 200) -> str:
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
                "note": _guidance_text("submit_grounded_questions_local_duplicates_are"),
            }
        )
    if plan.get("hypothesis_policy", {}).get("version") not in ("knowledge_only_v1", "iterative_discovery_v1"):
        return json.dumps({"error": _guidance_text("a_new_knowledge_only_run_is"), "questions": []})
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


@mcp.tool(description=_guidance_text("read_questions"))
async def read_questions(
    status: str = "open", limit: int = 200, origin_run: str = "", origin_wave: int | None = None
) -> str:
    scope = _pipeline_run()
    if scope and origin_run and origin_run != scope:
        return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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


@mcp.tool(description=_guidance_text("claim_question"))
async def claim_question(run_tag: str = "", worker: str = "", stale_after: int = 600, question_id: int = 0) -> str:
    from memstara.evaluation import active_plan

    plan = active_plan() or {}
    primary = plan.get("hypothesis_policy", {}).get("version") in ("knowledge_only_v1", "iterative_discovery_v1")
    scope = plan.get("run_tag", "") if primary else _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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


@mcp.tool(description=_guidance_text("propose_questions"))
async def propose_questions(
    questions: list[QuestionProposal] | str, origin_run: str = "", origin_wave: int = 0, writer: str = ""
) -> str:
    scope = _pipeline_run()
    if scope:
        if origin_run and origin_run != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
        origin_run = scope
    try:
        parsed = json.loads(questions or "[]") if isinstance(questions, str) else questions
    except json.JSONDecodeError as e:
        return json.dumps({"error": _guidance_text("questions_is_not_valid_json").format(e=e)})
    if not isinstance(parsed, list):
        return json.dumps({"error": _guidance_text("questions_must_be_a_json_array")})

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
            return json.dumps(
                {"registered": [], "rejected": [{"reason": _guidance_text("submit_one_or_more_proposals")}]}
            )
        try:
            conn = await asyncpg.connect(_dsn())
            try:
                registration = await register_proposals(conn, plan, origin_wave, writer, parsed)
            finally:
                await conn.close()
        except ValueError as exc:
            return json.dumps({"error": str(exc)})
        except Exception:
            return json.dumps({"error": _guidance_text("concept_registration_unavailable_retry_the_same")})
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
                    "action": _guidance_text("reassess_the_fixed_contract_and_permitted"),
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
                    "action": _guidance_text("retry_when_the_mapping_service_is"),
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
    if duplicates or skipped:
        response["recovery_hint"] = _guidance_text("choose_a_different_knowledge_supported_predictor")
    save_feedback(plan, origin_wave, writer, response)
    return json.dumps(response, ensure_ascii=False)


@mcp.tool(description=_guidance_text("record_question_outcomes"))
async def record_question_outcomes(run_tag: str, retire_after: int = 3) -> str:
    scope = _pipeline_run()
    if scope:
        if run_tag and run_tag != scope:
            return json.dumps({"error": _guidance_text("this_tool_is_scoped_to_its")})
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
