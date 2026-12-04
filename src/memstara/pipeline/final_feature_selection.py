# The HypothesisAgent uses these helpers under the controller’s exploration lock.
# For concrete inputs and expected outcomes, see ../../../tests/test_empty_selection.py and
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
"""One post-exploration hypothesis decision under the caller's exploration lock."""

import json

from memstara.pipeline import empty_selection
from memstara.pipeline.experiment_policy import MATCH_COSINE_MINIMUM


class SelectionInputTooLarge(ValueError):
    """The complete candidate set does not fit this deployment."""


def check_input_size(model, messages, tools):
    from litellm import model_cost, token_counter

    # Private deployment aliases can lack a published ceiling. The endpoint then
    # validates the same complete request; the controller never truncates it.
    limit = model_cost.get(model, {}).get("max_input_tokens")
    if limit and token_counter(model=model, messages=messages, tools=tools) > limit:
        raise SelectionInputTooLarge("The complete candidate list exceeds the model input limit")


async def matched_candidates(conn, exploration, plan):
    """Pool eligible matches in frozen dataset order."""
    rows = await conn.fetch(
        """SELECT DISTINCT m.feature_name
           FROM memstara_hypothesis_concepts c JOIN memstara_hypothesis_feature_matches m USING(concept_id)
           WHERE c.exploration_id=$1 AND m.cosine_similarity >= $2""", exploration, MATCH_COSINE_MINIMUM,
    )
    # Pool by dataset column name here. The database still has one row for each individual
    # concept-to-column association.
    matched_names = {row["feature_name"] for row in rows}
    if not matched_names:
        return []

    candidates = [
        f["column"] for f in plan["feature_context"]["features"] if f["column"] in matched_names
    ]
    if len(candidates) != len(matched_names) or plan["y_column"] in matched_names:
        raise ValueError("Candidate columns differ from the frozen predictor scope")
    return candidates


async def save_selection(conn, exploration, decision, excluded_groups):
    """Persist the validated decision and any per-concept empty selection audit."""
    if not decision["columns"]:
        decision["empty_selection_audit"] = await empty_selection.audit(
            conn, exploration, excluded_groups)
    await conn.execute(
        """UPDATE memstara_hypothesis_explorations SET final_feature_selection=$2, technical_error=''
           WHERE exploration_id=$1""", exploration, json.dumps(decision),
    )


async def select_final_features(conn, exploration, plan, skill, ask, submit_tool):
    """Run a standalone final decision for an already assigned skill."""
    from memstara.agents.hypothesis import HypothesisAgent

    agent = HypothesisAgent(conn, plan, skill, discovery_turn=None, selection_turn=ask)
    await agent.select_features(exploration, submit_tool=submit_tool)
