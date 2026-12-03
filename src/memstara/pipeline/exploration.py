# To trace how this module is used, follow its import in board.py and proposal.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_combinations.py and
# ../../../tests/test_run_ownership.py.
"""Round scheduling with cooperative pause and cancellation."""

import asyncio
import itertools
import re
from pathlib import Path
from typing import TYPE_CHECKING
from contextvars import ContextVar

current_agent_gate: ContextVar[tuple["ExecutionGate", str] | None] = ContextVar("memstara_agent_gate", default=None)

if TYPE_CHECKING:
    from memstara.pipeline.checkpoint import Checkpoint


async def rounds(limit: int, continuous: bool, run_dir: Path, *, start=0, selected=None):
    """Yield zero-based rounds; pause only between complete rounds."""
    allowed = set(selected) if selected is not None else None
    if allowed is not None and continuous:
        raise ValueError("Selective retry requires a finite schedule")
    for wave in itertools.count(start) if continuous else range(start, limit):
        if allowed is not None and wave + 1 not in allowed:
            continue
        while (run_dir / "pause.request").exists():
            await asyncio.sleep(1)
        yield wave


async def wait_for_new_questions(run_dir: Path, dry_streak: int):
    """Back off without holding DB connections; cancellation remains immediate."""
    delay = min(900, 60 * 2 ** min(max(dry_streak - 1, 0), 4))
    marker = run_dir / "questions.waiting"
    marker.touch()
    try:
        await asyncio.sleep(delay)
    finally:
        marker.unlink(missing_ok=True)


# For a worked input to write_progress(), see
# test_sparse_retry_close_keeps_original_combination_number in
# ../../../tests/test_continuous_exploration.py.
def write_progress(run_dir, iteration, stage, tasks=None, *, completed=False):
    """Publish stage-based progress; elapsed time never implies completion."""
    import json
    from datetime import UTC, datetime

    data = {"iteration": iteration, "stage": stage, "updated_at": datetime.now(UTC).isoformat()}
    stages = ("hypothesis", "data", "ml", "interpreter", "report")
    data["stage_percent"] = 100 if completed else (stages.index(stage) * 20 if stage in stages else None)
    data["iteration_completed"] = completed
    data["progress_basis"] = "Five equally weighted stages; not elapsed time"
    if tasks is not None:
        data["counts"] = {
            state: sum(t.get("status") == state for t in tasks) for state in ("ready", "in_progress", "done", "failed")
        }
    summary = round_summary(run_dir)
    if summary is not None:
        data["exploration"] = summary
    target = run_dir / "progress.json"
    # updated_at denotes a real state change, not a scheduler heartbeat.
    try:
        previous = json.loads(target.read_text())
    except (OSError, ValueError):
        previous = {}
    if {k: v for k, v in previous.items() if k != "updated_at"} == {k: v for k, v in data.items() if k != "updated_at"}:
        return
    from memstara.pipeline.checkpoint import atomic_json
    atomic_json(target, data)


INSUFFICIENT_EVIDENCE = "Agent explicitly reported insufficient evidence for a proposal."


def evidence_block(row, loop, trials=1):
    if row.get("outcome") != "blocked":
        return False
    if row.get("reason_code"):
        return row["reason_code"] == "insufficient_evidence"
    # Older controllers only persisted their exact per-replicate reason.
    first = (loop - 1) * trials + 1
    return row.get("reason") == "; ".join(
        f"Replicate {trial}: {INSUFFICIENT_EVIDENCE}" for trial in range(first, first + trials)
    )


def report_block_reason(row, loop, trials=1):
    """Classify recorded scientific outcomes without hiding technical failures."""
    if evidence_block(row, loop, trials):
        return "insufficient_evidence"
    if row.get("outcome") != "blocked":
        return None
    if row.get("reason_code"):
        return "no_features_selected" if row["reason_code"] == "no_features_selected" else None
    # Older runs stored the controller's count prefix followed by free-form model text.
    parts = re.split(r"; (?=Replicate [0-9]+: )", row.get("reason") or "")
    first = (loop - 1) * trials + 1
    if len(parts) == trials and all(
        re.match(rf"Replicate {first + offset}: Selected 0 of [1-9][0-9]* candidate features\.(?: |$)", part)
        for offset, part in enumerate(parts)
    ):
        return "no_features_selected"
    return None


# For a worked input to record_round(), see
# test_sparse_retry_close_keeps_original_combination_number in
# ../../../tests/test_continuous_exploration.py.
def record_round(run_dir, iteration, outcome, reason="", *, reason_code=None):
    """Keep attempted rounds separate from verified end-to-end completion.

    A round is updated, not appended twice, so replaying a status write cannot
    inflate counts. Only the controller writes this journal; no agent prose enters it.
    """
    import json

    path = run_dir / "iteration_outcomes.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    import time

    previous = state.get(str(iteration), {})
    timing = {key: previous[key] for key in ("started_at", "ended_at") if key in previous}
    if outcome == "running":
        timing.setdefault("started_at", time.time())
        timing.pop("ended_at", None)
    elif outcome != "analysis_complete":
        timing["ended_at"] = time.time()
    state[str(iteration)] = {"outcome": outcome, "reason": reason, **timing}
    if reason_code:
        state[str(iteration)]["reason_code"] = reason_code
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(path)


def round_summary(run_dir):
    import json

    path = run_dir / "iteration_outcomes.json"
    if not path.exists():
        return None
    state = json.loads(path.read_text())
    latest = state[max(state, key=int)] if state else {}
    return {
        "attempted": len(state),
        "completed": sum(v["outcome"] == "completed" for v in state.values()),
        "blocked": sum(v["outcome"] == "blocked" for v in state.values()),
        "skipped": sum(v["outcome"] == "skipped" for v in state.values()),
        "outcome": latest.get("outcome"),
        "reason": latest.get("reason", ""),
    }


def finalize_rounds(run_dir, report_completed):
    import json

    path = run_dir / "iteration_outcomes.json"
    if not path.exists():
        return
    for key, value in json.loads(path.read_text()).items():
        if value["outcome"] == "analysis_complete":
            record_round(
                run_dir,
                int(key),
                "completed" if report_completed else "blocked",
                "" if report_completed else "Analysis saved; report did not complete.",
            )


def close_active_round(run_dir, outcome, reason):
    """A stopped process must not leave its latest round labelled running."""
    import json

    summary = round_summary(run_dir)
    if not summary or summary["outcome"] not in ("running", "analysis_complete"):
        return
    progress_path = run_dir / "progress.json"
    progress = json.loads(progress_path.read_text()) if progress_path.exists() else {}
    # Retry journals contain sparse original Loop IDs (e.g. 29..50). Their
    # length is an attempt count, never the identity of the active combination.
    journal = json.loads((run_dir / "iteration_outcomes.json").read_text())
    iteration = max(int(key) for key in journal)
    record_round(run_dir, iteration, outcome, reason)
    write_progress(run_dir, iteration, progress.get("stage", "hypothesis"))


class ExecutionGate:
    """Stop scheduling agent calls while retaining the live Python continuation.

    Tools and local fits finish before waiting. Versioned model-request pause
    cancels the provider await and retains the live agent's messages for resume.
    No model call is started while the durable pause marker exists. This is not
    process suspension: database transactions are never frozen with SIGSTOP.
    Durable driver checkpoints permit recovery at verified boundaries after a crash.
    """

    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        self.active_calls = 0
        self.paused_calls: set[str] = set()
        self.checkpoint: Checkpoint | None = None
        self.publish()

    def publish(self):
        from memstara.pipeline.checkpoint import atomic_json

        requested = (self.run_dir / "pause.request").exists()
        pending = self.active_calls > len(self.paused_calls)
        data = {
            "resumable": True,
            "active_calls": self.active_calls,
            "paused_model_calls": len(self.paused_calls),
            "state": ("stopping" if pending else "paused") if requested else "running",
        }
        if data == getattr(self, "_last_state", None):
            return
        atomic_json(self.run_dir / "execution_control.json", data)
        # Cache only confirmed publication; failed writes must be retried.
        self._last_state = data

    async def wait(self):
        from memstara.pipeline.run_ownership import require_ownership, await_ownership

        await await_ownership()
        require_ownership()
        while (self.run_dir / "pause.request").exists():
            self.publish()
            await asyncio.sleep(0.25)
            require_ownership()
        require_ownership()
        self.publish()

    async def call(self, operation, *args, **kwargs):
        await self.wait()
        import uuid
        import json
        from memstara.pipeline.checkpoint import current_phase, atomic_json
        from memstara.pipeline import paused_recovery

        meta = (
            paused_recovery.metadata(self.run_dir, args, kwargs, current_phase.get())
            if self.checkpoint and paused_recovery.enabled(self.run_dir)
            else None
        )
        saved = None
        if meta and meta["safe"] and meta["phase"]:
            folder = self.run_dir / "completed_agents"
            folder.mkdir(exist_ok=True)
            saved = folder / (meta["input_hash"] + ".json")
            if saved.exists():
                receipt = json.loads(saved.read_text())
                if receipt["metadata"] != meta or receipt["digest"] != paused_recovery.digest(receipt["result"]):
                    raise RuntimeError("Completed agent output integrity mismatch")
                from memstara.pipeline.continuation_review import record

                identity = {k: meta[k] for k in ('run_tag', 'config_hash', 'stage', 'phase')}
                wave = str(meta['phase']).split(':', 1)[0]
                if wave.isdigit():
                    identity.update(wave=int(wave), loop=int(wave) + 1)
                cached = receipt['result']
                original = cached[1] if isinstance(cached, list) and len(cached) == 2 else {}
                record(self.run_dir, identity, 'completed_agent_reused',
                       decision='reuse_verified_completed_agent_receipt',
                       source_run_id=original.get('run_id') if isinstance(original, dict) else None,
                       source_receipt=str(saved.relative_to(self.run_dir)),
                       result_digest=receipt['digest'], new_model_request=False,
                       notice='Agent response reuse does not establish question/task persistence')
                return receipt["result"]
        call_key = uuid.uuid4().hex
        if self.checkpoint:
            self.checkpoint.call_started(call_key, meta)
        self.active_calls += 1
        self.publish()
        from memstara.pipeline.failures import advisory_review_stage, PipelineExecutionFailure
        from memstara.pipeline.run_ownership import RunOwnershipLost

        binding = current_agent_gate.set((self, call_key))
        try:
            result = await operation(*args, **kwargs)
            if saved:
                atomic_json(saved, {"metadata": meta, "result": result, "digest": paused_recovery.digest(result)})
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception:
            if self.checkpoint and advisory_review_stage.get() and advisory_review_stage.get() == kwargs.get("stage"):
                self.checkpoint.call_finished(call_key)
            raise
        finally:
            current_agent_gate.reset(binding)
            self.paused_calls.discard(call_key)
            self.active_calls -= 1
            self.publish()
        from memstara.pipeline.run_ownership import require_ownership

        require_ownership()
        if self.checkpoint:
            self.checkpoint.call_finished(call_key)
        # Durable drivers publish the enclosing phase result before the next call
        # waits. Legacy drivers retain the original in-memory continuation.
        if not self.checkpoint:
            await self.wait()
        return result
