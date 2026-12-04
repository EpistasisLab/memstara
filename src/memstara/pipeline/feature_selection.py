# To trace how this module is used, follow its import in hybrid.py and snapshot.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_feature_selection.py and
# ../../../tests/test_selection_search.py.
"""Frozen original-column selection policy for web All Combinations runs."""

from memstara.pipeline.experiment_policy import final_selection_record

import hashlib
import json
import random

VERSION = "original_predictors_4_20_v1"


# For a worked input to freeze(), see
# test_no_silent_baseline_additions_or_changes_to_selected_pipeline in
# ../../../tests/test_feature_selection.py.
def freeze(plan, *, minimum=4):
    """Use the frozen eligible catalog; never inspect outcomes or model scores."""
    columns = [r["column"] for r in plan["feature_context"]["features"]]
    if len(columns) < minimum or len(set(columns)) != len(columns) or plan["y_column"] in columns:
        threshold = "four" if minimum == 4 else "one"
        raise ValueError(f"All Combinations requires at least {threshold} distinct eligible predictors")
    # Separate baseline additions would invalidate the sampled condition and its size.
    if plan.get("comparison_policy", {}).get("baseline_columns"):
        raise ValueError("4–20 feature selection requires an empty fixed baseline; no predictors may be added")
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


# For a worked input to context(), see test_data_handoff_blocks_changed_predictors_before_ml in
# ../../../tests/test_feature_selection.py.
def context(plan, wave):
    policy = (plan or {}).get("feature_selection_policy")
    if not policy:
        return None
    if policy.get("version") != VERSION:
        raise ValueError("Unsupported feature selection policy")
    if type(wave) is not int or wave < 0:
        raise ValueError("Feature selection requires a nonnegative Loop index")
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
        if final_selection_record(plan["hypothesis_policy"]):
            sampling = "cosine_threshold_then_hypothesis_selection"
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


# For a worked input to validate(), see test_guided_count_boundaries in
# ../../../tests/test_feature_selection.py.
def validate(columns, plan, trial):
    selected = context(plan, trial)
    if selected is None:
        return None
    if selected["mode"] == "matcher_no_feedback":
        pool = plan["feature_selection_policy"]["eligible_features"]
        if (not isinstance(columns, list) or not columns or columns != list(dict.fromkeys(columns))
                or len(columns) > selected["maximum"] or plan["y_column"] in columns or set(columns) - set(pool)):
            raise ValueError("Matcher handoff requires distinct eligible predictors")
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
        raise ValueError("Select 4–20 distinct original predictor columns")
    if plan["y_column"] in columns or set(columns) - set(plan["feature_selection_policy"]["eligible_features"]):
        raise ValueError("Predictors must belong to the frozen eligible pool and exclude the target")
    outside_range = not selected["minimum"] <= len(columns) <= selected["maximum"]
    if outside_range and not advisory:
        raise ValueError("Use the exact feature count frozen for this controlled comparison")
    if selected["mode"] in ("random", "all") and columns != selected["required_features"]:
        raise ValueError("Use exactly the server-sampled random predictors in their recorded order")
    result = {**selected, "actual_count": len(columns), "features": list(columns)}
    if advisory and outside_range:
        result["requirement_exception"] = {
            "code": "feature_count_outside_requested_range", "status": "confirmed_issue",
            "required_minimum": selected["minimum"], "required_maximum": selected["maximum"],
            "actual_count": len(columns), "execution_effect": "continue_with_recorded_exception",
            "reason": f"Submitted {len(columns)} eligible original predictors; requested range is "
                      f"{selected['minimum']}–{selected['maximum']}. The selected set is nonempty, "
                      "unique and excludes the target. The frozen record-and-proceed policy permits analysis "
                      "without claiming count compliance. Clinical selection reasons remain agent-declared in feature_mapping.",
        }
    return result


# For a worked input to hypothesis_tools(), see
# test_random_tool_boundary_does_not_disable_guided_mapping in
# ../../../tests/test_feature_selection.py.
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
        raise ValueError("Measured predictors differ from the frozen hypothesis selection")
    return features
