# To trace how this module is used, follow its import in pipeline/board.py and control/request.py.
# For concrete inputs and expected outcomes, see ../../tests/test_corpus_skills.py and
# ../../tests/test_research_inputs.py.
"""Resolve the active skills offered for a registered study."""

from memstara.study_skills import CATALOG

PROFILES = CATALOG["profiles"]
EXPLANATION_SKILLS = tuple(CATALOG["final_stage_skills"]["report"])


def corpus_profile(profile=None, *, knowledge_mode=None):
    """Use the study's declaration, then an explicit installation assignment for its dataset."""
    configuration = (profile or {}).get("configuration", {})
    if configuration.get("skill_profile"):
        return configuration["skill_profile"]
    if dataset := configuration.get("dataset_path"):
        from memstara.research_visibility import selection_policy

        return selection_policy().get("dataset_skill_profiles", {}).get(dataset, "general")
    return "general"


def active_profiles(entries):
    """Keep declared order and use the general default if a specialty is unavailable."""
    available = {stage: {item["id"] for item in entries if item["stage"] == stage}
                 for stage in ("hypothesis", "report")}
    profiles = {}
    for key, profile in PROFILES.items():
        choices = {}
        for stage, ids in available.items():
            choices[stage] = ([name for name in profile[stage] if name in ids]
                              or [name for name in PROFILES["general"][stage] if name in ids])
        profiles[key] = {**profile, **choices}
    return profiles


def menu_bindings(entries=None):
    from memstara.control.catalog import catalog
    from memstara.research_inputs import visible_inputs as list_inputs

    if entries is None:
        entries = catalog()

    return {
        "profiles": active_profiles(entries),
        "default": corpus_profile(),
        "report_skills": [item["id"] for item in entries if item["id"] in EXPLANATION_SKILLS],
        "hypothesis_skills": [item["id"] for item in entries if item["stage"] == "hypothesis"],
        "research": {record["id"]: corpus_profile(record) for record in list_inputs()},
    }


# For a worked input to validate_hypotheses(), see test_custom_final_skill_execution_contract in
# ../../tests/test_custom_final_skills.py.
def validate_hypotheses(books, profile=None, *, knowledge_mode=None):
    from memstara.control.catalog import canonical_name, registered_user_skill
    from memstara.pipeline.prompts import project_playbooks

    permitted = {path.stem for stage, path in project_playbooks(include_archived=True) if stage == "hypothesis"}
    for name in books.get("hypothesis", []):
        if canonical_name(name) not in permitted and not registered_user_skill(name, "hypothesis"):
            raise ValueError(f"{name}: select a registered Hypothesis skill.")
    reports = set(EXPLANATION_SKILLS)

    for name in books.get("report", []):
        if canonical_name(name) not in reports and not registered_user_skill(name, "report"):
            raise ValueError(f"{name}: select a supplied Explanation skill from the library.")


def with_default_hypothesis(body):
    """Resolve an empty new-design selection to an explicit corpus-compatible skill."""
    choices = body.get("combination_skills")
    if not isinstance(choices, dict) or not choices:
        return body
    missing = [stage for stage in ("hypothesis", "report") if choices.get(stage, []) == []]
    if not missing:
        return body
    from memstara.control.catalog import catalog
    profile = None
    if body.get("research_input_id"):
        from memstara.research_inputs import load

        profile = load(body["research_input_id"])
    defaults = active_profiles(catalog())[corpus_profile(profile)]
    updated = dict(choices)
    for stage in missing:
        if not defaults[stage]:
            raise ValueError(f"No active {stage} skill is available for this research input")
        updated[stage] = defaults[stage][:1]
    return {**body, "combination_skills": updated}
