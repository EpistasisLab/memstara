"""Dataset-blind question generation; mapping belongs to the answering stage."""

from memstara.pipeline.stage_contracts import (
    CONTRACTS, QUESTION_INPUT_POLICY as VERSION, no_external_knowledge,
)

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")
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
    result = []
    for tool in tools:
        if (tool.get("tool_name") or tool.get("name")) not in allowed:
            continue
        item = dict(tool)
        if (item.get("tool_name") or item.get("name")) == "propose_questions":
            item["description"] = _guidance_text("save_conceptual_questions_using_predictor_concepts")
        from memstara.pipeline.okf_concept_origin import enabled as source_first
        if source_first(plan) and (item.get('tool_name') or item.get('name')) == 'propose_questions':
            item["description"] += " " + _guidance_text("for_each_concept_supply_concept_origins")
        result.append(item)
    return result


def instructions(plan):
    condition = (
        _guidance_text("use_only_your_pretrained_general_knowledge")
        if no_external_knowledge(plan)
        else _guidance_text("use_only_the_okf_actually_retrieved")
    )
    from memstara.pipeline.okf_concept_origin import enabled as source_first, INSTRUCTIONS
    if source_first(plan):
        condition += INSTRUCTIONS
    return (
        (_guidance_text("question_isolation_the_only_prediction_target_is_this").format(y_column=plan["y_column"]) + " ")
        + condition
        + (" " + _guidance_text("you_have_no_access_to_csv"))
    )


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
            from memstara.pipeline.concept_evidence_review import review_concepts
            await review_concepts(board, registry, plan, rows[:want], wave)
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
                raise ValueError("Missing frozen dataset-blind question prompt; start a new execution")
            agent = await _ensure_agent(
                f"memstara-question-{run_tag}-{wave}-{key}", **definition,
                model_config=ModelConfig(**for_stage(plan.get("stage_models") or deployment_profiles(), "question")),
                pattern_config={"execution_pattern": "reason_act"},
                memory_config={"episodic_memory_enabled": False},
            )
            # Never include failure messages, prior writer text, baseline columns,
            # data feasibility feedback, research metadata, or prior outcomes.
            prompt = instructions(plan) + (
                " "
                + _guidance_text("propose_up_to_questions_for_origin").format(
                    allocation=allocation, run_tag=run_tag, wave=wave, key=key, attempt=attempt + 1
                )
            )
            from memstara.pipeline.question_regeneration import generation_attempt, remember_writer
            round_number = generation_attempt()
            if round_number is not None:
                prompt += " " + _guidance_text("generation_round").format(round_number=round_number)
            result = await board.call_agent(agent.id, prompt, tools=tools_for(by_stage["question"], plan),
                                            registry=registry, stage=f"question{wave}-{slot + 1}")
            if isinstance(result, (tuple, list)) and len(result) == 2 and isinstance(result[0], str):
                remember_writer(key, result[0], result[1] if isinstance(result[1], dict) else None)
    return [], False
