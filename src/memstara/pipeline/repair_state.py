"""Bounded working feedback; full operational evidence stays outside prompts."""

import asyncio
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path

from memstara.pipeline.checkpoint import atomic_json
from memstara.pipeline.continuation_review import record

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")

MAX_FEEDBACK_BYTES = 8192
attempt_context = ContextVar("repair_attempt", default="")


def text(value, limit):
    # Never stringify nested histories into a new prompt.
    return value[:limit] if isinstance(value, str) else ""


def compact(response):
    """A whitelist, not a recursive summary; valid JSON with a hard byte ceiling."""
    rows = response.get("rejected", []) if isinstance(response, dict) else []
    result = {
        "scope": "latest_feedback_only",
        "notice": _guidance_text("agent_explanations_are_unverified_do_not"),
        "rejected": [],
        "omitted_items": max(0, len(rows) - 4),
    }
    for row in rows[:4]:
        if not isinstance(row, dict):
            continue
        why = row.get("why")
        item = {"code": text(row.get("code"), 160), "action": text(row.get("action"), 600)}
        if isinstance(why, dict):
            question = why.get("question") or {}
            item.update(failure=text(why.get("failure"), 500),
                        question=text(question.get("text"), 700) if isinstance(question, dict) else "",
                        agent_declared_reason=text(why.get("agent_response"), 1500))
        else:
            item["validator_reason"] = text(why, 1200)
        result["rejected"].append(item)
    if isinstance(response, dict) and response.get("error"):
        result["error"] = text(response["error"], 500)
    while len(json.dumps(result, ensure_ascii=False).encode()) > MAX_FEEDBACK_BYTES:
        strings = [(r, k) for r in result["rejected"] for k, v in r.items() if isinstance(v, str) and len(v) > 80]
        if strings:
            row, key = max(strings, key=lambda pair: len(pair[0][pair[1]].encode()))
            row[key] = row[key][:len(row[key]) // 2]
        else:
            result["rejected"].pop()
            result["omitted_items"] += 1
        result["truncated"] = True
    return result


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


async def observe(root, identity, state, path, basis, *, wait=None):
    """Pause on an unchanged consecutive obstacle, not a total-attempt ceiling.

    Resume acknowledges the obstacle and allows a fresh attempt in the same item.
    Cancellation propagates. No downstream task or schedule position is fabricated.
    """
    fingerprint = signature(basis)
    repeated = state.get("last_obstacle") == fingerprint
    state["last_obstacle"] = fingerprint
    state["obstacle_basis"] = basis
    if repeated:
        state["status"] = "waiting_for_review"
        atomic_json(path, state)
        record(root, identity, "repair_paused", reason="Consecutive attempts returned the same recorded obstacle without a changed candidate or validation response.",
               basis=basis, decision="pause_same_item", action="Review the saved evidence, then use Resume to permit another attempt. No item was skipped.")
        Path(root, "pause.request").touch(mode=0o600, exist_ok=True)
        from memstara.pipeline.exploration import record_round, write_progress
        record_round(Path(root), identity["wave"] + 1, "running", "Paused for repeated repair obstacle; Resume retries the same item.")
        write_progress(Path(root), identity["wave"] + 1, "hypothesis")
        if wait:
            await wait()
        else:
            while Path(root, "pause.request").exists():
                await asyncio.sleep(0.25)
        state.pop("last_obstacle", None)
        state["status"] = "regenerating"
        atomic_json(path, state)
        record(root, identity, "repair_resumed", decision="retry_same_item", previous_obstacle=fingerprint)
    else:
        atomic_json(path, state)
        record(root, identity, "repair_strategy", basis=basis,
               decision="retry_same_item_with_latest_feedback",
               action="Recheck validator feedback and permitted evidence; change the supported concepts or mapping, not the frozen target or eligibility rules.")
        await asyncio.sleep(0)  # cancellation point, no retained DB connection
