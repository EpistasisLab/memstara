# This test imports local code from ../src/memstara/pipeline/core.py and
# ../src/memstara/pipeline/board.py.
# Cases include "fast path advances while other path is running" and "sparse work rotates across
# all interpreter skills".
# Some cases replace board.board_state and board.call_board_tool with test doubles; follow those
# substitutions when interpreting the assertions.
import asyncio
from unittest.mock import AsyncMock

import pytest
pytest.importorskip("motoro", reason="Requires optional Motoro runtime; exercised in the full development suite")

from memstara.pipeline.scheduler import StageWorkers
from memstara.pipeline import board
from memstara.pipeline.core import board_workers
from memstara.control.request import build_argv


def test_fast_path_advances_while_other_path_is_running():
    async def scenario():
        workers = StageWorkers()
        blocked = asyncio.Event()
        fast = asyncio.Event()
        try:
            workers.launch('data', 1, blocked.wait())
            workers.launch('data', 2, fast.wait())
            assert workers.available('data', 2, 5) == []
            fast.set()
            await workers.wait(.1)
            assert [key for key, _ in await workers.completed()] == [('data', 2)]
            assert ('data', 1) in workers.active
            assert workers.available('data', 2, 1) == [2]
            workers.launch('ml', 1, asyncio.sleep(0, result='trained'))
            await workers.wait(.1)
            assert await workers.completed() == [(('ml', 1), 'trained')]
            assert not blocked.is_set()
        finally:
            await workers.close()
        assert not workers.active
    asyncio.run(scenario())


def test_failure_and_shutdown_do_not_orphan_other_workers():
    async def scenario():
        workers = StageWorkers()
        started, stopped = asyncio.Event(), asyncio.Event()
        async def slow():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        async def fail():
            raise ValueError('isolated failure')
        workers.launch('ml', 1, slow())
        await started.wait()
        workers.launch('data', 1, fail())
        await workers.wait(.1)
        outcomes = await workers.completed()
        assert isinstance(outcomes[0][1], ValueError)
        assert not stopped.is_set()
        await workers.close()
        assert stopped.is_set()
    asyncio.run(scenario())


def test_reconciliation_never_fails_a_still_running_worker(monkeypatch):
    monkeypatch.setattr(board, 'board_state', AsyncMock(return_value={'tasks': [
        {'task_id': 1, 'task_type': 'data', 'status': 'in_progress', 'claimed_by': 'data#1'},
        {'task_id': 2, 'task_type': 'interpret', 'status': 'in_progress', 'claimed_by': 'interpret#2'},
    ]}))
    submit = AsyncMock(return_value={'ok': True, 'status': 'failed'})
    monkeypatch.setattr(board, 'call_board_tool', submit)
    asyncio.run(board.settle_finished_workers(None, 'test', {'interpret#2'}))
    assert submit.await_count == 1
    assert submit.await_args.args[2]['task_id'] == 2


def test_interpreter_skills_are_provisioned_and_forwarded_individually(monkeypatch):
    for role in ('QUESTION', 'HYPOTHESIS', 'DATA', 'ML', 'INTERPRETATION', 'EXPLANATION'):
        monkeypatch.setenv(f'MEMSTARA_{role}_PROVIDER', "openai")
        monkeypatch.setenv(f'MEMSTARA_{role}_MODEL', "test-deployment")
    skills = ['interpreter_clinical', 'interpreter_attribution', 'interpreter_robustness', 'interpreter_actionability']
    argv = build_argv({'interpret_agents': 4, 'playbook_interpreter': ','.join(skills)},
                      [], skills, ['interpreter'])
    assert argv[argv.index('--interpret-agents') + 1] == '4'
    assert argv[argv.index('--playbook-interpreter') + 1] == ','.join(skills)
    workers = board_workers({'interpreter': skills})
    selected = [value for key, value in workers.items() if key.startswith('interpreter')]
    assert [book for _, book in selected] == skills
    assert len({name for name, _ in selected}) == 4


def test_four_hypotheses_and_repeated_waves_are_accepted(monkeypatch):
    for role in ('QUESTION', 'HYPOTHESIS', 'DATA', 'ML', 'INTERPRETATION', 'EXPLANATION'):
        monkeypatch.setenv(f'MEMSTARA_{role}_PROVIDER', "openai")
        monkeypatch.setenv(f'MEMSTARA_{role}_MODEL', "test-deployment")
    argv = build_argv({'hypothesis_agents': 4, 'trials': 4, 'waves': 3}, [])
    assert argv[argv.index('--hypothesis-agents') + 1] == '4'
    assert argv[argv.index('--waves') + 1] == '3'


def test_sparse_work_rotates_across_all_interpreter_skills():
    async def scenario():
        workers = StageWorkers()
        observed = []
        try:
            for _ in range(8):
                slot, = workers.available('interpreter', 4, 1)
                observed.append(slot)
                workers.launch('interpreter', slot, asyncio.sleep(0))
                await workers.wait(.1)
                await workers.completed()
            assert observed == [1, 2, 3, 4, 1, 2, 3, 4]
        finally:
            await workers.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("data_policy", ["legacy", "bound", "manual"])
def test_board_dispatches_roles_with_their_assigned_identity_and_tools(tmp_path, monkeypatch, data_policy):
    import json
    from types import SimpleNamespace
    from memstara.pipeline import manual_split
    from memstara.pipeline.data_tool_binding import DataToolRegistry

    tasks = [
        {"task_id": i, "trial": i, "task_type": kind, "status": "ready"}
        for i, kind in enumerate(("data", "ml", "ml", "interpret"))
    ]
    tasks[-1]["evaluation"] = {"interpretation_branch": {"slot": 2}}
    monkeypatch.setattr(board, "board_state", AsyncMock(return_value={"tasks": tasks, "count": len(tasks)}))
    monkeypatch.setattr(board, "_EXECUTION_GATE", None)
    plan = {"data_worker_binding": "controller_v1"} if data_policy == "bound" else {}
    registry = object()
    tools = {stage: [{"tool_name": stage}] for stage in ("data", "ml", "interpreter")}
    invoked = {}

    async def complete(agent_id, prompt, *, tools, registry, stage):
        task = json.loads(prompt)
        row = next(t for t in tasks if t["status"] == "ready" and t["task_type"] == task["task_type"])
        row["status"] = "done"
        invoked[stage] = (agent_id, task, tools, registry)
        return "", {"status": "completed"}

    async def split(run_tag):
        assert run_tag == "study"
        tasks[0]["status"] = "done"

    if data_policy == "manual":
        plan["data_execution_policy"] = manual_split.POLICY
    manual = AsyncMock(side_effect=split)
    monkeypatch.setattr(manual_split, "run_next", manual)
    monkeypatch.setattr(board, "call_agent", complete)
    args = SimpleNamespace(run_tag="study", trials=4, max_attempts=0,
                           data_agents=1, ml_agents=2, interpret_agents=2)
    ids = {"data": "splitter", "ml": "trainer", "interpreter": "first", "interpreter#2": "second"}
    asyncio.run(board.run_ready_tasks(args, tmp_path, registry, 0, range(4), plan, ids, tools, StageWorkers(), []))

    for slot, agent_id, stage in (("ml#1", "trainer", "ml"), ("ml#2", "trainer", "ml"),
                                 ("interpret#2", "second", "interpreter")):
        assert invoked.pop(slot) == (agent_id, {"run_tag": "study", "task_type": slot.split("#")[0],
                                                "worker": slot}, tools[stage], registry)
    if data_policy == "manual":
        manual.assert_awaited_once_with("study")
    else:
        manual.assert_not_awaited()
        agent_id, task, catalogue, bound = invoked.pop("data#1")
        assert agent_id == "splitter" and catalogue == tools["data"]
        if data_policy == "bound":
            assert task == {"run_tag": "study", "task_type": "data"}
            assert isinstance(bound, DataToolRegistry) and bound.registry is registry
            assert (bound.worker, bound.run_tag) == ("data#1", "study")
        else:
            assert task == {"run_tag": "study", "task_type": "data", "worker": "data#1"}
            assert bound is registry
    assert not invoked
