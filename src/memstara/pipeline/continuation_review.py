# To trace how this module is used, follow its import in llm.py and board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_continuation_review.py and
# ../../../tests/test_same_item_repair.py.
"""Durable operational decisions, separate from scientific evidence and success."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from memstara.pipeline.checkpoint import atomic_json

VERSION = "record_and_proceed_v3"
SAME_ITEM_VERSION = "same_item_bounded_feedback_v2"
LEGACY_VERSION = "independent_review_continuation_v1"


def enabled(plan):
    from memstara.pipeline.experiment_policy import enabled as independent

    return independent(plan) and (plan or {}).get("continuation_review_policy") in (VERSION, SAME_ITEM_VERSION, LEGACY_VERSION)


def same_item(plan):
    return enabled(plan) and plan.get("continuation_review_policy") in (VERSION, SAME_ITEM_VERSION)


def record_and_proceed(plan):
    return enabled(plan) and plan.get("continuation_review_policy") == VERSION and not plan.get("controlled_comparison")


def record(root, identity, event, **details):
    folder = Path(root) / "continuation_review"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    identifier = uuid4().hex
    value = {
        "version": VERSION, "event_id": identifier,
        "at": datetime.now(UTC).isoformat(), "identity": identity,
        "event": event, **details,
    }
    atomic_json(folder / f"{identifier}.json", value)
    return identifier


def defer(root, wave, reason):
    """Use existing blocked/retry accounting, never skipped or completed."""
    from memstara.pipeline.exploration import record_round, write_progress

    record(root, {"wave": wave, "loop": wave + 1}, "review_pending",
           reason=reason, decision="continue_independent_schedule",
           execution_effect="No report for this incomplete item; saved results retained")
    record_round(root, wave + 1, "blocked", "Review pending: " + reason)
    write_progress(root, wave + 1, "hypothesis")
