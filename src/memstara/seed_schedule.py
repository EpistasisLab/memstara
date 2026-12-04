# To trace how this module is used, follow its import in control/retry.py and data_allocation.py.
# For concrete inputs and expected outcomes, see ../../tests/test_seed_schedule.py and
# ../../tests/test_selective_retry.py.
"""Immutable seeds keyed by scientific condition and replicate, not execution order."""

import json
import secrets

VERSION = "recorded_replicate_seeds_v1"
POLICIES = ("shared_replicates", "independent_pipelines")
FIXED = "fixed_experiment_v1"


# For a worked input to create(), see test_policy_and_coordinates_are_explicit in
# ../../tests/test_seed_schedule.py.
def create(pipelines, replicates, policy):
    """Generate a complete schedule once; callers must persist it before execution."""
    if policy not in POLICIES:
        raise ValueError("Choose an explicit pipeline seed sharing policy")
    if any(type(n) is not int or n < 1 for n in (pipelines, replicates)):
        raise ValueError("Pipeline and replicate counts must be positive integers")
    count = replicates if policy == "shared_replicates" else pipelines * replicates
    if count > 10000:
        raise ValueError("Seed schedule exceeds the supported 10000 executions")
    unique: set[int] = set()
    while len(unique) < count:
        unique.add(secrets.randbelow(2147483648))
    # Randomize assignment too: sorting would bias early replicate seeds lower.
    values = list(unique)
    secrets.SystemRandom().shuffle(values)
    rows = [
        values[:] if policy == "shared_replicates" else values[p * replicates : (p + 1) * replicates]
        for p in range(pipelines)
    ]
    return {"version": VERSION, "policy": policy, "pipelines": pipelines, "replicates": replicates, "seeds": rows}


# For a worked input to fixed_schedule(), see test_sequence_bounds_and_rotated_extended_schedules
# in ../../tests/test_seed_schedule.py.
def fixed_schedule(pipelines, replicates, base_seed, *, plan=None):
    """Use the same user-selected seed for every manual split."""
    if any(type(n) is not int or n < 1 for n in (pipelines, replicates)) or pipelines * replicates > 10000:
        raise ValueError("Invalid seed schedule dimensions")
    if type(base_seed) is not int or not 0 <= base_seed <= 2147483647:
        raise ValueError("Invalid starting seed")
    plan = plan or {}
    order = plan.get("execution_order", "all_pipelines_first")
    start = plan.get("start_index", 0)
    batch = plan.get("repetitions", replicates)
    if order not in ("all_pipelines_first", "pipeline_replicates_first"):
        raise ValueError("Invalid seed execution order")
    if type(start) is not int or not 0 <= start < pipelines or type(batch) is not int or batch < 1:
        raise ValueError("Invalid seed schedule order metadata")

    return {
        "version": VERSION,
        "policy": FIXED,
        "pipelines": pipelines,
        "replicates": replicates,
        "base_seed": base_seed,
        "execution_order": order,
        "start_index": start,
        "repetitions": batch,
        "seeds": [[base_seed] * replicates for _ in range(pipelines)],
    }


# For a worked input to seed_for(), see test_policy_and_coordinates_are_explicit in
# ../../tests/test_seed_schedule.py.
def seed_for(schedule, pipeline, replicate):
    """Never generate a replacement seed when metadata is missing or corrupted."""
    if schedule.get("version") != VERSION or schedule.get("policy") not in (*POLICIES, FIXED):
        raise ValueError("Unsupported recorded seed schedule")
    count, repeats = schedule.get("pipelines"), schedule.get("replicates")
    if any(type(n) is not int or n < 1 for n in (count, repeats, pipeline, replicate)):
        raise ValueError("Invalid seed schedule coordinates")
    rows = schedule.get("seeds")
    if (
        not isinstance(rows, list)
        or len(rows) != count
        or any(
            not isinstance(row, list)
            or len(row) != repeats
            or any(type(seed) is not int or not 0 <= seed <= 2147483647 for seed in row)
            for row in rows
        )
    ):
        raise ValueError("Recorded seed schedule is incomplete")
    if schedule["policy"] == "shared_replicates" and any(row != rows[0] for row in rows):
        raise ValueError("Shared replicate seeds differ between pipelines")
    if schedule["policy"] == FIXED:
        expected = fixed_schedule(count, repeats, schedule.get("base_seed"), plan=schedule)
        if rows != expected["seeds"]:
            raise ValueError("Recorded seeds do not match the frozen Data settings seed policy")
    if schedule["policy"] != FIXED and any(len(set(row)) != repeats for row in rows):
        raise ValueError("Replicates must have distinct recorded seeds")
    if schedule["policy"] == "independent_pipelines" and len({seed for row in rows for seed in row}) != count * repeats:
        raise ValueError("Independent executions must have distinct recorded seeds")
    if pipeline > count or replicate > repeats:
        raise ValueError("Execution is outside the recorded seed schedule")
    return rows[pipeline - 1][replicate - 1]


# A worker receiving a trial index uses this lookup to recover the seed from the run plan.
def task_seed(snapshot, trial):
    """Resolve a task from its frozen schedule; retries retain the original ordinal."""
    if type(trial) is not int or trial < 0:
        raise ValueError("Task trial must be a non-negative integer")
    schedule = snapshot.get("seed_schedule")
    if not schedule:
        if snapshot.get("seed_policy") == VERSION:
            raise ValueError("Recorded seed schedule is missing; do not generate replacement seeds")
        return None  # Historical agent-chosen seeds remain supported.
    plan = snapshot.get("combination_plan")
    if plan:
        from memstara.combinations import loop_flavors

        identity = loop_flavors(plan, trial + 1)
        return seed_for(schedule, identity["combination"], identity["repetition"])
    return seed_for(schedule, 1, trial + 1)


def dimensions(snapshot):
    """Include the largest replicate ordinal in truncated or extended schedules."""
    plan = snapshot.get("combination_plan")
    if plan:
        from memstara.combinations import loop_flavors

        repeats = max(loop_flavors(plan, n)["repetition"] for n in range(1, plan["total_loops"] + 1))
        return plan["combinations"], repeats
    return 1, snapshot["waves"] * snapshot["trials"]


# For a worked input to freeze(), see test_retry_rejects_changed_input_and_corrupt_seeds in
# ../../tests/test_seed_schedule.py.
def freeze(snapshot, args, previous=None):
    """Attach the approved seed schedule before agents start, never redraw on resume."""
    if previous is not None:
        if previous.get("seed_policy") == VERSION and not previous.get("seed_schedule"):
            raise ValueError("Recorded seed schedule is missing; recovery requires the original record")
        if "seed_schedule" in previous:
            schedule = previous["seed_schedule"]
            seed_for(schedule, 1, 1)
            snapshot["seed_schedule"] = json.loads(json.dumps(schedule))
        if "seed_policy" in previous:
            snapshot["seed_policy"] = previous["seed_policy"]
        return  # Pre-policy records keep their original agent-selected seed behavior.
    if snapshot.get("partition_policy") != "two_way_stratified_v1" or snapshot.get("mode") == "report_only":
        return
    if getattr(args, "continuous", False):
        raise ValueError("Recorded replicate seeds require a finite number of replicates")
    count, repeats = dimensions(snapshot)
    recorded = json.loads(getattr(args, "retry_seed_schedule", "") or "null")
    if recorded is not None:
        if not getattr(args, "retry_source_run", ""):
            raise ValueError("A recorded retry seed schedule requires its source execution")
        if (
            recorded.get("dataset_sha256") != snapshot["dataset_sha256"]
            or recorded.get("y_column") != snapshot["y_column"]
        ):
            raise ValueError("Retry seed schedule belongs to a different dataset or target")
        schedule = recorded["seed_schedule"]
        seed_for(schedule, count, repeats)
        if (schedule["pipelines"], schedule["replicates"]) != (count, repeats):
            raise ValueError("Retry seed schedule differs from the original experiment dimensions")
    else:
        if getattr(args, "retry_source_run", ""):
            return  # A historical retry must not silently acquire a new schedule.
        plan = snapshot.get("combination_plan")
        data = [item["id"] for item in plan["skills"]["data"]] if plan else snapshot.get("books", {}).get("data", [])
        manual = not data or data == ["data_manual_split"]
        if "data_manual_split" in data and not manual:
            raise ValueError("Manual split cannot be mixed with Data skills")
        schedule = (
            fixed_schedule(count, repeats, snapshot.get("evaluation", {}).get("seed", 42), plan=plan)
            if manual
            else create(count, repeats, "independent_pipelines")
        )
    snapshot["seed_schedule"] = schedule
    snapshot["seed_policy"] = VERSION
