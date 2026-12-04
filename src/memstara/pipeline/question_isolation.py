# To trace how this module is used, follow its import in core.py and board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_selection_search.py and
# ../../../tests/test_okf_concept_origin.py.
"""Question generation without dataset access; mapping belongs to the answering stage."""

import json

from memstara.pipeline.stage_contracts import (
    CONTRACTS, QUESTION_INPUT_POLICY as VERSION, no_external_knowledge,
)
TOOLS = CONTRACTS["question"].tools


def enabled(plan):
    return (plan or {}).get("question_input_policy") == VERSION


def allowed_tools(plan):
    """Runtime isolation, including callers without a frozen policy yet."""
    from memstara.pipeline.okf_concept_origin import enabled as source_first, TOOLS as source_tools
    if source_first(plan):
        return source_tools
    return frozenset({"propose_questions"}) if no_external_knowledge(plan) else TOOLS


def tools_for(tools, plan):
    allowed = allowed_tools(plan)
    return [tool for tool in tools if (tool.get("tool_name") or tool.get("name")) in allowed]


def instructions(plan):
    return json.dumps({"target": plan["y_column"]})


# For a worked input to generate(), see test_final_submission_is_verified_before_reporting_empty
# in ../../../tests/test_question_input_isolation.py.
async def generate(board, registry, agents, by_stage, *, run_tag, wave, want,
                   excluded_question_ids=frozenset(), writer=None):
    """Do not forward any dataset-bearing context or repair text into this stage."""
    from memstara.evaluation import active_plan
    from memstara.pipeline.no_knowledge import scope
    from memstara.pipeline.core import _ensure_agent, ModelConfig
    from memstara.stage_models import for_stage, deployment_profiles

    plan = scope(active_plan(), wave)
    frozen = plan.get("prompts", {})
    flavors = board._CURRENT_FLAVORS.get()
    selected = (
        [a["id"] for a in flavors["agents"] if a["stage"] == "hypothesis"] if flavors
        else plan.get("books", {}).get("hypothesis", [""])
    )
    writers = [(key, agent) for key, agent in agents.items() if key.startswith("hypothesis")]
    # Read after every submission, including the last permitted writer call.
    # A final successful commit must not be reported as an empty question bank.
    for attempt in range(3):
        current = await board.call_board_tool(registry, "read_questions", {
            "status": "open", "limit": 200, "origin_run": run_tag, "origin_wave": wave,
        })
        if not isinstance(current, dict) or current.get("error") or "questions" not in current:
            raise RuntimeError("Question bank unavailable")
        rows = [q for q in current["questions"] if q.get("origin_run") == run_tag
                and q.get("origin_wave") == wave and not q.get("times_used", 0)
                and q.get("question_id") not in excluded_question_ids
                and (writer is None or q.get("writer") == writer)]
        from memstara.pipeline.question_regeneration import record_bank_read
        record_bank_read(attempt + 1, len(current['questions']), [q['question_id'] for q in rows[:want]])
        if rows:
            return rows[:want], False
        if attempt == 2:
            break
        for slot, (key, _) in enumerate(writers):
            allocation = want // len(writers) + (slot < want % len(writers))
            if not allocation:
                continue
            book = selected[slot]
            definition = frozen.get(f"board/question:{book}")
            if not definition:
                raise ValueError("Missing frozen question prompt for isolated inputs; start a new execution")
            agent = await _ensure_agent(
                f"memstara-question-{run_tag}-{wave}-{key}", **definition,
                model_config=ModelConfig(**for_stage(plan.get("stage_models") or deployment_profiles(), "question")),
                pattern_config={"execution_pattern": "reason_act"},
                memory_config={"episodic_memory_enabled": False},
            )
            # Never include failure messages, prior writer text, baseline columns,
            # data feasibility feedback, research metadata, or prior outcomes.
            from memstara.pipeline.question_regeneration import generation_attempt, remember_writer
            prompt = json.dumps({"target": plan["y_column"], "origin_run": run_tag, "origin_wave": wave,
                                 "writer": key, "limit": allocation, "attempt": attempt + 1,
                                 "generation_round": generation_attempt()})
            result = await board.call_agent(agent.id, prompt, tools=tools_for(by_stage["question"], plan),
                                            registry=registry, stage=f"question{wave}-{slot + 1}")
            if isinstance(result, (tuple, list)) and len(result) == 2 and isinstance(result[0], str):
                remember_writer(key, result[0], result[1] if isinstance(result[1], dict) else None)
    return [], False
