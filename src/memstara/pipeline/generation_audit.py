# To trace how this module is used, follow its import in board.py.
# For concrete inputs and expected outcomes, see
# ../../../tests/test_hypothesis_generation_audit.py.
"""Index question/hypothesis evidence per call, without re-reading run history."""

import logging
from pathlib import Path
from uuid import UUID

from memstara.pipeline.request_evidence import write_private


# For a worked input to record(), see test_writer_is_per_call_and_does_not_read_prior_history in
# ../../../tests/test_hypothesis_generation_audit.py.
def record(root, call, run_tag):
    """Best-effort observability only: never replay or change a scientific action.

    The referenced step evidence contains the actual input and tool receipts. Keep
    one small index per call/loop so later calls never scan earlier conversations.
    Model private reasoning is not copied into this index.
    """
    if root is None or not run_tag or not call.get("stage", "").startswith(("question", "hypothesis", "concept-evidence-review-")):
        return
    try:
        loop = call.get("loop")
        if type(loop) is not int or loop < 1:
            raise ValueError("Missing original loop identity")
        identifier = str(UUID(call["run_id"]))
        relative = f"generation_audit/loop-{loop}/{identifier}.json"
        (Path(root) / "generation_audit").mkdir(mode=0o700, exist_ok=True)
        value = {
            "schema_version": "generation_call_v1",
            "run_tag": run_tag,
            **{key: call.get(key) for key in (
                "run_id", "stage", "loop", "seq", "skill", "generation_skill", "combination", "repetition",
                "status", "started_at", "duration_seconds", "knowledge_condition", "allowed_tools",
                "step_evidence", "trace_status",
            )},
            "coverage": "step_reference_recorded" if call.get("step_evidence") else "awaiting_step_evidence",
        }
        call["generation_audit"] = {"path": relative, **write_private(Path(root) / relative, value)}
    except (OSError, TypeError, ValueError):
        logging.getLogger(__name__).warning("Generation audit index unavailable; saved work was not replayed")
