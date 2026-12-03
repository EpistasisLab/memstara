# This test imports local code from ../../src/memstara/blackboard.py and
# ../../src/memstara/pipeline/llm.py.
# Cases include "schema reapplication preserves data" and "live assignment survives missing
# history and duplicate claim".
# Some cases replace runner.get_run and runner.get_run_steps with test doubles; follow those
# substitutions when interpreting the assertions.
"""Database schema, claim concurrency and measured-result persistence contracts."""

import asyncio
import json
import uuid

import pytest

from memstara.blackboard import BoardBusy, SCHEMA, run_lock
from memstara.mcp_servers import blackboard as board
from memstara.mcp_servers.ml import train_and_score

pytestmark = pytest.mark.integration


async def create(run="test-run", trial=0):
    result = json.loads(
        await board.create_task(run, trial, "synthetic", "Signal predicts outcome", ["signal"], "outcome")
    )
    assert "error" not in result, result
    return result["task_id"]


async def test_schema_reapplication_preserves_data(database):
    task = await create()
    await database.execute(SCHEMA)
    assert await database.fetchval("SELECT count(*) FROM memstara_blackboard WHERE task_id=$1", task) == 1


async def test_concurrent_claims_are_unique_and_scoped(database):
    expected = {await create(trial=i) for i in range(5)}
    other = await create("other-run")
    claims = await asyncio.gather(*(board.claim_task("data", "test-run", f"worker-{i}") for i in range(8)))
    claimed = [json.loads(item)["task_id"] for item in claims if json.loads(item).get("task_id")]
    assert len(claimed) == len(set(claimed)) == 5
    assert set(claimed) == expected
    assert json.loads(await board.claim_task("data", "other-run", "other"))["task_id"] == other


async def test_run_lock_is_exclusive_and_released(database):
    async with run_lock("exclusive"):
        with pytest.raises(BoardBusy):
            async with run_lock("exclusive"):
                pytest.fail("Two drivers acquired the same run")
    async with run_lock("exclusive"):
        pass


async def test_pipeline_persists_measured_evidence_and_checks_ownership(database, tmp_path):
    subset = tmp_path / "subset.csv"
    subset.write_text("signal,outcome\n" + "".join(f"{i % 10},{int(i % 10 > 4)}\n" for i in range(80)))
    task = await create()
    assert json.loads(await board.claim_task("data", "test-run", "data-worker"))["task_id"] == task
    rejected = json.loads(
        await board.submit_result(task, subset_path=str(subset), columns_used=["signal"], worker="wrong")
    )
    assert "error" in rejected
    assert json.loads(
        await board.submit_result(task, subset_path=str(subset), columns_used=["signal"], worker="data-worker")
    )["ok"]
    assert json.loads(await board.claim_task("ml", "test-run", "ml-worker"))["task_id"] == task
    measured = json.loads(train_and_score(str(subset), "outcome"))
    assert "error" not in measured, measured
    assert json.loads(await board.submit_result(task, auc=0.123, model="fabricated", worker="ml-worker"))["ok"]
    claimed = json.loads(await board.claim_task("interpret", "test-run", "interpreter"))
    assert claimed["auc"] == measured["auc"]
    assert claimed["model"] == measured["model"]
    assert claimed["evaluation"]["explanation"]["shap"]["method"] == "XGBoost TreeSHAP"
    assert json.loads(await board.submit_result(task, interpretation="Synthetic result", worker="interpreter"))["ok"]
    result = json.loads(await board.read_results("test-run"))
    assert result["count"] == 1
    assert result["results"][0]["evaluation"]["seed"] == 42


@pytest.mark.parametrize("echoed_importance", [
    "LAB__CD4 ABS # 0.115; other features follow",
    "Holdout permutation AUC drop: signal = 0.0600",
    '{"wrong_feature": 1}',
])
async def test_interpretation_only_updates_its_own_results(database, echoed_importance):
    task = await create()
    await database.execute(
        """UPDATE memstara_blackboard SET task_type='interpret', status='in_progress',
           claimed_by='interpret#1', subset_path='original.csv', columns_used='["signal"]',
           columns_missing='["missing"]', auc=0.75, model='original', feature_importance='{"signal": 0.3}'
           WHERE task_id=$1""", task,
    )
    reply = json.loads(await board.submit_result(
        task, worker="interpret#1", interpretation="Measured result", limitations="Small sample",
        subset_path="other.csv", columns_used=["wrong"], columns_missing=[],
        auc=0.99, model="wrong", feature_importance=echoed_importance,
    ))
    assert reply.get("status") == "done", reply
    for table in ("memstara_blackboard", "memstara_results"):
        row = await database.fetchrow(f"SELECT * FROM {table} WHERE task_id=$1", task)
        assert row["interpretation"] == "Measured result"
        assert json.loads(row["evaluation"])["interpretation_limitations"] == "Small sample"
        assert json.loads(row["feature_importance"]) == {"signal": 0.3}
        assert json.loads(row["columns_used"]) == ["signal"]
        assert json.loads(row["columns_missing"]) == ["missing"]
        assert (row["auc"], row["model"]) == (0.75, "original")
    assert await database.fetchval("SELECT subset_path FROM memstara_blackboard WHERE task_id=$1", task) == "original.csv"


async def test_proposal_final_reconciliation_uses_local_stage_evidence(database, tmp_path, monkeypatch):
    from memstara.experiment_registry import reconcile
    from motoro import runner

    async def forbidden(*args, **kwargs):
        raise AssertionError("Proposal adapter IDs are not Motoro agent runs")
    monkeypatch.setattr(runner, 'get_run', forbidden)
    monkeypatch.setattr(runner, 'get_run_steps', forbidden)
    config = {'run_tag': 'proposal-registry', 'mode': 'proposal', 'planning_adapter': 'proposal_v1',
              'empirical_evaluation': {'status': 'not_executed', 'metrics': None}, 'prompts': {}}
    call = {'run_id': str(uuid.uuid4()), 'stage': 'report', 'loop': 1, 'mode': 'proposal',
            'execution_adapter': 'proposal_text', 'core_run_id': None, 'computation_status': 'not_executed',
            'model': 'fixture', 'provider': 'openai', 'status': 'completed'}
    io = tmp_path / 'proposal_io' / 'loop-0001'
    io.mkdir(parents=True)
    (tmp_path / 'config.json').write_text(json.dumps(config))
    (tmp_path / 'calls_checkpoint.json').write_text(json.dumps([call]))
    (tmp_path / 'pipeline_status.json').write_text(json.dumps({'status': 'completed'}))
    (tmp_path / 'report.md').write_text('Research proposal, not measured findings')
    (io / 'report.input.json').write_text(json.dumps({'profile': {'model': 'fixture', 'provider': 'openai'}}))
    (io / 'report.output.json').write_text(json.dumps(call))
    assert await reconcile(tmp_path)
    evidence = json.loads(await database.fetchval(
        "SELECT evidence FROM memstara_execution_agents WHERE run_tag='proposal-registry'"))
    assert evidence['adapter'] == 'proposal_text'
    assert evidence['output']['run_id'] == call['run_id']
    assert await database.fetchval(
        "SELECT status FROM memstara_executions WHERE run_tag='proposal-registry'") == 'completed'


async def test_registry_concurrent_cold_start_and_same_run_mirrors(database, tmp_path):
    from memstara.experiment_registry import sync
    roots = []
    for number in range(4):
        root = tmp_path / f'pipeline-{number}'
        root.mkdir()
        (root / 'config.json').write_text(json.dumps({'run_tag': f'parallel-{number}'}))
        (root / 'pipeline_status.json').write_text('{"status":"running"}')
        (root / 'cost_ledger.jsonl').write_text('{"id":"receipt-1","tokens":123}\n')
        roots.append(root)
    # Cold start, different pipelines, and overlapping mirrors of the same run.
    await asyncio.wait_for(asyncio.gather(*(
        sync(root, evidence=False) for _ in range(3) for root in roots
    )), timeout=20)
    assert await database.fetchval('SELECT count(*) FROM memstara_executions') == 4
    assert await database.fetchval('SELECT count(*) FROM memstara_execution_costs') == 4
    for root in roots:
        assert json.loads((root / 'registry_status.json').read_text())['status'] == 'synced'


async def test_registry_readiness_does_not_block_an_active_writer(database):
    import asyncpg
    from memstara.blackboard import dsn
    from memstara.experiment_registry import initialize
    await initialize(database)
    other = await asyncpg.connect(dsn())
    try:
        async with database.transaction():
            # A GRANT needs to modify pg_class. Routine readiness must only read it.
            await database.execute('LOCK TABLE memstara_executions IN ACCESS EXCLUSIVE MODE')
            await asyncio.wait_for(initialize(other), timeout=2)
    finally:
        await other.close()


async def test_board_read_preserves_final_validation_candidate(database):
    from memstara.final_validation import eligible_tasks
    task = await create('final-validation-handoff')
    evaluation = {'auc': 0.75, 'ml_configuration': {'effective': {'primary_model': 'logistic_regression'}}}
    await database.execute(
        "UPDATE memstara_blackboard SET status='done', subset_path=$2, columns_used=$3::jsonb, "
        "evaluation=$4::jsonb WHERE task_id=$1",
        task, '/synthetic/saved.csv', json.dumps(['signal', 'outcome']), json.dumps(evaluation))
    state = json.loads(await board.read_board('final-validation-handoff'))
    candidates = eligible_tasks(state['tasks'])
    assert [row['task_id'] for row in candidates] == [task]
    assert candidates[0]['subset_path'] == '/synthetic/saved.csv'


async def test_saved_column_claim_resumes_and_submits_wide_csv_once(database, tmp_path, monkeypatch):
    import csv
    from pathlib import Path

    columns = [f"measurement, {i}" for i in range(1391)]
    dataset = tmp_path / "wide.csv"
    with dataset.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([*columns, "outcome"])
        writer.writerow([0] * len(columns) + [1])
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(dataset))
    task = json.loads(await board.create_task("wide", 0, "fixture", "Wide data", columns, "outcome"))["task_id"]
    await create("wide", trial=1)
    replies = await asyncio.gather(*(board.claim_task("data", "wide", "data#1", saved_columns=True) for _ in range(2)))
    for reply in map(json.loads, replies):
        assert reply["task_id"] == task and "columns" not in reply and "evaluation" not in reply
    assert await database.fetchval("SELECT attempts FROM memstara_blackboard WHERE task_id=$1", task) == 1
    assert "error" in json.loads(await board.submit_result(task, worker="wrong", extract_saved_columns=True))
    assert json.loads(await board.submit_result(task, worker="data#1", extract_saved_columns=True))["ok"]
    replay = json.loads(await board.submit_result(task, worker="data#1", extract_saved_columns=True))
    assert replay["data_already_submitted"]
    assert "error" in json.loads(await board.submit_result(task, worker="wrong", extract_saved_columns=True))
    row = await database.fetchrow("SELECT * FROM memstara_blackboard WHERE task_id=$1", task)
    assert (row["task_type"], row["status"]) == ("ml", "ready")
    assert json.loads(row["columns_used"]) == columns + ["outcome"]
    with Path(row["subset_path"]).open(newline="") as stream:
        assert next(csv.reader(stream)) == columns + ["outcome"]


@pytest.mark.parametrize("stage", ["data", "ml", "interpret"])
async def test_live_assignment_survives_missing_history_and_duplicate_claim(database, stage):
    from memstara.pipeline.llm import with_current_assignment

    task = await create()
    other = await create(trial=1)
    await database.execute("UPDATE memstara_blackboard SET task_type=$1", stage)
    worker = stage + "#1"
    messages = [{"role": "system", "content": "Work on the board."}]
    assert await with_current_assignment(messages, worker, "test-run") == messages
    replies = await asyncio.gather(*(board.claim_task(stage, "test-run", worker) for _ in range(2)))
    assert [json.loads(reply)["task_id"] for reply in replies] == [task, task]
    pinned = await with_current_assignment(messages, worker, "test-run")
    assert pinned[:-1] == messages and pinned[-1]["role"] == "user"
    assert json.loads(pinned[-1]["content"]) == {"current_assignment": {"task_id": task, "worker": worker}}
    assert await with_current_assignment(messages, stage + "#2", "test-run") == messages
    assert await with_current_assignment(messages, worker, "another-run") == messages
    assert await database.fetchval("SELECT attempts FROM memstara_blackboard WHERE task_id=$1", task) == 1
    assert await database.fetchval("SELECT status FROM memstara_blackboard WHERE task_id=$1", other) == "ready"
    await database.execute("UPDATE memstara_blackboard SET status='done',claimed_by='' WHERE task_id=$1", task)
    assert await with_current_assignment(messages, worker, "test-run") == messages


async def test_data_tool_identity_bound_outside_the_model(database, tmp_path, monkeypatch):
    """Exercise the same Motoro tool executor, stdio MCP server and DB as a data turn."""
    import hashlib
    import os
    import sys
    from motoro.engine.context import RunContext
    from motoro.mcp.adapters import MCPToolExecutor, ToolExecutionError
    from motoro.mcp.registry import MCPServerRegistry
    from motoro.schemas.llm import PlanStep
    from memstara import evaluation
    from memstara.pipeline.data_tool_binding import DataToolRegistry, SERVER, TOOLS
    from memstara.pipeline.llm import with_current_assignment
    from memstara.seed_schedule import mode_schedule

    task = await create()
    source = tmp_path / 'source.csv'
    source.write_text('signal,outcome\n' + ''.join(f'{i},{i % 2}\n' for i in range(101)))
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({
        'data_worker_binding': 'controller_v1', 'y_column': 'outcome',
        'run_tag': 'test-run', 'config_hash': 'fixture',
        'dataset_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'data_allocation_policy': {'version': 'two_way_stratified_v1'},
        'comparison_policy': {'baseline_columns': []}, 'books': {'data': ['data_manual_split']},
        'prompts': {}, 'evaluation': evaluation.validate({'test_size': .3, 'seed': 123}),
        'seed_schedule': mode_schedule(1, 1, 123, manual=True),
    }))
    monkeypatch.setenv('MEMSTARA_RUN_CONFIG', str(config))
    monkeypatch.setenv('MEMSTARA_DATASET_PATH', str(source))
    monkeypatch.setenv('MEMSTARA_OUTCOME_COLUMN', 'outcome')
    registry = MCPServerRegistry()
    key = uuid.uuid4()
    try:
        await registry.register(key, SERVER, is_system=True,
                                command=f'{sys.executable} -m memstara.mcp_servers.blackboard',
                                server_env={k: os.environ[k] for k in (
                                    "MEMSTARA_DATABASE_URL", "MEMSTARA_RUN_CONFIG", "MEMSTARA_DATASET_PATH",
                                    "MEMSTARA_OUTPUT_DIR", "MEMSTARA_OUTCOME_COLUMN",
                                )})
        original = [t for t in registry.get_all_tools(server_ids=[key]) if t['tool_name'] in TOOLS]
        assert len(original) == 2
        async def call(owner, tool, args):
            bound = DataToolRegistry(registry, owner, 'test-run')
            catalogue = bound.catalogue(original)
            assert all('worker' not in t['input_schema']['properties'] for t in catalogue)
            context = RunContext(agent_goal='', system_prompt='', model_config=None, user_input='',
                                 available_tools=catalogue)
            step = PlanStep(action="tool_call", description=tool, tool_name=tool, tool_args=args)
            text, _, _ = await MCPToolExecutor(bound).execute_step(step, context)
            return json.loads(text)

        claim = await call('data#1', 'claim_task', {'task_type': 'data', 'run_tag': 'test-run', 'saved_columns': True})
        assert claim['task_id'] == task and 'claimed_by' not in claim
        plan = claim['data_allocation_request']['required_data_plan']
        assert plan == {'seed': 123, 'test_size': .3, 'stratify': True}
        assignment = await with_current_assignment([], 'data#1', 'test-run')
        assert json.loads(assignment[0]['content']) == {'current_assignment': {'task_id': task}}
        args = {'task_id': task, 'data_plan': plan, 'extract_saved_columns': True}
        with pytest.raises(ToolExecutionError, match='Unexpected field'):
            await call('data#2', 'submit_result', {**args, 'worker': 'data#1'})
        wrong = await call('data#2', 'submit_result', args)
        assert 'error' in wrong
        assert (await call('data#1', 'submit_result', args))['ok']
        assert (await call('data#1', 'submit_result', args))['data_already_submitted']
        row = await database.fetchrow('SELECT task_type, evaluation FROM memstara_blackboard WHERE task_id=$1', task)
        assert row['task_type'] == 'ml'
        saved = json.loads(row['evaluation'])
        assert saved['data_extraction'] == {'worker': 'data#1'}
        split = saved['data_allocation']['replicates'][0]
        assert (split['n_train'], split['n_test'], split['seed']) == (70, 31, 123)
        assert all('worker' in t['input_schema']['properties'] for t in original)
    finally:
        await registry.disconnect_all()


async def test_manual_controller_recovers_claim_and_matches_agent_rows(database, tmp_path, monkeypatch):
    import hashlib
    from memstara import evaluation
    from memstara.pipeline import manual_split
    from memstara.seed_schedule import mode_schedule

    task, second, reference = [await create(trial=i) for i in range(3)]
    source = tmp_path / "source.csv"
    source.write_text("signal,outcome\n" + "".join(f"{i},{i % 2}\n" for i in range(101)))
    plan = {
        "data_execution_policy": manual_split.POLICY, "run_tag": "test-run", "y_column": "outcome",
        "config_hash": "fixture", "dataset_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "data_allocation_policy": {"version": "two_way_stratified_v1"},
        "comparison_policy": {"baseline_columns": []}, "books": {"data": ["data_manual_split"]},
        "prompts": {}, "evaluation": evaluation.validate({"test_size": .2, "seed": 708}),
        "seed_schedule": mode_schedule(1, 3, 708, manual=True),
    }
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(source))
    monkeypatch.setenv("MEMSTARA_OUTCOME_COLUMN", "outcome")
    claim = json.loads(await board.claim_task("data", "test-run", manual_split.OWNER, saved_columns=True))
    assert claim["task_id"] == task
    interrupted = dict(claim, status="in_progress", task_type="data")
    await manual_split.finish_interrupted([interrupted], plan)
    await manual_split.finish_interrupted([interrupted], plan)  # late replay is idempotent
    await manual_split.run_next("test-run")
    baseline = json.loads(await board.claim_task("data", "test-run", "data#1", saved_columns=True))
    assert baseline["task_id"] == reference
    assert json.loads(await board.submit_result(reference, worker="data#1", extract_saved_columns=True,
                      data_plan=baseline["data_allocation_request"]["required_data_plan"]))["ok"]
    rows = await database.fetch("SELECT task_id,status,task_type,attempts,evaluation FROM memstara_blackboard ORDER BY task_id")
    assert [r["task_id"] for r in rows] == [task, second, reference]
    assert all((r["status"], r["task_type"], r["attempts"]) == ("ready", "ml", 1) for r in rows)
    results = [json.loads(r["evaluation"]) for r in rows]
    assert [r["data_extraction"]["worker"] for r in results] == [manual_split.OWNER, manual_split.OWNER, "data#1"]
    splits = [r["data_allocation"]["replicates"][0] for r in results]
    assert splits[0] == splits[1] == splits[2]
    assert (splits[0]["n_train"], splits[0]["n_test"], splits[0]["seed"]) == (80, 21, 708)
