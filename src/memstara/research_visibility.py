# To trace how this module is used, follow its import in control/service.py and
# research_inputs.py.
# For concrete inputs and expected outcomes, see ../../tests/test_research_visibility.py and
# ../../tests/test_combined_source_access.py.
"""Installation-specific research visibility; stored studies remain unchanged."""

import json
import os
import re
from pathlib import Path

from memstara.paths import REPO_ROOT


# For a worked input to selection_policy(), see test_invalid_knowledge_allowlist_rejected in
# ../../tests/test_combined_source_access.py.
def selection_policy(inputs=None):
    root = Path(inputs or os.environ.get("MEMSTARA_INPUTS_DIR") or REPO_ROOT / "user-inputs")
    path = root / "app-selection.json"
    if not path.exists():
        return {"register_bundled_demo": True, "hidden_research_ids": []}
    value = json.loads(path.read_text())
    if not isinstance(value, dict) or set(value) - {"register_bundled_demo", "hidden_research_ids", "allowed_sources", "new_experiment_knowledge_path", "new_experiment_knowledge_mode", "dataset_skill_profiles"}:
        raise ValueError("Invalid app research selection configuration")
    enabled = value.get("register_bundled_demo", True)
    hidden = value.get("hidden_research_ids", [])
    if (
        not isinstance(enabled, bool)
        or not isinstance(hidden, list)
        or any(not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{32}", item) for item in hidden)
    ):
        raise ValueError("Invalid app research selection configuration")
    sources = value.get("allowed_sources")
    if sources is not None and (
        not isinstance(sources, dict)
        or set(sources) != {"dataset_path", "knowledge_path"}
    ):
        raise ValueError("Invalid allowed research sources")
    if sources is not None:
        for paths in sources.values():
            choices = paths if isinstance(paths, list) else [paths]
            if not choices or any(not isinstance(path, str) or not Path(path).is_absolute() for path in choices):
                raise ValueError("Invalid allowed research sources")
    pinned = value.get("new_experiment_knowledge_path")
    if pinned is not None and (not sources or pinned not in (
        sources["knowledge_path"] if isinstance(sources["knowledge_path"], list) else [sources["knowledge_path"]]
    )):
        raise ValueError("New experiment knowledge path must be an allowed source")
    mode = value.get("new_experiment_knowledge_mode")
    if mode is not None:
        from memstara.knowledge_sources.exploration_sources import provider_for
        if not pinned or not provider_for({"knowledge_mode": mode}).external:
            raise ValueError("A pinned knowledge format requires an external source and its folder")
    profiles = value.get("dataset_skill_profiles", {})
    from memstara.study_skills import CATALOG

    if not isinstance(profiles, dict) or any(
        not Path(dataset).is_absolute() or not isinstance(scope, str) or scope not in CATALOG["profiles"]
        for dataset, scope in profiles.items()
    ):
        raise ValueError("Dataset skill profiles must map absolute dataset paths to registered skill profiles")
    return {"new_experiment_knowledge_mode": mode, "new_experiment_knowledge_path": pinned, "register_bundled_demo": enabled, "hidden_research_ids": hidden, "allowed_sources": sources, "dataset_skill_profiles": profiles}


def visible_records(records, inputs=None):
    policy = selection_policy(inputs)
    hidden = set(policy["hidden_research_ids"])
    visible = []
    for record in records:
        if record.get("id") in hidden:
            continue
        try:
            require_source_access(record.get("configuration", {}), inputs)
            require_new_knowledge(record.get("configuration", {}), policy)
        except ValueError:
            continue
        visible.append(record)
    return visible


def require_source_access(configuration, inputs=None):
    sources = selection_policy(inputs).get("allowed_sources")
    if sources is None:
        return
    for key, expected in sources.items():
        if key == "knowledge_path" and configuration.get("knowledge_mode") == "llm_only":
            if configuration.get(key):
                raise ValueError("Knowledge-free research must not select a knowledge source")
            continue
        actual = configuration.get(key)
        choices = expected if isinstance(expected, list) else [expected]
        if not actual or Path(actual).resolve() not in {Path(path).resolve() for path in choices}:
            raise ValueError("Research source is not permitted in this installation")


def require_new_knowledge(configuration, policy=None):
    """Apply the source pin to new experiments using research documents, independently of historical access."""
    pinned = (selection_policy() if policy is None else policy).get("new_experiment_knowledge_path")
    from memstara.knowledge_sources.exploration_sources import provider_for
    if pinned and provider_for(configuration).external:
        actual = configuration.get("knowledge_path")
        if not actual or Path(actual).resolve() != Path(pinned).resolve():
            raise ValueError(f"Select the saved research input using {Path(pinned).name} for new experiments using research documents")
