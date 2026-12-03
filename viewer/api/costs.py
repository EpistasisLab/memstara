# To trace how this module is used, follow its import in main.py and telemetry_totals.py.
# For concrete inputs and expected outcomes, see ../../tests/test_motoro_records.py and
# ../../tests/test_workspace_cost.py.
"""Workspace cost estimates from distinct, explicitly scoped Motoro run IDs."""
import asyncio
import uuid
from datetime import UTC, datetime
from fastapi import HTTPException
from db import pools
import run_artifacts
import math

SQL = """
SELECT r.id, r.status, r.cost_estimate,
       COALESCE(r.started_at, (SELECT MIN(s.started_at) FROM run_steps s WHERE s.run_id=r.id)) AS started_at,
       r.completed_at, r.last_heartbeat_at,
       (r.token_usage->>'prompt_tokens' IS NOT NULL
        AND r.token_usage->>'completion_tokens' IS NOT NULL) AS tokens_recorded,
       COALESCE((r.token_usage->>'prompt_tokens')::bigint, 0)
       + COALESCE((r.token_usage->>'completion_tokens')::bigint, 0) AS tokens
FROM agent_runs r WHERE r.id = ANY($1::uuid[])
"""


def summarize(ids, rows, missing_archives=0):
    by_id = {str(row['id']): row for row in rows}
    total = 0.0
    missing = 0
    pending = 0
    for run_id in ids:
        row = by_id.get(str(run_id))
        if row is None:
            missing += 1
            continue
        cost = row['cost_estimate']
        # Motoro can record zero when pricing is unknown. Do not call it free.
        if (cost is None or not math.isfinite(float(cost)) or float(cost) < 0
                or (float(cost) == 0 and not row.get('ledger_verified')
                    and (row['tokens'] > 0 or not row.get('tokens_recorded', True)))):
            missing += 1
        else:
            total += float(cost)
            if row.get('pricing_incomplete'):
                missing += 1
        if row['status'] not in ('completed', 'failed', 'cancelled'):
            pending += 1
    return {'usd': total, 'currency': 'USD', 'estimated': True,
            'status': 'partial' if missing or pending or missing_archives else 'complete',
            'agent_runs': len(ids), 'missing_costs': missing, 'pending_runs': pending,
            'missing_archives': missing_archives,
            'updated_at': datetime.now(UTC).isoformat()}


def with_ledgers(rows, tags):
    """Prefer measured request receipts; keep unknown attempts in partial totals."""
    from cost_details import details
    grouped = {}
    expected = {}
    for tag in tags:
        directory = run_artifacts.directory_for(tag)
        if directory is None or not (directory / 'cost_ledger.jsonl').exists():
            continue
        archive = run_artifacts.lookup(tag) or {}
        saved_calls = run_artifacts.read_json(directory / 'runs.json')
        calls = saved_calls if isinstance(saved_calls, list) else archive.get('calls', [])
        for call in calls:
            expected[str(call.get('run_id'))] = call.get('llm_requests') or 0
        try:
            result = details(tag)
        except (HTTPException, OSError, ValueError):
            continue
        for receipt in result['records']:
            key = receipt.get('agent_run_id')
            if key:
                grouped.setdefault(key, {})[receipt['id']] = receipt
    updated = []
    for original in rows:
        row = dict(original)
        receipts = list(grouped.get(str(row['id']), {}).values())
        if receipts:
            known = [r for r in receipts if r.get('usd') is not None]
            row['cost_estimate'] = sum(r['usd'] for r in known) if known else None
            row['pricing_incomplete'] = len(known) != len(receipts) or len(receipts) < expected.get(str(row['id']),0)
            row['ledger_verified'] = not row['pricing_incomplete']
        updated.append(row)
    return updated


async def workspace_cost(run_tags):
    tags = sorted(set(run_tags))
    if any(not tag.strip() or len(tag) > 180 for tag in tags):
        raise HTTPException(400, 'Execution IDs must be nonempty and at most 180 characters')
    async def read(conn, ids):
        return await conn.fetch(SQL, list(ids))
    try:
        async with asyncio.timeout(4):
            from continuations import tags as history_tags
            histories = await asyncio.to_thread(lambda: [history_tags(tag) for tag in tags])
            all_tags = list(dict.fromkeys(t for history in histories for t in history))
            archives = await asyncio.to_thread(
                lambda: {t: run_artifacts.lookup(t, include_reports=False) for t in all_tags}
            )
            def references(history):
                return {uuid.UUID(call['run_id']) for t in history
                        for call in (archives[t] or {}).get('calls', []) if call.get('run_id')}
            execution_ids = [references(history) for history in histories]
            ids = set().union(*execution_ids)
            rows = await pools.guarded('core', lambda conn: read(conn, ids), None) if ids else []
            if rows is None:
                raise HTTPException(503, 'Cost records are temporarily unavailable')
            result = summarize(ids, rows, sum(a is None for a in archives.values()))
            # The header and its breakdown share one Motoro query/snapshot.
            executions = [{'run_tag': tag, 'run_tags': history, **summarize(refs, rows, sum(archives[t] is None for t in history)),
                           'updated_at': result['updated_at']}
                          for tag, refs, history in zip(tags, execution_ids, histories, strict=True)]
            return {**result, 'run_tags': tags, 'scope': 'latest_experiment_including_continuations',
                    'executions': executions,
                    'shared_agent_runs': sum(map(len, execution_ids)) - len(ids)}
    except TimeoutError:
        raise HTTPException(503, 'Cost lookup timed out') from None
    except ValueError:
        raise HTTPException(503, 'Execution cost references are incomplete') from None
