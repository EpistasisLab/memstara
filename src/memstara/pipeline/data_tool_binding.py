"""Bind a data agent's blackboard calls to its controller-assigned identity."""

import json
from dataclasses import replace

SERVER = "memstara-blackboard"
TOOLS = {"claim_task", "submit_result"}


def model_schema(schema):
    """Motoro advertises a catalogue schema and separately validates the resolved tool."""
    return {
        **schema,
        "properties": {key: value for key, value in schema["properties"].items() if key != "worker"},
        "required": [key for key in schema.get("required", []) if key != "worker"],
        "additionalProperties": False,
    }


class DataToolRegistry:
    """Per-call view; the shared registry and its clients remain safe for concurrent runs."""

    def __init__(self, registry, worker, run_tag):
        self.registry = registry
        self.worker = worker
        self.run_tag = run_tag

    def catalogue(self, tools):
        return [
            {**tool, "input_schema": model_schema(tool["input_schema"]), "description": ""}
            if tool.get("server") == SERVER and tool.get("tool_name") in TOOLS else tool
            for tool in tools
        ]

    def lookup_tool(self, name, *, server_ids):
        resolved = self.registry.lookup_tool(name, server_ids=server_ids)
        if not resolved:
            return resolved
        server_id, server, tool, client, info = resolved
        if server != SERVER or tool not in TOOLS:
            return resolved
        bound = DataToolClient(client, self.worker, self.run_tag)
        return server_id, server, tool, bound, replace(info, input_schema=model_schema(info.input_schema))


class DataToolClient:
    def __init__(self, client, worker, run_tag):
        self.client = client
        self.worker = worker
        self.run_tag = run_tag

    async def call_tool(self, name, arguments, *, meta):
        payload = {**arguments, "worker": self.worker}
        if name == "claim_task":
            # A data invocation may only resume/claim a saved-column task in its own run.
            payload.update(task_type="data", run_tag=self.run_tag, saved_columns=True)
        result = await self.client.call_tool(name, payload, meta=meta)
        if name == "claim_task" and not result.is_error:
            receipt = json.loads(result.content)
            if "claimed_by" in receipt:
                del receipt["claimed_by"]
                return replace(result, content=json.dumps(receipt))
        return result
