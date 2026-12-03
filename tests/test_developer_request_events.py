# This test imports local code from ../viewer/api/developer.py.
# Cases include "request pagination receipts and boundaries" and "continuation reviews are scoped
# paginated and redacted".
# Some cases replace developer.execution with test doubles; follow those substitutions when
# interpreting the assertions.
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'viewer/api'))
import developer


def test_request_pagination_receipts_and_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(developer, 'execution', AsyncMock(return_value={'calls':[{'run_id':'run'}]}))
    monkeypatch.setattr(developer.run_artifacts, 'directory_for', lambda tag: tmp_path)
    body = json.dumps({'run_id':'run','request_id':'req','payload':{'messages':['exact'], 'api_key':'private'}}).encode()
    (tmp_path/'input.json').write_bytes(body)
    ref = {'path':'input.json','sha256':hashlib.sha256(body).hexdigest()}
    lines = [{'run_id':'other','request_id':'foreign'}]+[{'run_id':'run','request_id':'req','event':'input_saved','evidence':ref} for _ in range(51)]
    (tmp_path/'request_events.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in lines))
    first = asyncio.run(developer.request_events('tag','run'))
    assert len(first['events'])==50
    second = asyncio.run(developer.request_events('tag','run',first['next_offset']))
    assert len(second['events'])==1 and second['next_offset'] is None
    detail = asyncio.run(developer.request_events('tag','run',first['events'][0]['offset'],True))
    receipt = detail['events'][0]['receipts']['evidence']
    assert receipt['status']=='verified' and receipt['record']['payload']['messages']==['exact']
    assert 'private' not in json.dumps(receipt)
    (tmp_path/'input.json').write_text('{}')
    assert asyncio.run(developer.request_events('tag','run',first['events'][0]['offset'],True))['events'][0]['receipts']['evidence']['status']=='unavailable_or_invalid'
    with pytest.raises(HTTPException): asyncio.run(developer.request_events('tag','other'))
    with pytest.raises(HTTPException): asyncio.run(developer.request_events('tag','run',0,True))


def test_missing_and_partial_ledgers_are_visible(tmp_path,monkeypatch):
    monkeypatch.setattr(developer,'execution',AsyncMock(return_value={'calls':[{'run_id':'run'}]}))
    monkeypatch.setattr(developer.run_artifacts,'directory_for',lambda tag:tmp_path)
    assert asyncio.run(developer.request_events('tag','run'))['coverage']=='request_ledger_not_recorded'
    (tmp_path/'request_events.jsonl').write_text('{')
    assert asyncio.run(developer.request_events('tag','run'))['coverage']=='incomplete_or_invalid_ledger_line'


def test_continuation_reviews_are_scoped_paginated_and_redacted(tmp_path, monkeypatch):
    monkeypatch.setattr(developer.run_artifacts, 'directory_for', lambda tag: tmp_path)
    assert asyncio.run(developer.continuation_events('tag'))['coverage'] == 'no_review_records'
    folder = tmp_path / 'continuation_review'
    folder.mkdir()
    for i in range(52):
        (folder / f'{i}.json').write_text(json.dumps({'event_id':str(i), 'at':f'{i:03}',
            'identity':{'run_tag':'tag', 'wave':0 if i < 51 else 1}, 'event':'mapping_started', 'api_key':'SECRET'}))
    page = asyncio.run(developer.continuation_events('tag', 1))
    assert page['total'] == 51 and len(page['events']) == 50 and page['next_offset'] == 50
    assert 'SECRET' not in json.dumps(page)
    assert len(asyncio.run(developer.continuation_events('tag', 1, 50))['events']) == 1
    assert asyncio.run(developer.continuation_events('tag', 2))['total'] == 1
