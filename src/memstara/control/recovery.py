# To trace how this module is used, follow its import in history.py and service.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_history_clear.py and
# ../../../tests/test_control_recovery.py.
"""Recover ownership after a control-service restart without trusting a recycled PID."""

import json
import copy
from functools import lru_cache
import os
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from memstara.pipeline.checkpoint import atomic_json


_record_cache: ContextVar[dict | None] = ContextVar("control_record_cache", default=None)


@contextmanager
def record_snapshot():
    """Share disk discovery within one response, never across requests or threads."""
    token = _record_cache.set({})
    try:
        yield
    finally:
        _record_cache.reset(token)


@lru_cache(maxsize=1024)
def _record_version(content: bytes):
    return json.loads(content)


# For a worked input to records(), see test_snapshot_is_thread_local_and_cleared_after_error in
# ../../../tests/test_control_record_snapshot.py.
def records(root: Path):
    cache = _record_cache.get()
    key = root.resolve()
    if cache is not None and key in cache:
        return cache[key]
    found = []
    # A valid ownership record defines a run boundary. Descendants are that
    # run's artifacts, not additional executions. Archive wrapper directories
    # are still traversed; malformed records do not hide nested valid records.
    for directory, subdirectories, filenames in os.walk(root, followlinks=False):
        if "control_record.json" not in filenames:
            continue
        path = Path(directory) / "control_record.json"
        try:
            # Same-size writes can share timestamps on coarse filesystems.
            # Cache parsing by content; the request snapshot still scans once.
            record = copy.deepcopy(_record_version(path.read_bytes()))
            if isinstance(record, dict):
                found.append((path, record))
                subdirectories[:] = []
        except (OSError, ValueError):
            continue
    found.sort(key=lambda item: item[0], reverse=True)
    if cache is not None:
        cache[key] = found
    return found


# A PID can be reused. Recovery also needs to identify which process currently owns it.
def identity(pid: int) -> str:
    try:
        return subprocess.check_output(
            ["ps", "-p", str(pid), "-o", "lstart=", "-o", "command="], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except subprocess.CalledProcessError:
        return ""


class RecoveredProcess:
    def __init__(self, record: dict):
        self.record = record

    def poll(self):
        current = identity(self.record["pid"])
        expected = self.record.get("process_identity")
        if current and expected and current == expected:
            return None
        try:
            root = Path(self.record["run_dir"])
            status_path = root / ("report_status.json" if self.record.get("report_only") else "pipeline_status.json")
            status = json.loads(status_path.read_text())
            terminal = (
                {"completed"}
                if self.record.get("report_only")
                else {"completed", "completed_with_skips", "no_findings"}
            )
            return 0 if status.get("status") in terminal else 1
        except (OSError, ValueError):
            return 1

    def send_signal(self, signal):
        if self.poll() is not None:
            raise RuntimeError("The original pipeline process is no longer running")
        os.kill(self.record["pid"], signal)


def save_record(record: dict):
    data = {k: v for k, v in record.items() if k != "popen"}
    path = Path(data["run_dir"]) / "control_record.json"
    atomic_json(path, data)


# For a worked input to recover(), see test_completed_run_survives_control_restart in
# ../../../tests/test_control_recovery.py.
def recover(root: Path, pipeline_id=None):
    live, finished = [], []
    for path, saved in records(root):
        try:
            record = dict(saved)
            if record.get("pipeline_id") != pipeline_id:
                continue
            record["run_dir"] = str(path.parent.resolve())
            if record.get("exit_code") is not None:
                finished.append(record)
                continue
            process = RecoveredProcess(record)
            code = process.poll()
            if code is None:
                live.append({**record, "popen": process})
            else:
                finished.append({**record, "exit_code": code})
        except (OSError, ValueError, KeyError):
            continue
    if len(live) > 1:
        raise RuntimeError("Multiple surviving pipelines detected; refusing ambiguous ownership")
    return (live[0] if live else None), finished[:10]
