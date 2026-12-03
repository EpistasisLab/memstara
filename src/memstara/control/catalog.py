# To trace how this module is used, follow its import in retry.py and service.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_combinations.py and
# ../../../tests/test_corpus_skills.py.
"""Local, versioned skill catalog. No executable uploads and no caller-owned paths."""

from __future__ import annotations

import copy
from contextlib import contextmanager
from contextvars import ContextVar

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

from memstara.paths import AGENT_GUIDANCE_DIR, DEFAULT_OUTPUT_DIR
from memstara.agent_labels import agent_label
from memstara.pipeline import prompts

ROLES = ("hypothesis", "data", "ml", "interpreter", "report")

# Presentation only: preserve the original Markdown, skill IDs and content hashes.
HYPOTHESIS_DISPLAY_TITLES = {
    "addiction-sdoh": "HIV — Social Determinants of Health",
    "hiv-no-knowledge": "HIV — No Knowledge",
    "hiv-okf-whole-graph": "HIV — Whole Knowledge Graph (V2)",
    "hiv-psychiatric-or-substance-use": "HIV — Psychiatric or Substance Use Disorders",
}

FINAL_STAGE_SKILLS = {
    "interpreter": ("shared-shap", "shared-lime"),
    "report": ("shared-hiv", "shared-addiction"),
}

# Exact current filenames only: no recursive discovery and no archive fallback.
SPECIALIST_SKILLS = {
    "shared-shap": ("SHAP-Interpretation.md", "interpreter", "SHAP Interpretation"),
    "shared-lime": ("LIME-Interpretation.md", "interpreter", "LIME Interpretation"),
    "shared-addiction": ("Addiction-Expert-Explanation.md", "report", "Addiction Expert Explanation"),
    "shared-hiv": ("HIV-Expert-Explanation.md", "report", "HIV Expert Explanation"),
    "shared-heart-failure-cardiovascular": (
        "Heart-Failure-Cardiovascular-Expert-Explanation.md",
        "report",
        "Heart Failure — Cardiovascular Explanation",
    ),
    "shared-heart-failure-comorbidity": (
        "Heart-Failure-Comorbidity-Expert-Explanation.md",
        "report",
        "Heart Failure — Comorbidities and Social Context Explanation",
    ),
}


SPECIALIST_DOMAINS = {
    "shared-hiv": "hiv",
    "shared-addiction": "hiv",
    "shared-heart-failure-cardiovascular": "heart_failure",
    "shared-heart-failure-comorbidity": "heart_failure",
}


def specialist_dir(skill_id: str) -> Path:
    configured = os.environ.get("MEMSTARA_SPECIALIST_SKILLS_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    stage = SPECIALIST_SKILLS[skill_id][1]
    return prompts.AGENT_GUIDANCE_DIR / prompts.ROLE_FOLDERS[stage] / "skills" / SPECIALIST_DOMAINS.get(skill_id, "")


def specialist_skills() -> list[dict]:
    items = []
    for item_id, (filename, stage, title) in SPECIALIST_SKILLS.items():
        root = specialist_dir(item_id).resolve()
        if "old" in {part.casefold() for part in root.parts}:
            raise ValueError("Archived skill directories are not allowed")
        path = root / filename
        if not path.is_file():
            continue
        if path.resolve().parent != root:
            raise ValueError(f"{filename}: shared skills must be current root files, not archive links")
        item = _external_entry(item_id, path, stage)
        if not item["content"].strip():
            raise ValueError(f"{filename}: shared skill has no instructions")
        item.update(title=title, source_file=filename, source_hash=hashlib.sha256(path.read_bytes()).hexdigest())
        items.append(item)
    return items


# Optional external documents are configured by the deployment.
def shared_dir() -> Path | None:
    value = os.environ.get("MEMSTARA_SHARED_SKILLS_DIR", "").strip()
    return Path(value).expanduser() if value else None


def document_path(variable: str, filename: str) -> Path | None:
    value = os.environ.get(variable, "").strip()
    if value:
        return Path(value).expanduser()
    directory = shared_dir()
    if directory is not None:
        return directory / filename
    bundled = {
        "ml-reference.md": AGENT_GUIDANCE_DIR / "ml_agent/references/scikit_learn.md",
    }
    return bundled.get(filename)


# For a worked input to canonical_name(), see test_invalid_alias_map_is_rejected in
# ../../../tests/test_skill_catalog_errors.py.
def canonical_name(name: str) -> str:
    """Resolve deployment-owned aliases without changing saved run records."""
    # Historical shared IDs contained a contributor namespace. New IDs describe
    # the method/domain only; keep old saved references readable without rewriting them.
    parts = name.split("-")
    if len(parts) == 3 and parts[0] == "shared" and f"shared-{parts[-1]}" in SPECIALIST_SKILLS:
        name = f"shared-{parts[-1]}"
    name = {
        "report_heart_failure_cardiovascular": "shared-heart-failure-cardiovascular",
        "report_heart_failure_cardiorenal": "shared-heart-failure-comorbidity",
    }.get(name, name)
    path = Path(
        os.environ.get("MEMSTARA_SKILL_ALIASES_PATH")
        or (Path(os.environ.get("MEMSTARA_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR) / "skill_aliases.json")
    )
    cache = _catalog_snapshot.get()
    key = ("aliases", str(path))
    if cache is not None and key in cache:
        aliases = cache[key]
    else:
        aliases = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if cache is not None:
            cache[key] = aliases
    if not isinstance(aliases, dict) or any(
        not isinstance(key, str) or not key.strip() or not isinstance(value, str) or not value.strip()
        for key, value in aliases.items()
    ):
        raise ValueError("Skill aliases must map nonempty names to nonempty strings")
    target = aliases.get(name, name)
    if not isinstance(target, str):
        raise ValueError("Skill aliases must map names to strings")
    return "sdoh-v2-AI" if target == "addiction-sdoh-v2-AI" else target


def user_dir() -> Path:
    return Path(
        os.environ.get("MEMSTARA_USER_SKILLS_DIR")
        or (Path(os.environ.get("MEMSTARA_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR) / "skills")
    )


_catalog_snapshot: ContextVar[dict | None] = ContextVar("skill_catalog_snapshot", default=None)


@contextmanager
def catalog_snapshot():
    """Reuse skill reads within one workspace response; refresh on the next."""
    token = _catalog_snapshot.set({})
    try:
        yield
    finally:
        _catalog_snapshot.reset(token)


def catalog(*, include_hidden: bool = False) -> list[dict]:
    cache = _catalog_snapshot.get()
    if cache is not None and include_hidden in cache:
        return copy.deepcopy(cache[include_hidden])
    items = _read_catalog(include_hidden=include_hidden)
    if cache is not None:
        cache[include_hidden] = copy.deepcopy(items)
    return items


def _read_catalog(*, include_hidden: bool = False) -> list[dict]:
    items = [item for item in specialist_skills() if include_hidden or item["id"] in FINAL_STAGE_SKILLS[item["stage"]]]
    path = document_path("MEMSTARA_RESULTS_SKILL_PATH", "ml-results.md")
    if include_hidden and path is not None and path.is_file():
        items.append(_external_entry("shared-ml-results", path, "report"))
    for stage, path in sorted(prompts.project_playbooks(), key=lambda entry: entry[1].name):
        if not include_hidden and path.stem in prompts.HIDDEN_PLAYBOOKS:
            continue
        if not include_hidden and path.stem.startswith(("interpreter_", "report_")):
            continue
        content = prompts._body(path.read_text(encoding="utf-8"))
        items.append(_entry(path.stem, content, stage, "Project default"))
    for path in sorted(user_dir().glob("*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            if (
                not isinstance(item, dict)
                or item.get("stage") not in ROLES
                or any(
                    not isinstance(item.get(key), str)
                    for key in ("id", "title", "description", "content", "hash", "source")
                )
                or item["id"] != path.stem
                or not item["content"].strip()
            ):
                raise ValueError("Invalid skill record")
        except (ValueError, UnicodeError):
            raise ValueError(
                "Invalid saved user skill record; restore the original record or register a new version"
            ) from None
        item["stage_label"] = agent_label(item["stage"])
        items.append(item)
    return items


def reference_knowledge() -> list[dict]:
    """Tool background, separate from selectable behavioral skills."""
    path = document_path("MEMSTARA_ML_REFERENCE_PATH", "ml-reference.md")
    if path is None or not path.is_file():
        return []
    item = _external_entry("shared-ml-reference", path, "ml")
    if path == AGENT_GUIDANCE_DIR / "ml_agent/references/scikit_learn.md":
        # Frozen prompts cite the original contributor filename.
        item["source"] = "Shared document · original (ML Knowledge (1).md)"
    return [{**item, "kind": "reference", "automatic": True}]


def _external_entry(item_id: str, path: Path, stage: str) -> dict:
    """Read a shared skill without changing its source file or Markdown body."""
    raw = path.read_text(encoding="utf-8")
    if raw.startswith("---\n") and "\n---\n" in raw[4:]:
        raw = raw[raw.find("\n---\n", 4) + len("\n---\n") :]
    content = prompts._body(raw)
    return _entry(item_id, content, stage, f"Shared document · original ({path.name})")


def _entry(name: str, content: str, stage: str, source: str) -> dict:
    lines = [line.strip().lstrip("#").strip() for line in content.splitlines() if line.strip()]
    return {
        "id": name,
        "title": HYPOTHESIS_DISPLAY_TITLES.get(name, lines[0] if lines else name),
        "stage": stage,
        "stage_label": agent_label(stage),
        "description": " ".join(lines[1:4])[:400],
        "content": content,
        "hash": hashlib.sha256(content.strip().encode()).hexdigest(),
        "source": source,
    }


def resolve(name: str) -> dict:
    name = canonical_name(name)
    item = next((x for x in catalog(include_hidden=True) if x["id"] == name), {})
    if name in SPECIALIST_SKILLS and not item:
        raise FileNotFoundError(
            f"{SPECIALIST_SKILLS[name][0]} is missing from the current shared folder; no archive fallback"
        )
    return item


# For a worked input to register(), see test_invalid_policy_is_not_registered in
# ../../../tests/test_custom_skill_execution.py.
def register(body: dict) -> dict:
    stage, name, content = body.get("stage"), body.get("name", ""), body.get("content", "")
    if stage not in ROLES:
        raise ValueError("Choose a Hypothesis, ML, Interpreter or Explanation agent skill")
    display_name = body.get("display_name")
    if display_name is not None:
        if not isinstance(display_name, str) or any(unicodedata.category(c) in ("Cc", "Cs") for c in display_name):
            raise ValueError("Enter a skill name without control characters.")
        display_name = " ".join(unicodedata.normalize("NFC", display_name).split())
        if not 1 <= len(display_name) <= 80:
            raise ValueError("Enter a skill name of 1–80 characters.")
    base_skill = body.get("base_skill")
    if base_skill is not None:
        from memstara.skill_bases import validate as validate_base

        validate_base(stage, base_skill)
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", name):
        raise ValueError("Use a name of 1–60 letters, numbers, hyphens or underscores")
    if not isinstance(content, str) or not content.strip() or len(content.encode()) > 48_000:
        raise ValueError("A skill must contain 1–48000 bytes of Markdown")
    match = re.search(r"<!--\s*evaluation:\s*(\{.*?\})\s*-->", content, re.S)
    evaluation = json.loads(match.group(1)) if match else None
    if evaluation is not None:
        from memstara.evaluation import validate

        if stage != "ml" or not isinstance(evaluation, dict):
            raise ValueError("Evaluation settings belong to an ML skill and must be a JSON object")
        validate(evaluation)
    content = prompts._body(content)
    if not content.strip():
        raise ValueError("The skill has no instructions after comments are removed")
    item = _entry(name, content, stage, "User supplied")
    if evaluation is not None:
        item["evaluation"] = evaluation
        item["hash"] = hashlib.sha256((content.strip() + json.dumps(evaluation, sort_keys=True)).encode()).hexdigest()
    if base_skill is not None:
        item["base_skill"] = base_skill
        item["hash"] = hashlib.sha256((item["hash"] + ":" + base_skill).encode()).hexdigest()
    item["id"] = f"user-{stage}-{name}-{item['hash'][:12]}"
    directory = user_dir()
    directory.mkdir(parents=True, exist_ok=True)
    if display_name is not None:
        return _register_named(item, display_name, directory)
    return _publish(item, directory)


def _publish(item, directory):
    from memstara.pipeline.checkpoint import atomic_json

    destination = directory / f"{item['id']}.json"
    try:
        atomic_json(destination, item, overwrite=False)
    except FileExistsError:
        # Concurrent identical submissions are idempotent; a conflicting version
        # must never replace the evidence already referenced by a saved pipeline.
        if json.loads(destination.read_text(encoding="utf-8")) != item:
            raise ValueError(
                "This skill version already exists with different content; "
                "use a different name and retain the existing record"
            ) from None
    return item


def _register_named(item, requested, directory):
    """Reserve a visible name atomically; retries return the same saved version."""
    import fcntl

    item["requested_title"] = requested
    item["id"] += "-" + hashlib.sha256(requested.encode()).hexdigest()[:8]
    destination = directory / f"{item['id']}.json"
    # Separate file descriptors serialize both HTTP threads and control processes.
    with (directory / ".names.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if destination.exists():
            existing = json.loads(destination.read_text(encoding="utf-8"))
            if existing != {**item, "title": existing.get("title")}:
                raise ValueError("This skill version already exists with different content.")
            return existing

        def key(title):
            return unicodedata.normalize("NFKC", " ".join(title.split())).casefold()

        occupied = {key(row["title"]) for row in _read_catalog(include_hidden=True) if row["stage"] == item["stage"]}
        title, number = requested, 2
        while key(title) in occupied:
            suffix = f" ({number})"
            title = requested[: 80 - len(suffix)].rstrip() + suffix
            number += 1
        item["title"] = title
        return _publish(item, directory)


def registered_user_skill(name: str, stage: str) -> bool:
    """Accept only a persisted custom skill belonging to the requested agent."""
    name = canonical_name(name)
    if not name.startswith(f"user-{stage}-"):
        return False
    item = resolve(name)
    return bool(item and item.get("stage") == stage)


# For a worked input to delete_user_skill(), see test_only_saved_custom_skills_can_be_deleted in
# ../../../tests/test_user_skill_persistence.py.
def delete_user_skill(name: str) -> dict:
    """Delete one persisted user skill; bundled and shared skills are immutable."""
    import fcntl

    if not isinstance(name, str) or not re.fullmatch(
        r"user-(hypothesis|data|ml|interpreter|report)-[a-zA-Z0-9_-]+", name
    ):
        raise ValueError("Only saved custom skills can be deleted")
    directory = user_dir()
    path = directory / f"{name}.json"
    with (directory / ".names.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not path.is_file():
            raise FileNotFoundError("Saved custom skill was not found")
        item = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(item, dict) or item.get("id") != name:
            raise ValueError("Saved custom skill record is invalid and was not deleted")
        path.unlink()
    return item


def ensure_explanation_enabled(names) -> None:
    for name in names:
        if (
            name
            and canonical_name(name) not in FINAL_STAGE_SKILLS["report"]
            and not registered_user_skill(name, "report")
        ):
            raise ValueError(
                f"{name}: this Explanation skill is disabled for new execution. "
                "Select a supplied or saved custom Explanation skill."
            )


def ensure_interpretation_enabled(names) -> None:
    for name in names:
        if (
            name
            and canonical_name(name) not in FINAL_STAGE_SKILLS["interpreter"]
            and not registered_user_skill(name, "interpreter")
        ):
            raise ValueError(f"{name}: select supplied SHAP or LIME, or a saved custom Interpretation skill.")


def ensure_hypothesis_enabled(names) -> None:
    for name in names:
        if canonical_name(name) in prompts.DISABLED_HYPOTHESIS_SKILLS:
            raise ValueError(
                f"{name}: this Hypothesis skill is disabled for execution. "
                "Select General research hypothesis "
                "or an explicitly compatible specialty."
            )


# For a worked input to validate_new_design(), see test_hiv_menu_offers_four_active_skills in
# ../../../tests/test_hypothesis_skill_visibility.py.
def validate_new_design(body: dict) -> None:
    """Retired skills remain loadable only through existing saved executions."""
    from memstara.control.request import normalize_agent_configuration, playbook_field

    normalized = normalize_agent_configuration(body)
    for stage, validate in (("interpreter", ensure_interpretation_enabled), ("report", ensure_explanation_enabled)):
        selected = str(normalized.get(playbook_field(stage), "")).split(",")
        combinations = body.get("combination_skills") or {}
        if stage in combinations:
            selected = combinations[stage]
        validate(selected)
    names = str(body.get("playbook_hypothesis", "")).split(",")
    choices = body.get("combination_skills")
    if isinstance(choices, dict) and isinstance(choices.get("hypothesis"), list):
        names += choices["hypothesis"]
    ensure_hypothesis_enabled([name.strip() for name in names if isinstance(name, str)])
    if any(
        isinstance(name, str) and canonical_name(name.strip()) in prompts.RETIRED_HYPOTHESIS_SKILLS for name in names
    ):
        raise ValueError(
            "This historical Hypothesis skill is unavailable for new designs. "
            "Choose a currently offered HIV hypothesis skill. Saved executions remain readable."
        )
    if any(isinstance(name, str) and canonical_name(name.strip()) == "heart-failure-all" for name in names):
        raise ValueError(
            "The historical all-predictor skill is unavailable for new designs. "
            "Choose Heart failure — All categories instead."
        )
    if any(isinstance(name, str) and canonical_name(name.strip()) == "random_features" for name in names):
        raise ValueError(
            "Random-feature hypothesis generation is unavailable for new MVP pipelines. "
            "Choose a compatible hypothesis skill. Random Start only changes execution order."
        )


# For a worked input to validate_selection(), see test_retired_extraction_skill_is_unavailable in
# ../../../tests/test_data_skill_catalog.py.
def validate_selection(body: dict) -> None:
    from memstara.control.request import normalize_agent_configuration, playbook_field

    body = normalize_agent_configuration(body)
    selected = []
    interpreters = []
    if body.get("trials", 3) < body.get("hypothesis_agents", 1):
        raise ValueError("Give every hypothesis at least one trial")
    for stage in ROLES:
        names = body.get(playbook_field(stage), "").split(",")
        if stage == "report":
            ensure_explanation_enabled(names)
        if stage == "interpreter":
            ensure_interpretation_enabled(names)
        if stage == "hypothesis":
            ensure_hypothesis_enabled(names)
        for name in names:
            if not name:
                continue
            item = resolve(name)
            if not item or item["stage"] != stage:
                raise ValueError(f"{name}: select a skill for the {agent_label(stage)} role")
            if stage == "hypothesis":
                if item["hash"] in selected:
                    raise ValueError("Each hypothesis must have a different skill (including its contents)")
                selected.append(item["hash"])
            if stage == "interpreter":
                if item["hash"] in interpreters:
                    raise ValueError("Each interpreter must have a different skill")
                interpreters.append(item["hash"])
    if body.get("hypothesis_agents", 1) > 1 and len(selected) != body["hypothesis_agents"]:
        raise ValueError("Select a distinct skill for every hypothesis before starting")
    if body.get("interpret_agents", 1) > 1 and len(interpreters) != body["interpret_agents"]:
        raise ValueError("Select a distinct skill for every interpreter before starting")
