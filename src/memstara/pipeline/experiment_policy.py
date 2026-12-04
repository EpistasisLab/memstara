# To trace how this module is used, follow its import in snapshot.py and concept_feature_matching.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_graph_path_assessment.py and
# ../../../tests/test_independent_experiment_policy.py.
"""One outcome-isolated scientific policy for newly frozen MVP experiments."""

import json
from typing import Any

from memstara.knowledge_sources.exploration_sources import freeze_reading_policy

VERSION = "independent_replicates_v1"
MATCH_COSINE_MINIMUM = 0.85
MAX_MATCHES_PER_CONCEPT = 5


def final_selection_record(fields):
    """Read the final selection settings or counts."""
    return fields.get("final_feature_selection")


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
        policy = previous.get("hypothesis_policy", {})
        if policy.get("mode") == "matcher_no_feedback":
            policy["minimum_cosine_similarity"] = MATCH_COSINE_MINIMUM
    if previous is not None:
        state["hypothesis_policy"] = previous.get("hypothesis_policy", {})
        if "experiment_policy" in previous:
            state["experiment_policy"] = previous["experiment_policy"]
        hypothesis = state["hypothesis_policy"]
        if hypothesis.get("mode") == "matcher_no_feedback":
            if (hypothesis.get("max_matches_per_concept") != MAX_MATCHES_PER_CONCEPT
                    or not hypothesis.get("final_feature_selection")):
                raise ValueError("Unsupported hypothesis selection policy. Start a new experiment.")
        return
    if state.get("mode") == "report_only":
        return
    if getattr(args, "hypothesis_mode", "matcher_no_feedback") == "matcher_no_feedback":
        if state.get("comparison_policy", {}).get("baseline_columns"):
            raise ValueError("matcher_no_feedback uses matched predictors only; fixed baseline additions are incompatible")
        state["hypothesis_policy"]["mode"] = "matcher_no_feedback"
        state["hypothesis_policy"]["concept_registration_tool"] = "register_concepts"
        state["hypothesis_policy"]["no_knowledge_matching"] = "concept_feature_matching_v1"
        freeze_reading_policy(state)
        state["hypothesis_policy"]["minimum_cosine_similarity"] = MATCH_COSINE_MINIMUM
        state["hypothesis_policy"]["max_matches_per_concept"] = MAX_MATCHES_PER_CONCEPT
        from memstara.pipeline.prompts import load_prompt

        state["hypothesis_policy"]["final_feature_selection"] = {
            "version": "hypothesis_agent_v1",
            "prompt": load_prompt("board/final_feature_selection")["system_prompt"],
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
