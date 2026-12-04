# To trace how this module is used, follow its import in snapshot.py and call_policy.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_selection_search.py and
# ../../../tests/test_v1_configuration.py.
"""Isolate model-only discovery using the frozen retrieval condition."""

VERSION = "isolated_no_knowledge_v1"


def selected(plan, wave):
    from memstara.knowledge_sources.exploration_sources import provider_for
    return bool(plan) and not provider_for(plan).external


# For a worked input to scope(), see
# test_historical_unisolated_controls_cannot_resume_under_new_label in
# ../../../tests/test_no_knowledge_isolation.py.
def scope(plan, wave):
    if not selected(plan, wave):
        return plan
    if plan.get("no_knowledge_isolation") != VERSION and plan.get("knowledge_policy", {}).get("mode") != "no_okf":
        raise ValueError(
            "This historical no-knowledge execution was not isolated. Start a new execution; "
            "existing results cannot be relabeled as an OKF-free control."
        )
    profile = plan.get("research_profile") or {}
    configuration = profile.get("configuration", {})
    return {
        **plan,
        "no_knowledge_condition": True,
        "knowledge_policy": {"mode": "no_okf", "retrieval_enabled": False},
        "knowledge_mode": "llm_only",
        "knowledge_hashes": {},
        "knowledge_path": "",
        "experiment_policy": {"version": "independent_replicates_v1", "prior_outcome_feedback": False},
        "research_profile": {"configuration": {**configuration, "knowledge_mode": "llm_only", "knowledge_path": ""}}
        if profile
        else None,
    }


# For a worked input to tools_for_condition(), see
# test_new_no_knowledge_tools_allow_only_local_review_plus_original_tools in
# ../../../tests/test_submission_evidence_review.py.
def tools_for_condition(tools, plan=None):
    # No arbitrary reference reader, prior-question catalog, memory, documents,
    # external knowledge retrieval, web, or raw data access. The controller claims the exact
    # assigned question; the agent receives its verified contract inline.
    allowed = {"lookup_predictor_catalog", "propose_questions", "create_task"}
    from memstara.evaluation import active_plan
    from memstara.pipeline.evidence_review import enabled as review_enabled
    plan = active_plan() if plan is None else plan
    from memstara.pipeline.selection_search import enabled as search_enabled
    if search_enabled(plan):
        allowed.update({"match_concepts", "match_concept"})
    if review_enabled(plan):
        allowed.add("review_candidate")
    result = []
    for tool in tools:
        name = tool.get("tool_name") or tool.get("name")
        if name not in allowed:
            continue
        item = dict(tool)
        if name == "propose_questions":
            item["description"] = (
                "Save a model-knowledge question for this run and wave. Use predictor_concepts, "
                "rationale and proposed_mapping with exact CSV columns. Set source_ids=[] and source_tags=[], "
                'and source_id="" in every mapping. No retrieved evidence or prior-outcome lineage is permitted.'
            )
        elif name == "create_task":
            item["description"] = (
                "Save the assigned, controller-claimed question as a task. Preserve its exact "
                "question_id, trial, perspective and hypothesis. Supply validated CSV columns and feature_mapping. "
                'Use okf_concept_ids=[], path_uses=[], and source_id="". Never claim retrieved evidence.'
            )
        result.append(item)
    return result
