# To trace how this module is used, follow its import in board.py and failures.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_run_ownership.py.
"""Durable driver checkpoints. Unknown external effects are never replayed blindly."""

import json
import hashlib
import os
from pathlib import Path
from uuid import uuid4
from contextvars import ContextVar

current_phase = ContextVar("memstara_checkpoint_phase", default=None)


class RecoveryBlocked(RuntimeError):
    pass


# For a worked input to atomic_json(), see test_process_exit_never_exposes_a_partial_destination
# in ../../../tests/test_atomic_checkpoint_writes.py.
def atomic_json(path, value, *, overwrite=True):
    """Publish one complete document; each writer owns only its temporary file."""
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    created = False
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            created = True
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temporary, path)
        else:
            # Publish exclusively: an existence check followed by replace races.
            # The destination must be new. Linking the completed temporary file lets the
            # filesystem enforce that condition atomically.
            os.link(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        from memstara.artifact_changes import changed

        changed(path)
    finally:
        if created:
            temporary.unlink(missing_ok=True)


class Checkpoint:
    def __init__(self, root, *, resume=False):
        self.path = Path(root) / "checkpoint.json"
        if resume:
            from memstara.pipeline.failures import read_failure

            if failure := read_failure(root):
                raise RecoveryBlocked(
                    f"{failure['message']} Correct the cause and start a new execution; saved results are retained."
                )
            self.state = json.loads(self.path.read_text())
            self.validate_saved_state()
            expected = self.state["code_hash"]
            # Resume compares the current source fingerprint with the one saved at launch. A
            # comment-only edit still changes the bytes used to calculate it.
            if expected != code_hash():
                raise RecoveryBlocked(
                    "Memstara code changed since this execution; restore the matching version before recovery"
                )
            problem = self.problem()
            if problem:
                raise RecoveryBlocked(problem)
        else:
            if self.path.exists():
                raise RecoveryBlocked("Existing checkpoint: use Resume instead of restarting this execution")
            self.state = {
                "version": 1,
                "next_wave": 0,
                "waves_run": 0,
                "seeded_total": 0,
                "missing_trials": [],
                "dry_streak": 0,
                "phases": {},
                "calls": {},
                "finished": False,
                "code_hash": code_hash(),
            }
            self.save()

    def save(self):
        atomic_json(self.path, self.state)

    def validate_saved_state(self):
        """Reject incomplete recovery evidence before offering a new worker."""
        state = self.state
        if not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 1:
            raise RecoveryBlocked("Unsupported checkpoint version")
        for field in ("next_wave", "waves_run", "seeded_total", "dry_streak"):
            if type(state.get(field)) is not int or state[field] < 0:
                raise RecoveryBlocked(f"Invalid saved checkpoint counter: {field}")
        if type(state.get("finished")) is not bool:
            raise RecoveryBlocked("Invalid saved checkpoint completion state")
        missing = state.get("missing_trials")
        if not isinstance(missing, list) or any(type(value) is not int or value < 0 for value in missing):
            raise RecoveryBlocked("Invalid saved missing-trial identifiers")
        expected = state.get("code_hash")
        if not isinstance(expected, str) or not expected:
            raise RecoveryBlocked("Saved code identity is unavailable; recovery cannot verify the original execution")
        calls, phases = state.get("calls"), state.get("phases")
        if not isinstance(calls, dict) or not isinstance(phases, dict):
            raise RecoveryBlocked("Invalid checkpoint operations")
        if any(not key or status != "active" for key, status in calls.items()):
            raise RecoveryBlocked("Invalid saved agent-call state; external effects require review")
        for key, phase in phases.items():
            if not key or not isinstance(phase, dict) or phase.get("status") not in ("active", "done"):
                raise RecoveryBlocked("Invalid saved checkpoint operation")
            if phase["status"] == "done":
                if "result" not in phase and "result_ref" not in phase:
                    raise RecoveryBlocked(
                        "Completed checkpoint operation has no saved result; recovery requires review"
                    )
                if "result_ref" in phase:
                    self.phase_result(key, phase)  # Full integrity check once on recovery.

    def phase_result(self, key, phase):
        if "result_ref" not in phase:
            return phase["result"]  # Legacy checkpoints remain readable.
        reference = phase["result_ref"]
        expected = "checkpoint_phases/" + hashlib.sha256(key.encode()).hexdigest() + ".json"
        if not isinstance(reference, dict) or reference.get("path") != expected:
            raise RecoveryBlocked("Invalid checkpoint result reference")
        path = self.path.parent / expected
        if path.is_symlink() or not path.resolve().is_relative_to(self.path.parent.resolve()):
            raise RecoveryBlocked("Checkpoint result escapes the execution")
        try:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != reference.get("sha256"):
                raise RecoveryBlocked("Checkpoint result integrity changed")
            value = json.loads(raw)
            if value.get("key") != key or "result" not in value:
                raise RecoveryBlocked("Checkpoint result identity changed")
            return value["result"]
        except (OSError, ValueError, AttributeError) as exc:
            raise RecoveryBlocked("Checkpoint result is unavailable or invalid") from exc

    def problem(self):
        if self.state.get("finished"):
            return "This execution has ended; start a new execution instead."
        from .paused_recovery import recoverable

        if recoverable(self):
            return None
        if any(v == "active" for v in self.state.get("calls", {}).values()):
            return (
                "An agent call was interrupted. Its external effects require review before recovery; "
                "no call will be replayed automatically."
            )
        if any(v.get("status") != "done" for v in self.state.get("phases", {}).values()):
            return (
                "A checkpoint operation was interrupted before its result was saved. "
                "Review persisted artifacts before recovery."
            )
        return None

    def call_started(self, key, metadata=None):
        self.state["calls"][key] = "active"
        if metadata is not None:
            self.state.setdefault("call_metadata", {})[key] = metadata
        self.save()

    def call_finished(self, key):
        self.state["calls"].pop(key, None)
        self.state.get("call_metadata", {}).pop(key, None)
        self.save()

    async def phase(self, key, operation):
        previous = self.state["phases"].get(key)
        if previous:
            if previous["status"] != "done":
                raise RecoveryBlocked("Interrupted checkpoint operation requires review: " + key)
            return self.phase_result(key, previous)
        self.state["phases"][key] = {"status": "active"}
        self.save()
        token = current_phase.set(key)
        try:
            result = await operation()
        finally:
            current_phase.reset(token)
        directory = self.path.parent / "checkpoint_phases"
        directory.mkdir(mode=0o700, exist_ok=True)
        location = directory / (hashlib.sha256(key.encode()).hexdigest() + ".json")
        atomic_json(location, {"key": key, "result": result})
        self.state["phases"][key] = {
            "status": "done",
            "result_ref": {
                "path": location.relative_to(self.path.parent).as_posix(),
                "sha256": hashlib.sha256(location.read_bytes()).hexdigest(),
            },
        }
        self.save()
        return result

    def record_exploration(self, wave, failures):
        """Save the counters at entry to a wave that may need to run again."""
        key = str(wave)
        recovery = self.state.setdefault("matcher_recovery", {})
        errors = self.state.setdefault("exploration_failures", {})
        if failures:
            # Earlier waves may have recovered since the last attempt.
            recovery[key] = [
                self.state["dry_streak"], self.state["waves_run"],
                self.state["seeded_total"], list(self.state["missing_trials"]),
            ]
            errors[key] = {str(trial): error for trial, error in failures.items()}
        else:
            recovery.pop(key, None)
            errors.pop(key, None)
        self.save()

    def rewind_exploration(self):
        recovery = self.state["matcher_recovery"]
        wave = min(map(int, recovery))
        dry, waves, seeded, missing = recovery[str(wave)]
        self.advance(wave - 1, dry_streak=dry, waves_run=waves, seeded_total=seeded, missing_trials=missing)

    def advance(self, wave, **values):
        self.state.update(values, next_wave=wave + 1)
        self.save()

    def finish(self):
        self.state["finished"] = True
        self.save()


def recovery_status(root):
    root = Path(root)
    if not (root / "checkpoint.json").exists():
        return {"recoverable": False}
    try:
        state = json.loads((root / "checkpoint.json").read_text())
        if isinstance(state, dict) and state.get("finished"):
            return {"recoverable": False}
        checkpoint = Checkpoint(root, resume=True)
        arguments = json.loads((root / "resume_arguments.json").read_text())
        if not isinstance(arguments, dict) or not arguments.get("run_tag"):
            raise RecoveryBlocked("Saved launch settings are unavailable")
        return {"recoverable": True, "recovery_wave": checkpoint.state["next_wave"] + 1}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecoveryBlocked) as exc:
        return {"recoverable": False, "recovery_blocked": str(exc)}


def code_hash():
    """Fail closed on changed driver/tool behavior; no Motoro sources are modified."""
    digest = hashlib.sha256()
    root = Path(__file__).resolve().parents[1]
    resources = [*root.rglob("*.py"), *root.rglob("*.json")]
    for path in sorted(resources):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    import sys
    from importlib.metadata import version, PackageNotFoundError

    digest.update(sys.version.encode())
    from importlib.metadata import entry_points
    for entry in sorted(entry_points(group="memstara.knowledge_sources"), key=lambda item: item.name):
        digest.update(f"{entry.name}:{entry.value}:{entry.dist.version}".encode())
    for package in ("motoro", "litellm"):
        try:
            digest.update((package + version(package)).encode())
        except PackageNotFoundError:
            digest.update((package + ":unavailable").encode())
    return digest.hexdigest()
