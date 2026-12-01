"""Frozen original-column selection policy for web All Combinations runs."""

import hashlib
import json
import random

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")

VERSION = "original_predictors_4_20_v1"


def freeze(plan, *, minimum=4):
    """Use the frozen eligible catalog; never inspect outcomes or model scores."""
    columns = [r["column"] for r in plan["feature_context"]["features"]]
    if len(columns) < minimum or len(set(columns)) != len(columns) or plan["y_column"] in columns:
        threshold = "four" if minimum == 4 else "one"
        raise ValueError(
            _guidance_text("all_combinations_requires_at_least_threshold_distinct").format(threshold=threshold)
        )
    # Separate baseline additions would invalidate the sampled condition and its size.
    if plan.get("comparison_policy", {}).get("baseline_columns"):
        raise ValueError(_guidance_text("4_20_feature_selection_requires_an_empty"))
    return {
        "version": VERSION,
        "minimum": minimum,
        "maximum": len(columns) if minimum == 1 else 20,
        "seed": plan["evaluation"]["seed"],
        "eligible_features": columns,
        "pool_sha256": hashlib.sha256(json.dumps(columns, ensure_ascii=False).encode()).hexdigest(),
        "pool_source": (
            "frozen_complete_predictor_catalog"
            if plan["feature_context"].get("eligibility")
            else "frozen_header_catalog"
        ),
        **(
            {"eligibility": plan["feature_context"]["eligibility"]}
            if plan["feature_context"].get("eligibility")
            else {}
        ),
        "dataset_sha256": plan["dataset_sha256"],
    }


def context(plan, wave):
    policy = (plan or {}).get("feature_selection_policy")
    if not policy:
        return None
    if policy.get("version") != VERSION:
        raise ValueError(_guidance_text("unsupported_feature_selection_policy"))
    if type(wave) is not int or wave < 0:
        raise ValueError(_guidance_text("feature_selection_requires_a_nonnegative_loop_index"))
    from memstara.combinations import loop_flavors

    flavors = loop_flavors(plan["combination_plan"], wave + 1)
    skill = next(a["id"] for a in flavors["agents"] if a["stage"] == "hypothesis")
    from memstara.pipeline.stage_contracts import hypothesis_mode

    pool = policy["eligible_features"]
    count = plan.get("controlled_comparison", {}).get("feature_count")
    minimum, maximum = count or 4, count or 20
    required = seed = None
    if hypothesis_mode(plan, wave) == "matcher_no_feedback":
        mode, sampling = "matcher_no_feedback", "cosine_threshold"
        minimum, maximum = 1, len(pool)
        limit = plan["hypothesis_policy"].get("uniform_subset_on_overflow")
        if plan["hypothesis_policy"].get("final_feature_review"):
            sampling = "cosine_threshold_then_hypothesis_review"
        elif limit is not None:
            maximum = min(limit, maximum)
            sampling = "cosine_threshold_then_uniform_subset_on_overflow"
    elif skill == "heart-failure-all":
        mode, sampling = "all", "all_eligible"
        minimum = maximum = len(pool)
        required = list(pool)
    elif skill == "random_features":
        mode = "random"
        sampling = "fixed_count_without_replacement" if count else "uniform_count_then_without_replacement"
        seed = int.from_bytes(hashlib.sha256(f"{policy['seed']}:{wave}".encode()).digest()[:4], "big")
        rng = random.Random(seed)
        required = rng.sample(pool, count if count is not None else rng.randint(4, min(20, len(pool))))
    else:
        mode, sampling = "guided", "llm"
    return {
        "version": VERSION,
        "mode": mode,
        "minimum": minimum,
        "maximum": maximum,
        "seed": seed,
        "required_features": required,
        "sampling": sampling,
        "pool_sha256": policy["pool_sha256"],
        "pool_size": len(pool),
        "pool_source": policy["pool_source"],
        "dataset_sha256": policy["dataset_sha256"],
        "run_tag": plan["run_tag"],
        "pipeline_id": plan.get("pipeline_id", ""),
        "loop": wave + 1,
        "combination": flavors["combination"],
        "skill": skill,
    }


def scoped(plan, wave):
    from memstara.pipeline.no_knowledge import scope

    plan = scope(plan, wave)
    selected = context(plan, wave)
    if not selected or selected["mode"] != "random":
        return plan
    return {
        **plan,
        "knowledge_policy": {"mode": "no_okf", "retrieval_enabled": False},
        "hypothesis_policy": {
            **plan.get("hypothesis_policy", {}),
            "version": "random_feature_control_v1",
            "prior_ml_feedback": False,
        },
    }


def validate(columns, plan, trial):
    selected = context(plan, trial)
    if selected is None:
        return None
    if selected["mode"] == "matcher_no_feedback":
        pool = plan["feature_selection_policy"]["eligible_features"]
        if (not isinstance(columns, list) or not columns or columns != list(dict.fromkeys(columns))
                or len(columns) > selected["maximum"] or plan["y_column"] in columns or set(columns) - set(pool)):
            raise ValueError(_guidance_text("matcher_handoff_requires_distinct_eligible_predictors"))
        return {**selected, "actual_count": len(columns), "features": list(columns)}
    from memstara.pipeline.continuation_review import record_and_proceed
    advisory = record_and_proceed(plan) and selected["mode"] == "guided"
    if (
        not isinstance(columns, list)
        or any(not isinstance(c, str) for c in columns)
        or not columns
        or (not advisory and selected["mode"] != "all" and not 4 <= len(columns) <= 20)
        or len(set(columns)) != len(columns)
    ):
        raise ValueError(_guidance_text("select_4_20_distinct_original_predictor"))
    if plan["y_column"] in columns or set(columns) - set(plan["feature_selection_policy"]["eligible_features"]):
        raise ValueError(_guidance_text("predictors_must_belong_to_the_frozen"))
    outside_range = not selected["minimum"] <= len(columns) <= selected["maximum"]
    if outside_range and not advisory:
        raise ValueError(_guidance_text("use_the_exact_feature_count_frozen"))
    if selected["mode"] in ("random", "all") and columns != selected["required_features"]:
        raise ValueError(_guidance_text("use_exactly_the_server_sampled_random"))
    result = {**selected, "actual_count": len(columns), "features": list(columns)}
    if advisory and outside_range:
        result["requirement_exception"] = {
            "code": "feature_count_outside_requested_range",
            "status": "confirmed_issue",
            "required_minimum": selected["minimum"],
            "required_maximum": selected["maximum"],
            "actual_count": len(columns),
            "execution_effect": "continue_with_recorded_exception",
            "reason": _guidance_text("submitted_eligible_original_predictors_requested_range").format(
                column_count=len(columns), minimum=selected["minimum"], maximum=selected["maximum"]
            ),
        }
    return result


def instructions(plan, wave):
    selected = context(plan, wave)
    if selected is None or selected["mode"] == "matcher_no_feedback":
        return ""
    if selected["mode"] == "all":
        return (
            ("\n" + _guidance_text("feature_selection_input") + " ")
            + json.dumps(selected, ensure_ascii=False)
            + ("\n" + _guidance_text("use_exactly_required_features_in_the"))
        )
    message = (
        ("\n" + _guidance_text("feature_selection_input") + " ")
        + json.dumps(selected, ensure_ascii=False)
        + ("\n" + _guidance_text("select_4_20_distinct_original_columns") + " ")
    )
    from memstara.pipeline.continuation_review import record_and_proceed
    if record_and_proceed(plan) and selected["mode"] == "guided":
        message = (
            ("\n" + _guidance_text("feature_selection_input") + " ")
            + json.dumps(selected, ensure_ascii=False)
            + ("\n" + _guidance_text("record_and_proceed_policy_aim_for") + " ")
        )
    if selected["mode"] == "random":
        message += _guidance_text("this_is_a_random_feature_control") + " "
    if selected["minimum"] == selected["maximum"]:
        message += (
            _guidance_text("this_matched_comparison_requires_exactly_original").format(minimum=selected["minimum"])
            + " "
        )
    return message


def hypothesis_tools(tools, plan, wave):
    """Only the random condition removes knowledge retrieval and semantic remapping."""
    from memstara.pipeline.no_knowledge import selected as no_knowledge, tools_for_condition, scope
    from memstara.pipeline.hybrid import BASE_CALL, BASE_TOOLS

    if BASE_CALL.get():
        return [t for t in tools if (t.get("tool_name") or t.get("name")) in BASE_TOOLS]

    if no_knowledge(plan, wave):
        scope(plan, wave)  # Fail closed for historical, unisolated controls.
        return tools_for_condition(tools, plan)
    selected = context(plan, wave)
    if not selected or selected["mode"] != "random":
        return tools
    from memstara.pipeline.ablation import filter_tools

    return [
        t
        for t in filter_tools(tools, scoped(plan, wave))
        if (t.get("tool_name") or t.get("name")) not in ("match_concept", "match_concepts")
    ]


def validate_measured(features, selection):
    """A result describes the original predictors actually fitted, never an agent claim."""
    if (
        not isinstance(features, list)
        or any(not isinstance(c, str) for c in features)
        or len(features) != len(selection["features"])
        or set(features) != set(selection["features"])
    ):
        raise ValueError(_guidance_text("measured_predictors_differ_from_the_frozen_hypothesis"))
    return features
