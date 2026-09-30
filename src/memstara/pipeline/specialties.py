"""One skill per hypothesis specialist, with shared downstream roles."""

DEFAULT_BOOKS = {
    "hypothesis": "treatment-toxicity",
    "interpreter": "interpreter_factual_observations",
    "report": "report_clinical_explanations",
}

EVIDENCE_LIMIT = (
    "Each run generates its own hypothesis and predictor set. Differences in measured "
    "performance are descriptive outcomes, not estimates of agent-combination or skill "
    "effects. Do not attribute those differences to downstream agents, rank skills as "
    "causally superior, or claim a controlled configuration comparison. Such comparisons "
    "require a separate controlled experiment with the same hypothesis and predictors."
)


def assigned_books(books, *, hypotheses=None, interpreters=1):
    """Reject ambiguous assignments before provisioning or starting computation."""
    if type(interpreters) is not int or interpreters != 1:
        raise ValueError("Interpretation uses exactly one shared agent")
    result = {}
    for stage, default in DEFAULT_BOOKS.items():
        selected = books.get(stage) or [default]
        if not isinstance(selected, list) or not all(isinstance(s, str) and s.strip() for s in selected):
            raise ValueError(f"{stage}: select a named skill for each agent")
        selected = [s.strip() for s in selected]
        if stage != "hypothesis" and len(selected) != 1:
            raise ValueError(f"{stage}: select exactly one shared skill")
        if len(set(selected)) != len(selected):
            raise ValueError("Each hypothesis agent needs a distinct skill")
        result[stage] = selected
    if hypotheses is not None and len(result["hypothesis"]) != hypotheses:
        raise ValueError("Select exactly one distinct skill per hypothesis agent")
    return result
