"""Data, ML and Interpretation agents that claim work from the board."""

import json
from dataclasses import dataclass
from collections.abc import Callable
from typing import ClassVar
from uuid import UUID

from memstara.agents.base import BoardAgent


@dataclass
class ClaimingAgent(BoardAgent):
    run_tag: str
    plan: dict
    agent_ids: dict[str, UUID]
    registry: object
    tools: list
    invoke: Callable
    task_type: ClassVar[str]

    def eligible_slots(self, tasks):
        return None

    def call_arguments(self, worker):
        task = {"run_tag": self.run_tag, "task_type": self.task_type, "worker": worker}
        return task, self.tools, self.registry

    async def dispatch(self, workers, capacity, waiting, tasks):
        for slot in workers.available(self.stage, capacity, waiting, self.eligible_slots(tasks)):
            worker = f"{self.task_type}#{slot}"
            key = self.stage if slot == 1 else f"{self.stage}#{slot}"
            task, tools, registry = self.call_arguments(worker)
            call = self.invoke(self.agent_ids.get(key, self.agent_ids[self.stage]), json.dumps(task),
                               tools=tools, registry=registry, stage=worker)
            workers.launch(self.stage, slot, call)


class DataAgent(ClaimingAgent):
    stage = task_type = "data"

    async def dispatch(self, workers, capacity, waiting, tasks):
        from memstara.pipeline import manual_split

        if self.plan.get("data_execution_policy") == manual_split.POLICY:
            await manual_split.run_next(self.run_tag)
            return
        await super().dispatch(workers, capacity, waiting, tasks)

    def call_arguments(self, worker):
        if self.plan.get("data_worker_binding") == "controller_v1":
            from memstara.pipeline.data_tool_binding import DataToolRegistry

            registry = DataToolRegistry(self.registry, worker, self.run_tag)
            return {"run_tag": self.run_tag, "task_type": self.task_type}, registry.catalogue(self.tools), registry
        return super().call_arguments(worker)


class MLAgent(ClaimingAgent):
    stage = task_type = "ml"

    @staticmethod
    async def finalize_claim(registry, task, submit, note):
        """Let the board recover a measured result before recording an ML failure."""
        claim = {"task_id": task["task_id"], "worker": task.get("claimed_by", "")}
        result = await submit(registry, "submit_result", claim)
        if result.get("error"):
            result = await submit(registry, "submit_result", {
                **claim,
                "error": "ML worker ended without a valid measured evaluation. "
                         "Review the tool trace and rerun this trial.",
                "execution_failed": True,
            })
        if result.get("status") == "failed":
            note(f"ML task {task['task_id']} failed: {result.get('reason', 'evaluation failed')}")
        return result


class InterpretationAgent(ClaimingAgent):
    stage = "interpreter"
    task_type = "interpret"
    one_worker_per_skill = True

    def eligible_slots(self, tasks):
        from memstara.interpretation_fanout import pending_slots

        return pending_slots(tasks)


CLAIMING_AGENTS = (DataAgent, MLAgent, InterpretationAgent)
