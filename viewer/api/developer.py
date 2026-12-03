# To trace how this module is used, follow its import in main.py.
# For concrete inputs and expected outcomes, see ../../tests/test_developer_trace.py and
# ../../tests/test_developer_request_events.py.
"""Read-only, execution-scoped developer inspection; payloads load on demand."""

import asyncio
import json
import uuid
from fastapi import HTTPException
from db import pools
import run_artifacts
from loop_history import call_loops


async def continuation_events(tag, loop=None, offset=0):
    from hypothesis_audit import confined, safe

    def read_events():
        root = run_artifacts.directory_for(tag)
        if root is None:
            raise HTTPException(404, "Execution archive not found")
        folder = confined(root, 'continuation_review')
        rows = []
        if folder.exists():
            for item in folder.glob('*.json'):
                path = confined(root, 'continuation_review/' + item.name)
                value = json.loads(path.read_text())
                identity = value.get('identity', {})
                if identity.get('run_tag', tag) != tag:
                    raise HTTPException(409, "Recovery event execution mismatch")
                if loop is None or identity.get('wave') == loop - 1:
                    rows.append(value)
        rows.sort(key=lambda r: (r['at'], r['event_id']))
        return {'run_tag': tag, 'loop': loop, 'total': len(rows),
                'events': safe(rows[offset:offset + 50]),
                'next_offset': offset + 50 if offset + 50 < len(rows) else None,
                'coverage': 'recorded_events_only' if rows else 'no_review_records'}
    return await asyncio.to_thread(read_events)


async def execution(tag, loop=None):
    artifact = await asyncio.to_thread(run_artifacts.lookup, tag, include_reports=False)
    if not artifact:
        raise HTTPException(404, "Execution archive not found")
    calls = [c for c in call_loops(artifact.get("calls", [])) if loop is None or c["loop"] == loop]
    from hypothesis_audit import safe
    calls = [safe({**c, **run_artifacts.identity(artifact.get('config') or {}, c['loop'])})
             for c in calls]
    return {
        "run_tag": tag,
        "loop": loop,
        "calls": calls,
        "pipeline": artifact.get("pipeline"),
        "note": "Recorded invocations, not a complete network trace. Select a call to inspect stored steps.",
    }


async def steps(tag, run_id, offset=0, detail=False):
    archive = await execution(tag)
    if not any(c.get("run_id") == str(run_id) for c in archive["calls"]):
        raise HTTPException(404, "Invocation does not belong to this execution")

    # Metadata lists never transfer model/tool payloads. Full payloads are fetched
    # one step at a time, after an explicit selection, and are not logged here.
    async def read(conn):
        if detail:
            rows = await conn.fetch(
                """SELECT row_to_json(s)::text AS record FROM run_steps s
                WHERE run_id=$1 ORDER BY sequence ASC, id ASC
                OFFSET $2 LIMIT 1""",
                uuid.UUID(str(run_id)),
                offset,
            )
            from motoro_records import redacted
            from hypothesis_audit import safe
            return [safe(redacted(json.loads(r["record"]))) for r in rows]
        rows = await conn.fetch(
            """SELECT id, sequence, iteration, phase, started_at, completed_at FROM run_steps
            WHERE run_id=$1 ORDER BY sequence ASC, id ASC
            OFFSET $2 LIMIT 51""",
            uuid.UUID(str(run_id)),
            offset,
        )
        return [dict(r) for r in rows]

    try:
        async with asyncio.timeout(10):
            records = await pools.guarded("core", read, None)
    except TimeoutError:
        raise HTTPException(503, "Trace read timed out; retry is safe") from None
    if records is None:
        raise HTTPException(503, "Trace database unavailable")
    return {
        "run_tag": tag,
        "run_id": str(run_id),
        "offset": offset,
        "steps": records[:50],
        "next_offset": offset + 50 if len(records) > 50 else None,
    }


async def request_events(tag, run_id, offset=0, detail=False):
    """Page the append-only request ledger by byte cursor; verify payload receipts."""
    from pathlib import Path
    import hashlib
    from hypothesis_audit import safe, confined
    from motoro_records import redacted
    archive = await execution(tag)
    if not any(c.get('run_id') == str(run_id) for c in archive['calls']):
        raise HTTPException(404, 'Invocation does not belong to this execution')

    def read():
        root = run_artifacts.directory_for(tag)
        if root is None:
            raise HTTPException(404, 'Execution archive not found')
        root = Path(root)
        ledger = confined(root, 'request_events.jsonl')
        result = []
        if not ledger.exists():
            return {'events': [], 'next_offset': None, 'coverage': 'request_ledger_not_recorded'}
        with ledger.open('rb') as stream:
            stream.seek(offset)
            scanned = 0
            while scanned < 2000:
                cursor = stream.tell()
                raw = stream.readline()
                if not raw:
                    return {'events': result, 'next_offset': None, 'coverage': 'recorded_events_only'}
                scanned += 1
                try:
                    row = json.loads(raw)
                except ValueError:
                    # Partial append is not a complete event. Make the gap visible.
                    return {'events': result, 'next_offset': None, 'coverage': 'incomplete_or_invalid_ledger_line'}
                if row.get('run_id') != str(run_id):
                    if detail:
                        raise HTTPException(404, 'Event does not belong to this invocation')
                    continue
                item = {'offset': cursor, 'event': safe(redacted(row))}
                if detail:
                    receipts = {}
                    for key in ('evidence', 'input_evidence', 'output_evidence', 'failure_evidence'):
                        ref = row.get(key)
                        if not isinstance(ref, dict):
                            continue
                        try:
                            path = confined(root, ref.get('path'))
                            data = path.read_bytes()
                            if hashlib.sha256(data).hexdigest() != ref.get('sha256'):
                                raise ValueError('Evidence hash mismatch')
                            payload = json.loads(data)
                            if payload.get('run_id') != str(run_id) or payload.get('request_id') != row.get('request_id'):
                                raise ValueError('Evidence identity mismatch')
                            receipts[key] = {'status': 'verified', 'record': safe(redacted(payload))}
                        except (ValueError, OSError, TypeError):
                            receipts[key] = {'status': 'unavailable_or_invalid', 'record': None}
                    item['receipts'] = receipts
                result.append(item)
                if detail or len(result) == 50:
                    return {'events': result, 'next_offset': None if detail else stream.tell(), 'coverage': 'recorded_events_only'}
            return {'events': result, 'next_offset': stream.tell(), 'coverage': 'recorded_events_only'}
    data = await asyncio.to_thread(read)
    return {'run_tag': tag, 'run_id': str(run_id), **data}
