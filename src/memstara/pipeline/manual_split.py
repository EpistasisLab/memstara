"""Execute an explicitly requested manual split using the existing board handlers."""

import json

from memstara.pipeline.run_ownership import require_ownership

POLICY = "backend_manual_split_v1"
OWNER = "controller.manual_split"


async def submit(task_id, plan):
    from memstara.mcp_servers.blackboard import submit_result

    if not plan:
        raise ValueError("Manual split requires a recorded data plan")
    require_ownership()
    receipt = json.loads(await submit_result(
        task_id, worker=OWNER, data_plan=plan, extract_saved_columns=True,
    ))
    if not receipt.get("ok") or receipt.get("status") == "failed":
        raise RuntimeError(receipt.get("error") or receipt.get("reason") or "Manual split submission failed")


async def run_next(run_tag):
    from memstara.mcp_servers.blackboard import claim_task

    require_ownership()
    claim = json.loads(await claim_task("data", run_tag, OWNER, saved_columns=True))
    if claim.get("error"):
        raise RuntimeError(claim["error"])
    if claim["task_id"] is not None:
        await submit(claim["task_id"], claim["data_allocation_request"]["required_data_plan"])


async def finish_interrupted(tasks, plan):
    """After acquiring the run lease, finish only this controller's outstanding claim."""
    from memstara.data_allocation import request

    for task in tasks:
        if task["status"] == "in_progress" and task["task_type"] == "data" and task["claimed_by"] == OWNER:
            await submit(task["task_id"], request(plan, task["trial"])["required_data_plan"])
