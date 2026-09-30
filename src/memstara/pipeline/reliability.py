"""Run-local failure latch and host safeguards; never replay uncertain provider work."""
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from memstara.pipeline.checkpoint import atomic_json


_host_state = ContextVar('memstara_host_state', default=None)


class PipelineReliabilityError(RuntimeError):
    """A saved failure requires review before this run can continue."""


def check_run(root):
    state = _host_state.get()
    if state and time.time() - state['last_tick'] > 30:
        trip(root, 'host_suspended_or_event_loop_stalled')
    if (Path(root) / 'reliability_failure.json').exists():
        raise PipelineReliabilityError(
            'Run stopped after an infrastructure or provider failure; review the saved first error.')


def trip(root, reason, detail=None):
    path = Path(root) / 'reliability_failure.json'
    if not path.exists():
        atomic_json(path, {'reason': reason, 'recorded_at': time.time(),
                           'detail': detail or {}, 'automatic_replay': False})


def record_provider_failure(exc):
    from memstara.pipeline.diagnostics import call_context
    from memstara.pipeline.io_audit import error_info
    context = call_context.get()
    if context:
        trip(context[0], 'provider_call_failed', error_info(exc))


async def before_provider(kwargs):
    from memstara.pipeline.diagnostics import call_context
    context = call_context.get()
    if not context:
        return
    root = context[0]
    check_run(root)
    endpoint = kwargs.get('api_base') or kwargs.get('base_url')
    if not endpoint:
        return
    parsed = urlsplit(str(endpoint))
    if not parsed.hostname:
        raise PipelineReliabilityError('Provider endpoint has no hostname')
    # No model call or authenticated HTTP request: catch DNS outages before
    # recording a paid/possibly delivered request. Bound even a stalled resolver.
    try:
        await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)), 5)
    except Exception as exc:
        from memstara.pipeline.io_audit import error_info
        trip(root, 'provider_dns_unavailable', error_info(exc))
        raise


async def watch_host(root, owner, inhibitor=None, *, interval=2, max_gap=30, clock=time.time):
    previous = clock()
    while True:
        await asyncio.sleep(interval)
        now = clock()
        reason = None
        if now - previous > max_gap:
            reason = 'host_suspended_or_event_loop_stalled'
        elif inhibitor is not None and inhibitor.returncode is not None:
            reason = 'sleep_inhibitor_exited'
        if reason:
            trip(root, reason)
            owner.cancel(reason)
            return
        previous = now
        state = _host_state.get()
        if state is not None:
            state['last_tick'] = now


@asynccontextmanager
async def execution_guard(root):
    """Prevent idle sleep on macOS; fail closed after forced sleep or suspension.

    caffeinate cannot guarantee prevention of lid-close/forced sleep. The watchdog
    detects scheduling gaps and cancels uncertain work instead of resuming it.
    """
    root = Path(root)
    check_run(root)
    inhibitor = monitor = None
    token = _host_state.set({'last_tick': time.time()})
    try:
        if sys.platform == 'darwin':
            inhibitor = await asyncio.create_subprocess_exec(
                '/usr/bin/caffeinate', '-i', '-s', '-w', str(os.getpid()),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            await asyncio.sleep(.05)
            if inhibitor.returncode is not None:
                trip(root, 'sleep_inhibitor_start_failed')
                check_run(root)
        atomic_json(root / 'host_guard.json', {
            'idle_sleep_inhibited': inhibitor is not None,
            'forced_sleep_detection': True, 'max_scheduling_gap_seconds': 30,
            'limitation': 'Lid-close, forced sleep, shutdown and network outages cannot be prevented.'})
        monitor = asyncio.create_task(watch_host(root, asyncio.current_task(), inhibitor))
        try:
            yield
        except asyncio.CancelledError:
            check_run(root)
            raise
    finally:
        _host_state.reset(token)
        if monitor:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        if inhibitor and inhibitor.returncode is None:
            try:
                inhibitor.terminate()
            except ProcessLookupError:
                pass
            await inhibitor.wait()


def check_study(directory, rows):
    """A failure trips the study circuit. A new invocation cannot bypass it."""
    directory = Path(directory)
    if (directory / 'STOP').exists():
        raise PipelineReliabilityError('Study explicitly stopped; automatic continuation is disabled')
    failed = [r['attempt_id'] for r in rows if r['status'] in ('failed', 'cancelled', 'interrupted')]
    if failed:
        atomic_json(directory / 'study_blocked.json', {
            'reason': 'prior_attempt_not_completed', 'attempt_ids': failed,
            'automatic_replay': False})
        raise PipelineReliabilityError('Prior attempt failed or was stopped; review before preparing a new study')
