"""One post-exploration hypothesis decision under the caller's exploration lock."""

import json

from memstara.pipeline.blind_matching import reviewed_columns


class ReviewInputTooLarge(ValueError):
    """The complete candidate set does not fit this deployment."""


def check_input_size(model, messages, tools):
    from litellm import model_cost, token_counter

    # Private deployment aliases can lack a published ceiling. The endpoint then
    # validates the same complete request; the controller never truncates it.
    limit = model_cost.get(model, {}).get("max_input_tokens")
    if limit and token_counter(model=model, messages=messages, tools=tools) > limit:
        raise ReviewInputTooLarge("The complete candidate list exceeds the model input limit")


async def review_candidates(conn, exploration, plan, skill, ask, submit_tool):

    rows = await conn.fetch(
        """SELECT c.concept_id, c.concept_name, c.rationale, m.feature_name, m.cosine_similarity
           FROM memstara_hypothesis_concepts c LEFT JOIN memstara_hypothesis_feature_matches m USING(concept_id)
           WHERE c.exploration_id=$1 ORDER BY c.concept_id, m.feature_name""", exploration,
    )
    concepts = {}
    matches = {}
    for row in rows:
        cid = row["concept_id"]
        concepts[cid] = {"id": cid, "name": row["concept_name"], "rationale": row["rationale"]}
        if row["feature_name"] is not None:
            matches.setdefault(row["feature_name"], []).append({"concept_id": cid, "cosine": row["cosine_similarity"]})
    if not matches:
        return

    candidates = [
        {"column": f["column"], "meaning": f.get("meaning", ""), "matches": matches[f["column"]]}
        for f in plan["feature_context"]["features"] if f["column"] in matches
    ]
    if len(candidates) != len(matches) or plan["y_column"] in matches:
        raise ValueError("Review candidates differ from the frozen predictor scope")
    payload = {
        "objective": plan.get("question"), "target": plan["y_column"], "hypothesis_skill": skill,
        "concepts": list(concepts.values()), "candidates": candidates,
    }
    system = plan["hypothesis_policy"]["final_feature_review"]["prompt"]
    if skill:
        definition = plan["prompts"].get(f"board/blind_exploration:{skill}", {})
        body = definition.get("skill_body")
        if not body or body not in definition["system_prompt"]:
            raise ValueError("Missing the hypothesis skill used in the frozen exploration prompt")
        system = f"Original hypothesis skill ({skill}):\n{body}\n\nFinal selection procedure:\n{system}"
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
    try:
        response = await ask(plan, messages, tools=[submit_tool])
    except ReviewInputTooLarge:
        raise
    except Exception as exc:
        raise ValueError(f"Final review request failed ({type(exc).__name__})") from exc
    calls = response.get("tool_calls") or []
    if len(calls) != 1 or calls[0]["function"]["name"] != "submit_final_features":
        raise ValueError("Final review requires one submit_final_features response")
    args = json.loads(calls[0]["function"]["arguments"])
    if not isinstance(args, dict) or set(args) != {"columns"}:
        raise ValueError("Final review requires a columns array")
    columns = reviewed_columns(args, matches, plan)
    decision = {"columns": columns, "input": payload, "usage_record": response.get("usage_record")}
    await conn.execute(
        """UPDATE memstara_hypothesis_explorations SET final_feature_review=$2, technical_error=''
           WHERE exploration_id=$1""", exploration, json.dumps(decision),
    )
