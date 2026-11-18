"""Dataset-blind question generation; mapping belongs to the answering stage."""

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
    result = []
    for tool in tools:
        if (tool.get("tool_name") or tool.get("name")) not in allowed:
            continue
        item = dict(tool)
        if (item.get("tool_name") or item.get("name")) == "propose_questions":
            item["description"] = (
                "Save conceptual questions using predictor_concepts, rationale, source_ids and okf_tags. "
                "Do not provide CSV columns or proposed_mapping. For No Knowledge, sources and tags are empty."
            )
        from memstara.pipeline.okf_concept_origin import enabled as source_first
        if source_first(plan) and (item.get('tool_name') or item.get('name')) == 'propose_questions':
            item['description'] += (' For each concept, supply concept_origins with concept, packet_id, '
                                    'source_id and exact evidence_quote from okf_browse; '
                                    'no retrospective concept search.')
        result.append(item)
    return result


def instructions(plan):
    condition = (
        "Use only your pretrained general knowledge. Do not retrieve OKF or any external source. "
        "Label the rationale general knowledge; source_ids=[] and okf_tags=[]."
        if no_external_knowledge(plan) else
        "Use only the OKF actually retrieved in this call. Identify explicit support for each concept; "
        "do not invent a concept from a dataset or general medical knowledge."
    )
    from memstara.pipeline.okf_concept_origin import enabled as source_first, INSTRUCTIONS
    if source_first(plan):
        condition += INSTRUCTIONS
    return (
        f"The ONLY prediction target is {plan['y_column']!r}. This is a fixed study objective, "
        "not permission to inspect its dataset. " + condition +
        " You have no access to CSV rows, predictor names, definitions, metadata, matcher results, "
        "previous questions, results or mapping feedback. Do not request or guess dataset contents. "
        "Propose clinical concepts and their rationale, not CSV columns. Call propose_questions with "
        "a questions array containing predictor_concepts, rationale, source_ids and okf_tags. "
        "Omit text, target, proposed_mapping and all column-level fields. "
        "A separate answering agent will map the saved question to CSV columns afterwards. "
        "Any mapping instructions in the selected skill apply only to that later stage."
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
            from memstara.pipeline.question_semantic_review import review_questions
            await review_questions(board, registry, plan, rows[:want], wave)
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
                f" Propose up to {allocation} questions for origin_run={run_tag!r}, "
                f"origin_wave={wave}, writer={key!r}. Submission attempt {attempt + 1}."
            )
            from memstara.pipeline.question_regeneration import generation_attempt, remember_writer
            round_number = generation_attempt()
            if round_number is not None:
                prompt += f" Generation round {round_number}."
            result = await board.call_agent(agent.id, prompt, tools=tools_for(by_stage["question"], plan),
                                            registry=registry, stage=f"question{wave}-{slot + 1}")
            if isinstance(result, (tuple, list)) and len(result) == 2 and isinstance(result[0], str):
                remember_writer(key, result[0], result[1] if isinstance(result[1], dict) else None)
    return [], False
