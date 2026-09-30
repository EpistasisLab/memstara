"""Report-only recovery with more output space and unchanged reasoning/skills."""
import json
import os
from contextvars import ContextVar
from pathlib import Path

output_budget = ContextVar('memstara_report_output_budget', default=32768)


def truncated(stage, budget):
    config = os.environ.get('MEMSTARA_RUN_CONFIG')
    if not config:
        return False
    path = Path(config).parent / 'io/events.jsonl'
    if not path.exists():
        return False
    responses = []
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if event.get('stage') == stage and event.get('event') == 'provider_output':
            responses.append(event['payload'])
    if not responses:
        return False
    response = responses[-1]
    return (any(c.get('finish_reason') == 'length' for c in response.get('choices', []))
            or (response.get('usage') or {}).get('completion_tokens', 0) >= budget)


def record(attempt, stage, budget, status):
    config = os.environ.get('MEMSTARA_RUN_CONFIG')
    if not config:
        return
    import time
    path = Path(config).parent / 'report_recovery.jsonl'
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'attempt': attempt, 'stage': stage, 'max_output_tokens': budget,
                                 'status': status, 'at': time.time()}) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
