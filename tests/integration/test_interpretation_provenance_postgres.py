# This test imports local code from ../../src/memstara/path_reporting.py and
# ../../src/memstara/mcp_servers/blackboard.py.
# Cases include "interpretation claim and submission preserve question identity" and "wrong
# question provenance is still rejected".
"""Real SQL must preserve provenance identity from claim through saved results."""

import json

import pytest

from memstara.knowledge_sources.okf.path_reporting import build
from memstara import path_reporting
from memstara.mcp_servers import blackboard as board

pytestmark = pytest.mark.integration


async def test_interpretation_claim_and_submission_preserve_question_identity(database, monkeypatch, tmp_path):
    plan = {
        'run_tag': 'provenance-run',
        path_reporting.KEY: path_reporting.VERSION,
        'books': {'hypothesis': ['okf'], 'interpreter': ['shared-shap']},
    }
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(plan))
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(config))
    provenance = {'run_tag': plan['run_tag'], 'trial': 0, 'question_id': 955}
    provenance['path_reporting'] = build(provenance, [], [], [])
    task_id = await database.fetchval(
        "INSERT INTO memstara_blackboard (run_tag, trial, question_id, task_type, status, evaluation) "
        "VALUES ($1, 0, 955, 'interpret', 'ready', $2::jsonb) RETURNING task_id",
        plan['run_tag'], json.dumps({'knowledge_provenance': provenance}),
    )
    claimed = json.loads(await board.claim_task('interpret', plan['run_tag'], 'interpret#1'))
    assert 'error' not in claimed, claimed
    assert claimed['question_id'] == 955
    assert claimed['path_provenance']['question_id'] == 955
    submitted = json.loads(await board.submit_result(
        task_id, worker='interpret#1', interpretation='Synthetic measured findings.',
    ))
    assert submitted.get('ok'), submitted
    saved = await database.fetchrow('SELECT * FROM memstara_results WHERE task_id=$1', task_id)
    assert saved['question_id'] == 955
    assert saved['run_tag'] == plan['run_tag']
    disclosure = json.loads(saved['evaluation'])['path_disclosure']['input']
    assert disclosure == claimed['path_provenance']


async def test_wrong_question_provenance_is_still_rejected(database, monkeypatch, tmp_path):
    plan = {'run_tag': 'provenance-run', path_reporting.KEY: path_reporting.VERSION,
            'books': {'hypothesis': ['okf'], 'interpreter': ['shared-shap']}}
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(plan))
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(config))
    await database.execute(
        "INSERT INTO memstara_blackboard (run_tag, trial, question_id, task_type, status, evaluation) "
        "VALUES ($1, 0, 955, 'interpret', 'ready', $2::jsonb)",
        plan['run_tag'], json.dumps({'knowledge_provenance': {
            'run_tag': plan['run_tag'], 'trial': 0, 'question_id': 999,
        }}),
    )
    with pytest.raises(ValueError, match='source identity mismatch'):
        await board.claim_task('interpret', plan['run_tag'], 'interpret#1')
    assert await database.fetchval('SELECT count(*) FROM memstara_results') == 0
