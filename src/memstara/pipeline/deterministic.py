"""Code-owned Data and ML workers using the existing guarded tool surface."""
from __future__ import annotations

import asyncio
import json


async def call_tool(registry, server_name, tool, arguments):
    from motoro.services.mcp_service import call_server_tool, get_server_by_name

    server = await get_server_by_name(server_name)
    if server is None:
        raise RuntimeError(f"Required server unavailable: {server_name}")
    async with asyncio.timeout(600):
        raw = await call_server_tool(server.id, tool, arguments, registry=registry)
    failed, body = raw if isinstance(raw, tuple) else (False, raw)
    result = json.loads(body)
    if failed or not isinstance(result, dict):
        raise RuntimeError(f"{tool} returned an invalid result")
    return result


async def run_worker(stage, run_tag, worker, *, invoke, check_ownership):
    """Claim once, compute once, and submit with the same worker identity.

    ML settings come exclusively from the frozen run configuration. No model
    conversation, skill text, guessed feature name, or generated score is involved.
    Transport failures propagate for artifact-aware recovery; computation errors
    are submitted through the board's normal failure transition.
    """
    if stage not in ("data", "ml"):
        raise ValueError("Only Data and ML are deterministic workers")

    async def checked(server, tool, **arguments):
        check_ownership()
        result = await invoke(server, tool, arguments)
        if result.get("error"):
            raise ValueError(str(result["error"]))
        return result

    task = await checked("memstara-blackboard", "claim_task", task_type=stage,
                         run_tag=run_tag, worker=worker)
    if "task_id" not in task:
        raise RuntimeError("claim_task returned no task identity")
    task_id = task["task_id"]
    if task_id is None:
        return {"status": "idle"}
    fields = {}
    try:
        if stage == "data":
            result = await checked("memstara-data", "slice_columns",
                                   columns=task["columns"], y_column=task["y_column"],
                                   tag=f"task_{task_id}")
            if result["columns_missing"]:
                raise ValueError("Requested predictors are missing; hypothesis must be corrected")
            fields = {"subset_path": result["path"], "columns_used": result["columns_used"],
                      "columns_missing": result["columns_missing"]}
        else:
            # The board reads and validates the measured artifact, including failures.
            check_ownership()
            result = await invoke("memstara-ml", "train_and_score",
                                  {"path": task["subset_path"], "y_column": task["y_column"]})
            if result.get("error") and result.get("status") != "failed":
                raise ValueError(str(result["error"]))
    except (ValueError, KeyError) as exc:
        fields = {"error": str(exc)}
    submitted = await checked("memstara-blackboard", "submit_result", task_id=task_id,
                              worker=worker, **fields)
    if submitted.get("ok") is not True:
        raise RuntimeError("submit_result did not confirm the handoff")
    return {"task_id": task_id, **submitted}
