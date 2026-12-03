# For concrete inputs and expected outcomes, see ../../../tests/test_skill_drafts.py.
# Local dependencies used here include ../env.py and ../config.py.
"""One tool-free Motoro call for a reviewable skill draft (stdin JSON)."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid

from memstara.control.skill_drafts import FIELDS, validate

from memstara.pipeline.prompts import load_prompt


def extract(output: str) -> str:
    try:
        parsed = json.loads(output)
        output = parsed.get("result", "") if isinstance(parsed, dict) else output
    except (ValueError, TypeError):
        pass
    if not isinstance(output, str):
        raise ValueError("Invalid skill output")
    output = output.strip()
    if output.startswith("```") and output.endswith("```"):
        output = output.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    if not output or "\0" in output or len(output.encode()) > 48000:
        raise ValueError("Empty or oversized skill output")
    return output


# For a worked input to generate(), see test_motoro_receives_selected_model_and_no_tools in
# ../../../tests/test_skill_drafts.py.
async def generate(body: dict) -> dict:
    data = validate(body)
    from memstara.env import load_env

    load_env()
    from memstara.config import Settings
    from motoro import configure

    configure(Settings())
    from memstara.operational import agent_profile

    profile = agent_profile(data["stage"])
    if data["model"] != profile["model"]:
        raise ValueError("Skill draft model changed; refresh the agent configuration")
    from motoro.runner import create_agent, create_run, execute_run
    from motoro.schemas.agent import ModelConfig

    role = load_prompt("board/" + data["stage"])
    agent = await create_agent(
        name=f"memstara-{data['stage']}-skill-draft-{uuid.uuid4().hex}",
        **role,
        model_config=ModelConfig(**profile),
        pattern_config={"execution_pattern": "reason_act"},
        max_run_duration_seconds=120,
    )
    run = await create_run(
        agent_id=agent.id,
        user_input=json.dumps({"artifact": "agent_skill", "format": "markdown", "role": data["stage"],
                               "base_skill": data.get("base_skill"), "preferences": {k: data[k] for k in FIELDS}}),
        metadata={"purpose": "agent_skill_draft", "stage": data["stage"]},
    )
    from memstara.pipeline.llm import PipelineLLMService

    result = await asyncio.wait_for(execute_run(run_id=run.id, available_tools=[],
        llm_service=PipelineLLMService(principal_id=getattr(agent, "owner_id", None))), 125)
    if result.error or result.status != "completed":
        raise RuntimeError("Skill generation failed")
    return {
        "stage": data["stage"],
        "content": extract(result.output or ""),
        "model": data["model"],
        **({"base_skill": data["base_skill"]} if data.get("base_skill") else {}),
        "provider": profile["provider"],
        "run_id": str(run.id),
        "cost_estimate_usd": float(result.total_cost or 0),
    }


if __name__ == "__main__":
    try:
        draft = asyncio.run(generate(json.loads(sys.stdin.read())))
        print("SKILL_DRAFT:" + json.dumps(draft))
    except Exception:
        print("Skill generation failed.", file=sys.stderr)
        sys.exit(1)
