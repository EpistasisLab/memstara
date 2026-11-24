"""Prepare one call's effective input and tool boundary, without executing a model.

Composition order is explicit here: scoped knowledge policy, frozen input contract,
stage instructions, tool filters, and the final boundary check. Selected skill/system
prompts stay in the frozen agent definition; this module builds the user input only.
"""
import json
from dataclasses import dataclass
from typing import Any

from memstara.pipeline.concept_evidence_review import is_review_stage


@dataclass(frozen=True)
class PreparedCall:
    plan: dict | None
    prompt: str
    tools: list[dict[str, Any]]
    dataset_blind: bool
    semantic_review: bool
    instruction_layers: tuple[str, ...]


def prepare_call(stage, prompt, tools, plan, loop):
    layers = ["stage_driver_input"]
    from memstara.pipeline.scientific_policy import check_primary_tools

    from memstara.pipeline.ablation import enabled, filter_tools, INSTRUCTIONS

    from memstara.research_inputs import instructions as research_instructions

    from memstara.pipeline.no_knowledge import scope as knowledge_scope

    plan = knowledge_scope(plan, max(0, (loop or 1) - 1))
    from memstara.pipeline.question_isolation import enabled as blind_enabled, tools_for as blind_tools
    semantic_review = is_review_stage(stage)
    blind_question = (semantic_review or stage.startswith("question")) and blind_enabled(plan)
    if semantic_review and tools:
        raise ValueError("Concept evidence reviewer must not have tools")
    if (semantic_review or stage.startswith("question")) and not blind_question:
        raise ValueError(
            "Historical dataset-visible question generation is disabled. Start a new execution "
            "with dataset-blind questions; saved questions and results remain unchanged."
        )
    from memstara.pipeline.hybrid import BASE_CALL, baseline_scope

    if BASE_CALL.get():
        plan = baseline_scope(plan)

    skill_authored_stage = stage.split("#", 1)[0] in ("interpret", "interpreter", "report")
    if skill_authored_stage:
        # Supply input metadata, not a second set of report-writing rules.
        configuration = ((plan or {}).get("research_profile") or {}).get("configuration")
        if configuration:
            layers.append("research_input_metadata")
            prompt += "\n\nResearch input metadata:\n" + json.dumps(
                {
                    key: configuration[key]
                    for key in ("target", "data_mode", "knowledge_mode", "missing_policy", "predictor_types")
                    if key in configuration
                },
                ensure_ascii=False,
            )
    elif not blind_question:
        research = research_instructions((plan or {}).get("research_profile"))
        prompt += research
        if research:
            layers.append("research_contract")
    if stage.startswith(("hypothesis", "question")) and not blind_question:
        from memstara.pipeline.feature_selection import scoped, hypothesis_tools, instructions as selection_instructions

        wave = max(0, (loop or 1) - 1)
        prompt += selection_instructions(plan, wave)
        layers.append("feature_selection_policy")
        tools = hypothesis_tools(tools, plan, wave)
        plan = scoped(plan, wave)
        from memstara.pipeline.question_contract import knowledge_reasoning_instructions

        # Keep these rules visible after the potentially long predictor catalog
        # and regeneration context, including for historical frozen system prompts.
        prompt += knowledge_reasoning_instructions(plan)
        layers.append("knowledge_reasoning_policy")
        from memstara.pipeline.selection_search import instructions as search_instructions
        search = search_instructions(plan, wave)
        if search:
            prompt += search
            layers.append("csv_similarity_and_unique_combination_policy")
        from memstara.pipeline.continuation_review import record_and_proceed
        if record_and_proceed(plan):
            from memstara.pipeline.evidence_review import instructions as evidence_instructions
            prompt += evidence_instructions(plan, wave, "question" if stage.startswith("question") else "hypothesis")
            layers.append("record_and_proceed_evidence_policy")
    if stage.split("#", 1)[0] == "ml":
        from memstara.ml_task_inputs import INSTRUCTIONS as ml_input_instructions

        # Operational binding also applies when replaying a frozen older prompt.
        prompt += "\n\n" + ml_input_instructions
        layers.append("ml_task_input_contract")
    tools = filter_tools(tools, plan)
    if blind_question:
        tools = blind_tools(tools, plan)
    if enabled(plan) and not skill_authored_stage and not blind_question:
        prompt += "\n" + INSTRUCTIONS
        layers.append("no_okf_ablation_policy")
    check_primary_tools(stage, tools, plan)

    return PreparedCall(plan, prompt, tools, blind_question, semantic_review, tuple(layers))


def response_text(output, stage):
    """Motoro may return a result envelope or a direct structured reviewer response."""
    try:
        value = json.loads(output or "")
        if is_review_stage(stage) and isinstance(value, dict) and "result" not in value:
            return output
        return str(value.get("result", ""))
    except (json.JSONDecodeError, TypeError, AttributeError):
        return output or ""
