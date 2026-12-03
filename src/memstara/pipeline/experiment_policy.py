# To trace how this module is used, follow its import in snapshot.py and blind_matching.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_concept_path_review.py and
# ../../../tests/test_independent_experiment_policy.py.
"""One outcome-isolated scientific policy for newly frozen MVP experiments."""

import json
from typing import Any

from memstara.corpus_skills import okf_source_path

VERSION = "independent_replicates_v1"
MATCH_COSINE_MINIMUM = 0.85
MAX_MATCHES_PER_CONCEPT = 5


def enabled(plan):
    return (plan or {}).get("experiment_policy", {}).get("version") == VERSION


# For a worked input to freeze(), see test_conflicting_new_options_fail_before_agents in
# ../../../tests/test_independent_experiment_policy.py.
def freeze(state, args: Any, previous=None):
    """Keep historical scientific contracts intact; new runs never learn from scores."""
    retry = getattr(args, "retry_experiment_policy", "")
    source_run = getattr(args, "retry_source_run", "")
    if previous is None and source_run:
        if not retry:
            raise ValueError("Retry requires the original experiment policy; do not change feedback semantics")
        previous = json.loads(retry)
        if (previous.get("dataset_sha256"), previous.get("y_column")) != (state["dataset_sha256"], state["y_column"]):
            raise ValueError("Retry experiment policy belongs to different inputs")
    if previous is not None:
        state["hypothesis_policy"] = previous.get("hypothesis_policy", {})
        if "experiment_policy" in previous:
            state["experiment_policy"] = previous["experiment_policy"]
        return
    if state.get("mode") == "report_only":
        return
    if getattr(args, "hypothesis_mode", "matcher_no_feedback") == "matcher_no_feedback":
        if state.get("comparison_policy", {}).get("baseline_columns"):
            raise ValueError("matcher_no_feedback uses matched predictors only; fixed baseline additions are incompatible")
        state["hypothesis_policy"]["mode"] = "matcher_no_feedback"
        state["hypothesis_policy"]["concept_registration_tool"] = "register_concepts"
        state["hypothesis_policy"]["no_knowledge_matching"] = "blind_v1"
        if state.get("knowledge_mode") == "llm_only":
            state["hypothesis_policy"]["llm_only_exploration"] = True
        else:
            state["hypothesis_policy"]["okf_topic_search"] = True
            from memstara.pipeline.concept_path_review import VERSION as review_version

            state["hypothesis_policy"]["concept_path_citations"] = True
            state["hypothesis_policy"]["concept_path_review"] = review_version
            state["hypothesis_policy"]["prediction_edge_search"] = True
            source_paths = [okf_source_path(name) for name in state.get("knowledge_hashes", {})]
            if any(name.startswith("addiction-kb/predictions/edges/") and not name.endswith("/index.md")
                   for name in source_paths):
                from memstara.pipeline.source_discovery import PREDICTION_LEADS

                state["hypothesis_policy"]["prediction_leads"] = PREDICTION_LEADS
                state["hypothesis_policy"]["prediction_lead_review"] = "selected_row_v1"
                state["hypothesis_policy"]["prediction_edge_review"] = "search_and_review_v1"
            if any(name.startswith("addiction-kb/") and not name.startswith("addiction-kb/predictions/")
                   for name in source_paths):
                from memstara.pipeline.source_discovery import GRAPH_COMPARISON

                state["hypothesis_policy"]["existing_graph_review"] = GRAPH_COMPARISON
                state["hypothesis_policy"]["recover_graph_alternative"] = True
                from memstara.pipeline.source_extraction import VERSION as extraction_version
                state["hypothesis_policy"]["source_candidate_extraction"] = extraction_version
            if any(name.startswith(("hiv-suppression/", "addiction-kb/")) for name in source_paths):
                state["hypothesis_policy"]["source_specific_search"] = True
                from memstara.pipeline.source_discovery import AGENT_LABEL, EXPLORATORY, PER_SOURCE, TYPED_READ
                state["hypothesis_policy"].update(
                    random_read=PER_SOURCE, source_discovery=PER_SOURCE, source_followup=TYPED_READ,
                    candidate_retention=EXPLORATORY, concept_label_policy=AGENT_LABEL,
                    read_each_before_registration=True
                )
        state["hypothesis_policy"]["minimum_cosine_similarity"] = MATCH_COSINE_MINIMUM
        state["hypothesis_policy"]["max_matches_per_concept"] = MAX_MATCHES_PER_CONCEPT
        from memstara.pipeline.prompts import load_prompt

        state["hypothesis_policy"]["final_feature_review"] = {
            "version": "hypothesis_agent_v1",
            "prompt": load_prompt("board/final_feature_review")["system_prompt"],
        }
    if state.get("controlled_comparison"):
        return
    if getattr(args, "no_curator", False):
        raise ValueError("New MVP experiments require knowledge-driven question generation")
    if getattr(args, "continuous", False):
        raise ValueError("New MVP experiments require a finite replicate schedule")
    state["experiment_policy"] = {
        "version": VERSION,
        "prior_outcome_feedback": False,
        "operational_records": "retained_not_supplied_to_hypothesis",
        "question_scope": "current_replicate",
    }
    state["hypothesis_policy"] = {
        **state["hypothesis_policy"],
        "version": "knowledge_only_v1",
        "kind": "independent_combination",
        "prior_ml_feedback": False,
        "refinement": "none",
        "combination_questions": "independent_combination_questions_v1",
    }
