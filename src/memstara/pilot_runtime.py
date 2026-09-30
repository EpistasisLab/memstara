"""Opt-in pilot guards. No change to ordinary application runs or Motoro."""
import json
import math
import os
from pathlib import Path


class PilotBlocked(ValueError):
    pass


def policy():
    path = os.environ.get('MEMSTARA_PILOT_POLICY', '')
    return json.loads(Path(path).read_text()) if path else None


def content_attempts():
    return 1 if policy() else 2


def positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def reserve_request(kwargs):
    """Persist a conservative reservation BEFORE sending; never refund unknown calls.

    Reservation is an approved upper bound, not a provider invoice. Hosted GPU idle
    charges must be budgeted separately by the deployment owner.
    """
    p = policy()
    if not p:
        return kwargs
    from memstara.pipeline.io_audit import has_unobserved_request
    if has_unobserved_request():
        raise PilotBlocked('Previous provider attempt is unobserved; automatic replay is blocked')
    if kwargs.get('model', '').rsplit('/', 1)[-1] != p['model']:
        raise PilotBlocked('Provider model differs from the frozen pilot condition')
    usage_only = (p.get('billing_mode') == 'usage_only'
                  and p.get('authorization') == 'explicit_direct_run')
    if not usage_only and (not positive(p.get('request_reservation_usd'))
                           or not positive(p.get('attempt_budget_usd'))):
        raise PilotBlocked('Missing approved request or attempt reservation')
    payload_bytes = len(json.dumps({k: kwargs.get(k) for k in ('messages', 'tools')},
                                  ensure_ascii=False).encode())
    if payload_bytes > p['max_request_bytes']:
        raise PilotBlocked('Request exceeds the frozen input bound')
    path = Path(p['request_ledger'])
    # Single-threaded async callbacks perform no await in this critical section.
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    if len(rows) >= p['max_provider_requests']:
        raise PilotBlocked('Provider request count exhausted')
    if not usage_only:
        reserved = sum(row['reserved_usd'] for row in rows) + p['request_reservation_usd']
        if reserved > p['attempt_budget_usd'] + 1e-12:
            raise PilotBlocked('Attempt reservation budget exhausted')
    from memstara.pipeline.diagnostics import call_context
    context = call_context.get()
    stage = context[2] if context else ''
    report_stage = stage == 'report' or stage.startswith('report-retry')
    interpretation_stage = stage.startswith('interpret#')
    cap = (p.get('stage_max_output_tokens', {}).get('report', p['max_output_tokens'])
           if report_stage else p['max_output_tokens'])
    from memstara.pipeline.report_recovery import output_budget
    output_tokens = min(output_budget.get(), cap) if report_stage else p['max_output_tokens']
    if interpretation_stage:
        output_tokens = p.get('stage_max_output_tokens', {}).get('interpret', p['max_output_tokens'])
    record = {'max_output_tokens': output_tokens, 'ordinal': len(rows) + 1,
              'reserved_usd': None if usage_only else p['request_reservation_usd'],
              'billing_mode': 'usage_only' if usage_only else 'reserved',
              'request_bytes': payload_bytes, 'model': p['model']}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'a') as stream:
        stream.write(json.dumps(record) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    # Disable SDK-level retries. Any remaining upstream retry is still bounded by
    # this hook and the conservative ledger, including failed/ambiguous attempts.
    return {**kwargs, 'num_retries': 0, 'max_retries': 0,
            'max_tokens': output_tokens}
