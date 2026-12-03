# To trace how this module is used, follow its import in board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_executable_question.py and
# ../../../tests/test_repair_pause.py.
"""Recover a saved question that cannot produce a task, within the same trial."""

import json
from pathlib import Path

from memstara.pipeline.checkpoint import atomic_json
from memstara.pipeline.recovery import ensure_artifact


# For a worked input to seed(), see test_unknown_commit_status_does_not_regenerate in
# ../../../tests/test_executable_question.py.
async def seed(question, *, root, identity, present, answer, regenerate, wait=None, attempts=3, defer_exhausted=False):
    from memstara.pipeline.continuation_review import record

    if attempts is not None and attempts < 1:
        raise ValueError("attempts must be positive")
    path = Path(root) / "question_mapping_recovery" / f"trial-{identity['trial']}.json"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    state = (
        json.loads(path.read_text())
        if path.exists()
        else {
            "identity": identity,
            "question": question,
            "rejected_ids": [],
            "attempt": 0,
        }
    )
    if state.get("identity") != identity:
        raise ValueError("Question mapping recovery belongs to another execution")
    while True:
        if wait:
            await wait()
        # A restart or timeout after create_task must never generate duplicate work.
        if await present():
            record(root, identity, "task_verified", attempt=state["attempt"])
            atomic_json(path, {**state, "status": "ready"})
            return state["question"] or state["last_question"]
        if attempts is None:
            from memstara.pipeline.repair_pause import review_if_due
            await review_if_due(root, identity, state, path, kind='mapping_candidates',
                                count=state['attempt'], wait=wait)
        if attempts is not None and state["attempt"] >= attempts:
            atomic_json(path, {**state, "status": "needs_review"})
            record(root, identity, "mapping_budget_exhausted", attempt=state["attempt"],
                   reason=state.get("reason"), rejected_ids=state["rejected_ids"],
                   decision="review_pending" if defer_exhausted else "legacy_stop")
            if defer_exhausted:
                # Return the actual question for bookkeeping, not a success claim.
                # The controller independently checks task presence before reporting.
                return state.get("last_question") or question
            from memstara.pipeline.failures import stop_execution

            stop_execution(
                root,
                "hypothesis",
                identity["wave"] + 1,
                RuntimeError("No executable mapping"),
                code="question_mapping_exhausted",
                message="No task was saved after question mapping and regeneration attempts. "
                "Review question_mapping_recovery before retrying. This trial was not skipped; "
                "Explanation was not started.",
            )
        if state["question"] is None:
            record(root, identity, "regeneration_requested", attempt=state["attempt"] + 1,
                   rejected_ids=state["rejected_ids"], feedback=state.get("reason", ""))
            from memstara.pipeline.repair_state import attempt_context
            from uuid import uuid4
            token = attempt_context.set(uuid4().hex)
            try:
                candidate = await regenerate(state["rejected_ids"], state.get("reason", ""))
            except BaseException as exc:
                record(root, identity, "regeneration_interrupted", error_type=type(exc).__name__,
                       decision="propagate_error_without_advancing_schedule")
                raise
            finally:
                attempt_context.reset(token)
            record(root, identity, "regeneration_returned", candidate=candidate)
            if candidate is None:
                state["attempt"] += 1
                atomic_json(path, {**state, "status": "no_replacement"})
                if attempts is None:
                    from memstara.pipeline.repair_state import observe
                    await observe(root, identity, state, path,
                                  {"failure": "No replacement question was saved"}, wait=wait)
                continue
            if candidate.get("question_id") in state["rejected_ids"]:
                raise ValueError("Question regeneration returned a rejected question")
            state["question"] = candidate
        # Persist the attempt and replacement before invoking paid agent work.
        state["attempt"] += 1
        atomic_json(path, {**state, "status": "mapping"})
        response = ""

        async def invoke(attempt):
            nonlocal response
            started = record(root, identity, "mapping_started", question=state["question"],
                             attempt=state["attempt"], invocation_attempt=attempt)
            try:
                from memstara.pipeline.repair_state import attempt_context
                token = attempt_context.set(started)
                try:
                    response = await answer(state["question"], attempt)
                finally:
                    attempt_context.reset(token)
            except BaseException as exc:
                record(root, identity, "mapping_interrupted", parent_event_id=started,
                       error_type=type(exc).__name__)
                raise
            record(root, identity, "mapping_returned", parent_event_id=started,
                   agent_declared_response=str(response),
                   notice="Agent explanation, not proof of internal reasoning or task persistence")

        ok, reason = await ensure_artifact(invoke, present)
        if ok:
            record(root, identity, "task_verified", attempt=state["attempt"], question_id=state["question"]["question_id"])
            atomic_json(path, {**state, "status": "ready"})
            return state["question"]
        state["rejected_ids"].append(state["question"]["question_id"])
        state["reason"] = {"question": state["question"], "failure": reason, "agent_response": str(response)[-6000:]}
        from memstara.pipeline.mapping_feedback import latest
        rejection = latest(root, identity, identity['trial'], state['question']['question_id'])
        if rejection is not None:
            state['reason']['submission_rejection'] = rejection
        record(root, identity, "task_not_saved", attempt=state["attempt"], reason=state["reason"])
        state["last_question"] = state["question"]
        state["question"] = None
        atomic_json(path, {**state, "status": "regenerating"})
        if attempts is None:
            from memstara.pipeline.repair_state import observe
            await observe(root, identity, state, path,
                          obstacle_basis(state['last_question'], reason, rejection), wait=wait)


def obstacle_basis(question, failure, rejection=None):
    """A paraphrase or reordered concept list is not a changed mapping strategy.

    Keep original questions in the journal; only the repeat comparison is normalized.
    Legacy questions without contracts retain their text-based comparison.
    """
    contract = question.get('question_contract') or {}
    concepts = contract.get('predictor_concepts')
    return {
        'failure': failure,
        'question': None if concepts else question.get('text'),
        'concepts': sorted(set(concepts)) if concepts else None,
        'columns': sorted({m['column'] for m in contract.get('proposed_mapping', []) if m.get('column')}),
        'sources': sorted(set(contract.get('source_ids') or [])),
        'submission_rejection': rejection,
    }


# For a worked input to require_analysis(), see test_completed_analysis_can_enter_explanation in
# ../../../tests/test_executable_question.py.
def require_analysis(tasks, expected_trials, root, loop):
    """A report is never the recovery path for missing or failed analysis."""
    expected = set(expected_trials)
    relevant = [t for t in tasks if t.get("trial") in expected]
    if (
        expected
        and len(relevant) == len(expected)
        and {t["trial"] for t in relevant} == expected
        and all(t.get("status") == "done" for t in relevant)
    ):
        return
    from memstara.pipeline.failures import stop_execution

    stop_execution(
        root,
        "interpret",
        loop,
        RuntimeError("Incomplete analysis"),
        code="analysis_required_before_report",
        message="This condition has missing or incomplete analysis tasks. "
        "Explanation was not started. Review mapping and analysis records before retrying.",
    )
