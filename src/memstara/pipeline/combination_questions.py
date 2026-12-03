# To trace how this module is used, follow its import in ../mcp_servers/blackboard.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_combination_questions.py and
# ../../../tests/test_meeting_execution_contract.py.
"""Explicit question policy for independent combination evaluations.

Only newly frozen runs opt in. Historical iterative runs keep their contract.
Repeating a question in another Loop is permitted, not forced or evidence that
independently generated questions constitute a controlled comparison.
"""

VERSION = "independent_combination_questions_v1"


def enabled(plan):
    from memstara.pipeline.experiment_policy import enabled as independent_replicates

    if independent_replicates(plan):
        return True
    return (plan or {}).get("hypothesis_policy", {}).get("combination_questions") == VERSION


# For a worked input to skip_unavailable(), see test_old_frozen_runs_do_not_silently_change_policy
# in ../../../tests/test_combination_questions.py.
def skip_unavailable(plan, run_dir, wave, checkpoint, *, dry_streak, waves_run, seeded_total, missing_trials):
    """Advance only a verified empty bank, never a provider/DB exception."""
    if not enabled(plan):
        return False
    import json

    for path in run_dir.glob(f"question_repair_{wave}_*.json"):
        feedback = json.loads(path.read_text())
        if feedback.get("run_tag") != plan.get("run_tag") or feedback.get("config_hash") != plan.get("config_hash"):
            raise ValueError("Question feedback belongs to another execution")
        response = feedback.get("response", {})
        if response.get("error") or any(
            r.get("code") == "mapping_preflight_unavailable" for r in response.get("rejected", [])
        ):
            raise RuntimeError(
                "Question feasibility could not be verified; infrastructure failure is not a skipped question"
            )
    from memstara.pipeline.exploration import record_round, write_progress

    record_round(
        run_dir,
        wave + 1,
        "skipped",
        "No supported executable question was saved after bounded recovery. "
        "No analysis was performed; corpus exhaustion is not established.",
    )
    write_progress(run_dir, wave + 1, "hypothesis")
    checkpoint.advance(
        wave, dry_streak=dry_streak + 1, waves_run=waves_run, seeded_total=seeded_total, missing_trials=missing_trials
    )
    return True
