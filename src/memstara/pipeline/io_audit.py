"""Durable, run-local I/O journal. Credentials are excluded; cohort rows stay local."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from enum import Enum
import json
import os
from pathlib import Path
import re
import uuid

_scope = ContextVar('memstara_io_scope', default=None)
_SECRET = re.compile(r'^(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|'
                     r'password|secret|cookie|headers)$', re.I)
_REQUEST_FIELDS = ('model', 'messages', 'tools', 'tool_choice', 'response_format', 'temperature',
                   'top_p', 'max_tokens', 'max_completion_tokens', 'seed', 'stop', 'stream',
                   'reasoning_effort', 'extra_body', 'parallel_tool_calls')


def serializable(value):
    if isinstance(value, (datetime, uuid.UUID, Path)):
        return str(value)
    if isinstance(value, Enum):
        return serializable(value.value)
    if hasattr(value, 'model_dump'):
        value = value.model_dump(mode='json')
    if isinstance(value, dict):
        return {str(k): '[REDACTED]' if _SECRET.match(str(k)) else serializable(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [serializable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f'Unsupported audit value: {type(value).__name__}')


def step_records(steps):
    """Export explicit public ORM fields; never serialize lazy DB relationships."""
    fields = ('id', 'run_id', 'sequence', 'iteration', 'phase', 'input', 'output',
              'llm_call', 'tool_call', 'started_at', 'completed_at')
    return [{key: getattr(step, key) for key in fields} for step in steps]


def emit(root, event, operation_id, *, identity=None, payload=None):
    """Persist before returning; a disk failure must not silently masquerade as a trace."""
    directory = Path(root) / 'io'
    directory.mkdir(parents=True, exist_ok=True)
    record = {'version': 1, 'event': event, 'operation_id': operation_id,
              'timestamp': datetime.now(UTC).isoformat(),
              **(identity or {}), 'payload': serializable(payload)}
    data = (json.dumps(record, ensure_ascii=False) + '\n').encode('utf-8')
    # Each write is synchronous and contains one complete record. No await can interleave it.
    fd = os.open(directory / 'events.jsonl', os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'ab') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def error_info(exc):
    # Exception strings can embed credentials or HTTP headers. Preserve safe diagnostics only.
    result = {'type': type(exc).__name__, 'status_code': getattr(exc, 'status_code', None),
              'errno': getattr(exc, 'errno', None)}
    chain, seen = [], {id(exc)}
    cause = exc.__cause__ or exc.__context__
    while cause is not None and id(cause) not in seen and len(chain) < 8:
        seen.add(id(cause))
        chain.append({'type': type(cause).__name__, 'status_code': getattr(cause, 'status_code', None),
                      'errno': getattr(cause, 'errno', None)})
        cause = cause.__cause__ or cause.__context__
    if chain:
        result['causes'] = chain
    return result


@contextmanager
def service_scope(model, messages):
    from memstara.pipeline.diagnostics import call_context
    context = call_context.get()
    if context is None:
        yield None
        return
    root, run_id, stage = context
    state = {'root': root, 'identity': {'run_id': run_id, 'stage': stage},
             'id': str(uuid.uuid4()), 'pending': {}}
    emit(root, 'llm_service_input', state['id'], identity=state['identity'],
         payload={'model': model, 'messages': messages})
    token = _scope.set(state)
    try:
        yield state
    except BaseException as exc:
        emit(root, 'llm_service_error', state['id'], identity=state['identity'], payload=error_info(exc))
        raise
    finally:
        # An unmatched attempt is explicitly unknown, never relabeled as a successful response.
        for request_id in state['pending'].values():
            emit(root, 'provider_unobserved', request_id, identity=state['identity'],
                 payload={'reason': 'No response observed before service exit: failed, cancelled or retried.'})
        _scope.reset(token)


def service_output(state, result):
    if state:
        emit(state['root'], 'llm_service_output', state['id'], identity=state['identity'], payload=result)


def has_unobserved_request():
    state = _scope.get()
    return bool(state and state['pending'])


def provider_input(kwargs):
    state = _scope.get()
    if not state:
        return
    key = kwargs.get('litellm_call_id') or 'unspecified'
    if key in state['pending']:
        emit(state['root'], 'provider_unobserved', state['pending'][key], identity=state['identity'],
             payload={'reason': 'A retry began without an observed response for this attempt.'})
    request_id = str(uuid.uuid4())
    state['pending'][key] = request_id
    emit(state['root'], 'provider_input', request_id, identity=state['identity'],
         payload={key: kwargs[key] for key in _REQUEST_FIELDS if key in kwargs})


def provider_output(kwargs, response):
    state = _scope.get()
    if not state:
        return
    key = kwargs.get('litellm_call_id') or 'unspecified'
    request_id = state['pending'].pop(key, None)
    if request_id is None:
        # A callback mismatch must be visible to the integrity check.
        request_id = str(uuid.uuid4())
    emit(state['root'], 'provider_output', request_id, identity=state['identity'], payload=response)


def audit(root):
    """Pair persisted inputs/outputs and expose interrupted or malformed records."""
    path = Path(root) / 'io/events.jsonl'
    records, issues = [], []
    if path.exists():
        for line_number, line in enumerate(path.read_text().splitlines(), 1):
            try:
                record = json.loads(line)
                if not isinstance(record, dict) or not all(k in record for k in ('event', 'operation_id')):
                    raise ValueError('Invalid event')
                records.append(record)
            except (ValueError, TypeError):
                issues.append(f'Malformed journal record at line {line_number}')
    else:
        issues.append('No I/O journal')
    operations = {}
    for record in records:
        operations.setdefault(record['operation_id'], []).append(record['event'])
        if isinstance(record.get('payload'), dict) and record['payload'].get('steps_unavailable'):
            issues.append(f"{record['operation_id']}: agent steps could not be exported")
    for key, events in operations.items():
        inputs = [e for e in events if e.endswith('_input')]
        outputs = [e for e in events if e.endswith(('_output', '_error', '_unobserved'))]
        if len(inputs) != 1 or len(outputs) != 1:
            issues.append(f'{key}: expected one input and one terminal record, got {events}')
        if 'provider_unobserved' in events:
            issues.append(f'{key}: provider response unavailable')
    manifest = Path(root) / 'execution.json'
    if manifest.exists():
        calls = json.loads(manifest.read_text()).get('calls', [])
        for call in calls:
            stage_inputs = [r for r in records if r['event'] == 'stage_input'
                            and r.get('seq') == call['seq']]
            if len(stage_inputs) != 1:
                issues.append(f"Stage {call['seq']}: missing or duplicate input record")
            if call.get('execution_kind') != 'deterministic' and call.get('status') == 'completed':
                provider_records = [r for r in records if r['event'] == 'provider_output'
                                    and r.get('run_id') == call.get('run_id')]
                if not provider_records:
                    issues.append(f"Stage {call['seq']}: no provider response recorded")
    result = {'version': 1, 'complete': bool(records) and not issues,
              'record_count': len(records), 'operation_count': len(operations), 'issues': issues,
              'scope': ('Application-level messages, SDK provider responses, stage and tool I/O; '
                        'excludes credentials and raw HTTP transport.')}
    from memstara.pipeline.checkpoint import atomic_json
    atomic_json(Path(root) / 'io_audit.json', result)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Check a run-local input/output journal for missing records.')
    parser.add_argument('run_directory', type=Path)
    arguments = parser.parse_args()
    summary = audit(arguments.run_directory)
    print(json.dumps(summary, indent=2))
    raise SystemExit(0 if summary['complete'] else 1)
