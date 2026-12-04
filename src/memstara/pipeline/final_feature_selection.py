# To trace how this module is used, follow its import in hypothesis_exploration.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_empty_selection.py and
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
"""One post-exploration hypothesis decision under the caller's exploration lock."""

from memstara.pipeline.experiment_policy import MATCH_COSINE_MINIMUM, final_selection_record

import json

from memstara.pipeline.concept_feature_matching import validate_selected_columns
from memstara.pipeline import empty_selection


class SelectionInputTooLarge(ValueError):
    """The complete candidate set does not fit this deployment."""


def check_input_size(model, messages, tools):
    from litellm import model_cost, token_counter

    # Private deployment aliases can lack a published ceiling. The endpoint then
    # validates the same complete request; the controller never truncates it.
    limit = model_cost.get(model, {}).get("max_input_tokens")
    if limit and token_counter(model=model, messages=messages, tools=tools) > limit:
        raise SelectionInputTooLarge("The complete candidate list exceeds the model input limit")


# For a worked input to select_final_features(), see
# test_empty_selection_links_every_match_but_keeps_evidence_out_of_selection_input in
# ../../../tests/test_empty_selection.py.
async def select_final_features(conn, exploration, plan, skill, ask, submit_tool):

    rows = await conn.fetch(
        """SELECT DISTINCT m.feature_name
           FROM memstara_hypothesis_concepts c JOIN memstara_hypothesis_feature_matches m USING(concept_id)
           WHERE c.exploration_id=$1 AND m.cosine_similarity >= $2""", exploration, MATCH_COSINE_MINIMUM,
    )
    # Pool by dataset column name here. The database still has one row for each individual
    # concept-to-column association.
    matched_names = {row["feature_name"] for row in rows}
    if not matched_names:
        return

    candidates = [
        f["column"] for f in plan["feature_context"]["features"] if f["column"] in matched_names
    ]
    if len(candidates) != len(matched_names) or plan["y_column"] in matched_names:
        raise ValueError("Candidate columns differ from the frozen predictor scope")
    # The model sees one list of unique column names. Per-concept similarities and evidence
    # remain available in the saved matching records.
    payload = {
        "objective": plan.get("question"), "target": plan["y_column"], "hypothesis_skill": skill,
        "candidates": candidates,
    }
    selection = final_selection_record(plan["hypothesis_policy"])
    if not selection or not selection.get("prompt"):
        raise ValueError("Missing frozen final feature selection prompt")
    system = selection["prompt"]
    if skill:
        definition = plan["prompts"].get(f"board/hypothesis_exploration:{skill}", {})
        # Reuse the exact skill from discovery so the final selector evaluates candidates under
        # the same research perspective.
        body = definition.get("skill_body")
        if not body or body not in definition["system_prompt"]:
            raise ValueError("Missing the hypothesis skill used in the frozen exploration prompt")
        system = body + "\n\n" + system
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
    try:
        response = await ask(plan, messages, tools=[submit_tool])
        rejected_usage = None
        if response.get("invalid_arguments"):
            # Motoro rejected the call before dispatch. The same frozen request can be
            # retried once without creating a second selection or altering the prompt.
            rejected_usage = response.get("usage_record") or {}
            response = await ask(plan, messages, tools=[submit_tool])
    except SelectionInputTooLarge:
        raise
    except Exception as exc:
        raise ValueError(f"Final feature selection request failed ({type(exc).__name__})") from exc
    calls = response.get("tool_calls") or []
    if len(calls) != 1 or calls[0]["function"]["name"] != "submit_final_features":
        raise ValueError("Final feature selection requires one submit_final_features response")
    args = json.loads(calls[0]["function"]["arguments"])
    if not isinstance(args, dict) or "columns" not in args or args.keys() - {"columns", "exclusion_reason", "excluded_candidate_groups"}:
        raise ValueError("Final feature selection requires a columns array")
    columns = validate_selected_columns(args, matched_names, plan)
    # Compare payload["candidates"] (all offered names) with columns (the agent's validated
    # choices). Save both below; explore() next calls concept_feature_matching.handoff().
    decision = {"columns": columns, "input": payload, "usage_record": response.get("usage_record")}
    if rejected_usage is not None:
        decision["rejected_attempt_usage"] = rejected_usage
    reason = args.get("exclusion_reason")
    if not columns and isinstance(reason, str) and reason.strip():
        decision["exclusion_reason"] = reason.strip()
    if not columns:
        decision["empty_selection_audit"] = await empty_selection.audit(
            conn, exploration, args.get("excluded_candidate_groups", []))
    await conn.execute(
        """UPDATE memstara_hypothesis_explorations SET final_feature_selection=$2, technical_error=''
           WHERE exploration_id=$1""", exploration, json.dumps(decision),
    )
