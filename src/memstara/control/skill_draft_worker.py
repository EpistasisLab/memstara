"""One tool-free Motoro call for a reviewable skill draft (stdin JSON)."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid

from memstara.control.skill_drafts import FIELDS, validate

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("README")

SYSTEM = _guidance_text("write_a_reusable_markdown_instruction_file")


ROLE_NAMES = {
    "hypothesis": "Hypothesis",
    "data": "Data",
    "ml": "Machine Learning",
    "interpreter": "Interpretation",
    "report": "Explanation",
}
ROLE_RULES = {
    "data": _guidance_text("extract_only_requested_available_predictor_columns"),
    "ml": _guidance_text("use_the_configured_model_and_evaluation"),
    "interpreter": _guidance_text("describe_only_factual_observations_supported_by"),
    "report": _guidance_text("translate_interpreted_results_into_human_explainable"),
}


def system_prompt(stage):
    if stage == "hypothesis":
        return SYSTEM
    return (
        _guidance_text("write_a_reusable_markdown_instruction_file_2").format(role=ROLE_NAMES[stage]) + " "
    ) + ROLE_RULES[stage]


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

    instructions = system_prompt(data["stage"])
    if data.get("base_skill"):
        instructions += (
            (" " + _guidance_text("the_user_selected_the_executable_base") + " ")
            + data["base_skill"]
            + _guidance_text("preserve_that_split_method_or_ml")
        )
    agent = await create_agent(
        name=f"memstara-{data['stage']}-skill-draft-{uuid.uuid4().hex}",
        goal=_guidance_text("generate_a_reviewable_agent_markdown_skill").format(role=ROLE_NAMES[data["stage"]]),
        system_prompt=instructions,
        model_config=ModelConfig(**profile),
        pattern_config={"execution_pattern": "reason_act"},
        max_run_duration_seconds=120,
    )
    run = await create_run(
        agent_id=agent.id,
        user_input=json.dumps({k: data[k] for k in FIELDS}),
        metadata={"purpose": "agent_skill_draft", "stage": data["stage"]},
    )
    result = await asyncio.wait_for(execute_run(run_id=run.id, available_tools=[]), 125)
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
