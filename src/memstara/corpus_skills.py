# To trace how this module is used, follow its import in pipeline/board.py and control/request.py.
# For concrete inputs and expected outcomes, see ../../tests/test_corpus_skills.py and
# ../../tests/test_research_inputs.py.
"""Explicit source-to-skill bindings, independent of disease or folder names.

The index digests identify the supplied corpora, not clinical validation. Registered
research inputs separately freeze and verify every knowledge file before execution.
Unknown corpora use the general profile; copying a disease name cannot enable one.
"""

import hashlib
import os
from pathlib import Path

PROFILES = {
    "hiv": {
        "label": "HIV / Addiction knowledge corpus",
        "hypothesis": [
            "addiction-psychiatric-substance-use-v2-AI",
            "sdoh-v2-AI",
            "hiv-all-domains-v2-AI",
            "hiv-immunology-medication-v2-AI",
            # Preserve identifiers from previously saved designs.
            "addiction-psychiatric",
            "addiction-sdoh",
            "hiv-psychiatric-or-substance-use",
            "addiction-substance-use",
            "hiv-okf-whole-graph",
            "hiv-no-knowledge",
            "hiv-medication-treatment-pathways",
            "hiv-okf-whole-graph-v3",
            # Historical compatibility only; excluded from the selection menu.
            "hiv-integrated-clinical-knowledge",
            "hiv-model-knowledge-with-graph-augmentation",
            "random_features",
        ],
        "report": ["shared-hiv", "shared-addiction"],
    },
    "heart_failure": {
        "label": "HeartFailure knowledge corpus",
        "hypothesis": [
            "heart-failure-all-categories",
            "heart-failure-all",
            "heart-failure-cardiovascular",
            "heart-failure-metabolic-renal",
            "heart-failure-lifestyle-social",
            "random_features",
        ],
        "report": ["shared-heart-failure-cardiovascular", "shared-heart-failure-comorbidity"],
    },
    "general": {
        "label": "General research corpus / model knowledge",
        "hypothesis": ["hypothesis_general", "random_features"],
        "report": ["shared-hiv", "shared-addiction"],
    },
}
# Active Explanation perspectives are selectable independently of the corpus.
# Historical identifiers are retained only for saved-record resolution.
EXPLANATION_SKILLS = (
    "shared-hiv",
    "shared-addiction",
)

# Human-readable directory names retain the original OKF domain and citation IDs.
HIV_SOURCE_DOMAINS = {
    "Addiction-KB-MetaPath": "addiction-kb",
    "Addiction KB MetaPath": "addiction-kb",
    "HIV-Suppression-Literature": "hiv-suppression",
    "HIV Suppression Literature": "hiv-suppression",
}


def okf_source_path(relative: str) -> str:
    folder, slash, rest = relative.partition("/")
    return HIV_SOURCE_DOMAINS.get(folder, folder) + slash + rest


INDEX_PROFILES = {
    # Current and earlier integrated AddictionKB and HIV literature bundles.
    "1929724527e8c1d2a0b56e2c9c06ce645a925a7dadf36232b584a19bdf554832": "hiv",
    "897e27251867f83e7bdf128572e2a5f7f3b07048285836e737c65f88fd8201d4": "hiv",
    "e0aa5d5d48c9bad1c6ab7ababff962c7c6cc872b482ed7e48369b68ea1caf43d": "hiv",
    "03870e18517df87d0d38f32f0484bc9dbefa1b83f7c5a7d096ed73b9904a0c1e": "hiv",
    # Standalone, unmodified phil_shared/hiv-suppression/okf literature corpus.
    "2590857923b94a55e36fca41fdadc044bf76a86dc77b2048a3d08f0ea7f7b64f": "hiv",
    "c17e23a6a752b9324bba09226b6b00c5091f9b0d0e1a8e6caa23c24e682a33b3": "hiv",
    "aec7452874f70ec9b427f55187aad44a8115d0720e585294fc70e6ad11b12527": "hiv",
    "e90b6191d13c1c1bc626713bf4c12787f445b72e24aac523598ac483156c7a06": "heart_failure",
}


# For a worked input to corpus_profile(), see
# test_corpus_profiles_have_distinct_specialties_and_random in ../../tests/test_corpus_skills.py.
def corpus_profile(profile=None, *, knowledge_mode="okf"):
    if knowledge_mode == "llm_only":
        return "general"
    if profile is not None:
        if profile["configuration"].get("knowledge_mode", "okf") == "llm_only":
            return "general"
        # Inspection/registration and materialized execution manifests use
        # different inventories. Resume must identify the frozen artifact,
        # not fall back to the deployment's current corpus.
        if "artifact_hashes" in profile:
            index = profile["artifact_hashes"].get("okf/index.md")
        else:
            index = profile.get("knowledge", {}).get("hashes", {}).get("index.md")
    else:
        if knowledge_mode == "llm_only":
            return "general"
        root = os.environ.get("AGENTIC_OKF_BUNDLE_DIR", "")
        try:
            index = hashlib.sha256((Path(root) / "index.md").read_bytes()).hexdigest() if root else None
        except OSError:
            index = None
    return INDEX_PROFILES.get(index, "general")


# For a worked input to menu_bindings(), see
# test_hiv_explanations_are_selectable_and_heart_failure_is_rejected in
# ../../tests/test_corpus_skills.py.
def menu_bindings():
    from memstara.research_inputs import visible_inputs as list_inputs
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
        "research": {record["id"]: corpus_profile(record) for record in list_inputs()},
    }


# For a worked input to validate_hypotheses(), see test_custom_final_skill_execution_contract in
# ../../tests/test_custom_final_skills.py.
def validate_hypotheses(books, profile=None, *, knowledge_mode="okf"):
    from memstara.control.catalog import canonical_name, registered_user_skill

    scope = corpus_profile(profile, knowledge_mode=knowledge_mode)
    # General/custom choices remain executable for existing saved runs. The UI
    # offers the explicitly registered corpus-specific choices for new selections.
    permitted = set(PROFILES[scope]["hypothesis"]) | {"hypothesis_general"}
    for name in books.get("hypothesis", []):
        if canonical_name(name) not in permitted and not (scope != "hiv" and name.startswith("user-hypothesis-")):
            raise ValueError(
                f"{name}: Hypothesis skill does not match the selected corpus ({scope}). "
                "Review Knowledge sources and select a matching skill."
            )
    # Retain historical input validation; the new-execution catalog gate rejects retired choices.
    reports = set(EXPLANATION_SKILLS) | {"shared-addiction", "shared-hiv"}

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
    mode = profile["configuration"]["knowledge_mode"] if profile else body.get("knowledge_mode", "okf")
    scope = corpus_profile(profile, knowledge_mode=mode)
    updated = dict(choices)
    for stage in ("hypothesis", "report"):
        if updated.get(stage, []) == []:
            updated[stage] = [PROFILES[scope][stage][0]]
    return {**body, "combination_skills": updated}
