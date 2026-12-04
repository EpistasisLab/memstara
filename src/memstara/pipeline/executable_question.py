"""Verify completed analysis before the controller starts Explanation."""


def require_analysis(tasks, expected_trials, root, loop):
    """A report is never the recovery path for missing or failed analysis."""
    expected = set(expected_trials)
    relevant = [t for t in tasks if t.get("trial") in expected]
    if (
        expected
        and len(relevant) == len(expected)
        and {t["trial"] for t in relevant} == expected
        and all(t.get("status") == "done" for t in relevant)
    ):
        return
    from memstara.pipeline.failures import stop_execution

    stop_execution(
        root,
        "interpret",
        loop,
        RuntimeError("Incomplete analysis"),
        code="analysis_required_before_report",
        message="This condition has missing or incomplete analysis tasks. "
        "Explanation was not started. Review mapping and analysis records before retrying.",
    )
