# To trace how this module is used, follow its import in board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_stage_contracts.py and
# ../../../tests/test_shared_document_roles.py.
"""Prepare one call's effective input and tool boundary, without executing a model.

Composition order is explicit here: scoped knowledge policy, frozen input contract,
stage instructions, tool filters, and the final boundary check. Selected skill/system
prompts stay in the frozen agent definition; this module builds the user input only.
"""
import json
from dataclasses import dataclass
from typing import Any

from memstara.pipeline.archived_concept_assessment import is_archived_assessment_stage


@dataclass(frozen=True)
class PreparedCall:
    plan: dict | None
    prompt: str
    tools: list[dict[str, Any]]
    isolated_question_inputs: bool
    semantic_review: bool
    instruction_layers: tuple[str, ...]


# For a worked input to prepare_call(), see test_reference_is_additive_and_only_for_ml in
# ../../../tests/test_shared_document_roles.py.
def prepare_call(stage, prompt, tools, plan, loop):
    layers = ["stage_driver_input"]
    from memstara.pipeline.scientific_policy import check_primary_tools

    from memstara.pipeline.ablation import filter_tools

    from memstara.pipeline.no_knowledge import scope as knowledge_scope

    plan = knowledge_scope(plan, max(0, (loop or 1) - 1))
    from memstara.pipeline.question_isolation import enabled as question_isolation_enabled, tools_for as question_tools_for
    semantic_review = is_archived_assessment_stage(stage)
    isolate_question_inputs = (semantic_review or stage.startswith("question")) and question_isolation_enabled(plan)
    if semantic_review and tools:
        raise ValueError("Concept evidence reviewer must not have tools")
    if (semantic_review or stage.startswith("question")) and not isolate_question_inputs:
        raise ValueError(
            "Historical dataset-visible question generation is disabled. Start a new execution "
            "with isolated question inputs; saved questions and results remain unchanged."
        )
    from memstara.pipeline.hybrid import BASE_CALL, baseline_scope

    if BASE_CALL.get():
        plan = baseline_scope(plan)

    if stage.startswith(("hypothesis", "question")) and not isolate_question_inputs:
        from memstara.pipeline.feature_selection import scoped, hypothesis_tools

        wave = max(0, (loop or 1) - 1)
        tools = hypothesis_tools(tools, plan, wave)
        plan = scoped(plan, wave)
    if not isolate_question_inputs and plan:
        configuration = (plan.get("research_profile") or {}).get("configuration") or {}
        metadata = {key: configuration[key] for key in (
            "target", "data_mode", "knowledge_mode", "missing_policy", "predictor_types"
        ) if key in configuration}
        if stage.split("#")[0] == "ml" and plan.get("ml_reference_documents"):
            metadata["reference_documents"] = plan["ml_reference_documents"]
        if metadata:
            task = json.loads(prompt)
            if not isinstance(task, (dict, list)):
                raise ValueError("Expected structured stage task data")
            prompt = json.dumps({"task": task, "research_input": metadata}, ensure_ascii=False)
            layers.append("research_input_metadata")
    tools = filter_tools(tools, plan)
    if isolate_question_inputs:
        tools = question_tools_for(tools, plan)
    check_primary_tools(stage, tools, plan)

    return PreparedCall(plan, prompt, tools, isolate_question_inputs, semantic_review, tuple(layers))


def response_text(output, stage):
    """Motoro may return a result envelope or a direct structured reviewer response."""
    try:
        value = json.loads(output or "")
        if is_archived_assessment_stage(stage) and isinstance(value, dict) and "result" not in value:
            return output
        return str(value.get("result", ""))
    except (json.JSONDecodeError, TypeError, AttributeError):
        return output or ""
