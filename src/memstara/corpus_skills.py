# To trace how this module is used, follow its import in pipeline/board.py and control/request.py.
# For concrete inputs and expected outcomes, see ../../tests/test_corpus_skills.py and
# ../../tests/test_research_inputs.py.
"""Resolve skill preferences explicitly declared by a study."""

from memstara.study_skills import CATALOG

PROFILES = CATALOG["profiles"]
EXPLANATION_SKILLS = tuple(CATALOG["final_stage_skills"]["report"])


def corpus_profile(profile=None, *, knowledge_mode=None):
    """A study may recommend a skill group without restricting its executable skills."""
    return (profile or {}).get("configuration", {}).get("skill_profile", "general")


# For a worked input to menu_bindings(), see
# test_hiv_explanations_are_selectable_and_heart_failure_is_rejected in
# ../../tests/test_corpus_skills.py.
def menu_bindings():
    from memstara.research_inputs import visible_inputs as list_inputs
    from memstara.control.catalog import catalog
    from memstara.pipeline.prompts import HIDDEN_PLAYBOOKS

    return {
        "profiles": {
            key: {
                **profile,
                "hypothesis": [
                    skill
                    for skill in profile["hypothesis"]
                    if skill not in HIDDEN_PLAYBOOKS
                ],
            }
            for key, profile in PROFILES.items()
        },
        "default": corpus_profile(),
        "report_skills": list(EXPLANATION_SKILLS),
        "hypothesis_skills": [item["id"] for item in catalog() if item["stage"] == "hypothesis"],
        "research": {record["id"]: corpus_profile(record) for record in list_inputs()},
    }


# For a worked input to validate_hypotheses(), see test_custom_final_skill_execution_contract in
# ../../tests/test_custom_final_skills.py.
def validate_hypotheses(books, profile=None, *, knowledge_mode=None):
    from memstara.control.catalog import canonical_name, registered_user_skill
    from memstara.pipeline.prompts import project_playbooks

    permitted = {path.stem for stage, path in project_playbooks() if stage == "hypothesis"}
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
    profile = None
    if body.get("research_input_id"):
        from memstara.research_inputs import load

        profile = load(body["research_input_id"])
    scope = corpus_profile(profile)
    updated = dict(choices)
    for stage in ("hypothesis", "report"):
        if updated.get(stage, []) == []:
            updated[stage] = [PROFILES[scope][stage][0]]
    return {**body, "combination_skills": updated}
