# To trace how this module is used, follow its import in core.py and board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_prompts.py and
# ../../../tests/test_prompt_files.py.
"""Read an agent's system prompt from a file instead of a string literal."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from memstara.paths import AGENT_GUIDANCE_DIR

# Temporarily hidden from selection only. Keep files and saved configurations intact.
HIDDEN_PLAYBOOKS = frozenset(
    {
        "ml_default_logistic_regression",
        "random_features",
        "heart-failure-all",
        "hiv-okf-whole-graph-v3",
        "addiction-psychiatric",
        "addiction-substance-use",
        "hiv-okf-whole-graph",
        "hiv-no-knowledge",
        "hiv-medication-treatment-pathways",
        "addiction-sdoh",
        "hiv-psychiatric-or-substance-use",
        "interpreter_actionability",
        "interpreter_attribution",
        "interpreter_clinical",
        "interpreter_factual_observations",
        "interpreter_review_pending",
        "interpreter_robustness",
    }
)
DISABLED_EXPLANATION_SKILLS = frozenset(
    {
        "shared-ml-results",
        "report_clinical_explanations",
        "report_clinician_summary",
        "report_evidence",
        "report_loop_learning",
        "report_ml_results",
        "report_research_priority",
        "report_team_briefing",
        "report_validation_audit",
    }
)
HIDDEN_PLAYBOOKS = HIDDEN_PLAYBOOKS | DISABLED_EXPLANATION_SKILLS
DISABLED_HYPOTHESIS_SKILLS = frozenset(
    {
        "hiv-clinical-frailty",  # Temporarily disabled; retain original and historical records.
        "hypothesis_research",
        "comorbidity",
        "drug-class-effect",
        "shared-anatomy",
        "shared-pharmacology",
        "symptom-bridge",
        "taxonomic",
        "treatment-toxicity",
    }
)
# Preserve these instructions for recorded runs, but offer only the approved
# HIV perspectives when creating or editing an experiment design.
RETIRED_HYPOTHESIS_SKILLS = frozenset(
    {"hiv-integrated-clinical-knowledge", "hiv-model-knowledge-with-graph-augmentation"}
)
HIDDEN_PLAYBOOKS = HIDDEN_PLAYBOOKS | DISABLED_HYPOTHESIS_SKILLS | RETIRED_HYPOTHESIS_SKILLS

#: A whole `<!-- ... -->` block plus the newlines directly after it. Removing the
#: trailing newlines as part of the match is what keeps the paragraph spacing of the
#: remaining text intact: a comment sitting between two paragraphs leaves exactly the
#: blank line that was already between them, not three.
_COMMENT = re.compile(r"<!--.*?-->\n*", re.DOTALL)

#: The fixed include. Anchored to a whole line so it cannot fire inside prose.
_INCLUDE = re.compile(r"^\{\{(\w+)\}\}$", re.MULTILINE)

#: The run-chosen include, with the blank lines after it, exactly like `_COMMENT`.
#:
#: Swallowing them is what makes **a marked prompt with no playbook byte-identical to the
#: same prompt before the marker was added**: `A.\n\n{{playbook}}\n\nB.` becomes `A.\n\nB.`,
#: not `A.\n\n\n\nB.`. That property is the reason a stage can be given the marker in one
#: commit and a playbook in another without the first commit changing what any default run
#: sends — and `prompt_digest` is what makes the claim checkable rather than hopeful.
#:
#: Substituted **before** `_INCLUDE`, so `{{playbook}}` never reaches the fragment resolver
#: and is never looked for as `playbook.md` beside the prompt.
_PLAYBOOK = re.compile(r"^\{\{playbook\}\}\n*", re.MULTILINE)

#: The keys a prompt file may declare. Adding one means deciding what passes it to
#: the agent; until then, an unknown key is a mistake and is reported as one.
_FRONT_MATTER_KEYS = frozenset({"goal"})


def _split_front_matter(text: str, path: Path) -> tuple[dict[str, str], str]:
    """Separate a leading ``---`` block from the body.

    Args:
        text: The whole file.
        path: Only for the error messages — a parse failure that does not say which
            file failed is a search through ten of them.

    Returns:
        ``(front_matter, body)``. Front matter is empty when the file does not open
        with ``---``; that is how a shared fragment like `_claim_preamble.md`, which
        is not an agent and has no goal, is read by the same code.

    Raises:
        ValueError: The block is opened and never closed, a line inside it is not
            ``key: value``, or the key is not one this loader knows.
    """
    if not text.startswith("---\n"):
        return {}, text

    end = text.find("\n---\n", 3)
    if end == -1:
        raise ValueError(f"{path}: front matter opens with --- and is never closed")

    front: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"{path}: front matter line is not 'key: value': {line!r}")
        key = key.strip()
        if key not in _FRONT_MATTER_KEYS:
            raise ValueError(
                f"{path}: unknown front matter key {key!r}. Known keys: {', '.join(sorted(_FRONT_MATTER_KEYS))}"
            )
        front[key] = value.strip()

    return front, text[end + len("\n---\n") :]


def _body(text: str) -> str:
    """The prompt as the model will see it: comments gone, ends trimmed."""
    return _COMMENT.sub("", text).strip()


def _read(path: Path) -> tuple[dict[str, str], str]:
    """One file, front matter separated and comments stripped.

    Raises:
        FileNotFoundError: With the full path. The names come from `core.py`'s agent
            tables, so a miss means those two have fallen out of step.
    """
    if not path.is_file():
        raise FileNotFoundError(f"no prompt file at {path}")
    front, rest = _split_front_matter(path.read_text(encoding="utf-8"), path)
    return front, _body(rest)


ROLE_FOLDERS = {
    "hypothesis": "hypothesis_agent", "data": "data_agent", "ml": "ml_agent",
    "interpreter": "interpreter_agent", "report": "explanation_agent",
}


def _is_hiv_v3_draft(path: Path, root: Path) -> bool:
    return path.is_relative_to(root / "hypothesis_agent/skills/hiv/v3")


def project_playbooks():
    """Discover each project skill in its role directory; specialist IDs use their own registry."""
    from memstara.control.catalog import SPECIALIST_SKILLS

    specialists = {filename for filename, _, _ in SPECIALIST_SKILLS.values()}
    for stage, folder in ROLE_FOLDERS.items():
        skills_dir = AGENT_GUIDANCE_DIR / folder / "skills"
        for path in sorted(skills_dir.rglob("*.md")):
            if "originals" in path.relative_to(skills_dir).parts[:-1] or _is_hiv_v3_draft(path, AGENT_GUIDANCE_DIR):
                continue
            # A previous version may be kept under the same filename for audit.
            # Only the active HIV file should supply that skill to the catalog.
            if path.parent == skills_dir / "hiv/archived_skills" and (path.parent.parent / path.name).is_file():
                continue
            if path.name not in specialists and not path.name.endswith("_KR.md"):
                yield stage, path


def playbook_names() -> list[str]:
    """Every playbook this checkout has, sorted, for an error message or a menu.

    Returns an empty list when the directory does not exist, which is the state before
    the first playbook is written and is not a failure.
    """
    if not AGENT_GUIDANCE_DIR.is_dir():
        return []
    return sorted(p.stem for _, p in project_playbooks() if p.stem not in HIDDEN_PLAYBOOKS)


# Stable run keys (e.g. board/report) are independent of the on-disk layout.
BOARD_FOLDERS = {
    "_claim_preamble": "shared",
    "_ml_common": "ml_agent",
    "_two_way_data": "data_agent",
    "exploration_instruction": "hypothesis_agent",
    "exploration_instruction_no_knowledge": "hypothesis_agent",
    "data": "data_agent",
    "final_feature_review": "hypothesis_agent",
    "interpreter": "interpreter_agent",
    "ml": "ml_agent",
    "concept_evidence_review": "hypothesis_agent",
    "report": "explanation_agent",
}


def prompt_file(name: str, playbook: str = "") -> Path:
    """Return the relative instruction file for a run key and selected skill."""
    mode, _, key = name.partition("/")
    if mode == "board" and key == "question_review":
        key = "concept_evidence_review"
    # Frozen experiment keys remain stable when instruction files are renamed.
    if mode == "board":
        key = {
            "hypothesis": "exploration_instruction",
            "blind_exploration": "exploration_instruction",
            "blind_exploration_no_knowledge": "exploration_instruction_no_knowledge",
        }.get(key, key)
    if mode != "board" or key not in BOARD_FOLDERS:
        return Path(name).with_suffix(".md")
    if playbook == "hiv-no-knowledge" and key == "exploration_instruction":
        key = "exploration_instruction_no_knowledge"
    folder = Path(BOARD_FOLDERS[key])
    if folder.name != "shared":
        folder /= "instructions"
    return folder / (key + ".md")


def accepts_playbook(name: str) -> bool:
    """Whether the prompt *name* carries a ``{{playbook}}`` line to receive one on.

    For a menu, and it is the only honest way to build one. A screen that offered a
    playbook for every stage would be offering choices the driver then refuses at
    `ap.error`, which is a form that lies about what it can start. Asking the prompt
    itself also means a stage joining the list is one marker in one file and nothing
    else: no second table to update, and no way for the two to disagree.

    Returns False for a prompt that does not exist, rather than raising. The caller is
    building a list of what is possible, and a missing file is an impossibility like any
    other.
    """
    path = AGENT_GUIDANCE_DIR / prompt_file(name)
    if not path.is_file():
        return False
    _, body = _read(path)
    return bool(_PLAYBOOK.search(body))


# For a worked input to load_prompt(), see test_empty_body_raises in
# ../../../tests/test_prompts.py.
def load_prompt(name: str, playbook: str = "", *, include_skill_body: bool = False) -> dict[str, str]:
    """Read one agent's prompt, optionally with a playbook spliced into it.

    Args:
        name: Stable run key without a file extension — ``"board/hypothesis"``.
        playbook: The stem of a file in `AGENT_GUIDANCE_DIR` — ``"governance"`` — or ``""``
            for a prompt as written. The prompt must carry a ``{{playbook}}`` line to
            receive one; see the module docstring for why that is an error and not a
            place to append.

    Returns:
        ``{"goal": ..., "system_prompt": ...}``, shaped to be passed straight into
        `core._ensure_agent`, which already compares both against the stored agent
        and updates it when either has changed.

    Raises:
        FileNotFoundError: No such prompt file, no such playbook, or an include naming
            a fragment whose instruction file is missing.
        ValueError: No `goal`, an empty body, malformed front matter, or a playbook
            given to a prompt with nowhere to put it.
    """
    from memstara.evaluation import active_plan

    snapshot = active_plan()
    if name == "board/hypothesis" and snapshot and f"board/blind_exploration:{playbook}" in snapshot.get("prompts", {}):
        name = "board/blind_exploration"
    if snapshot and f"{name}:{playbook}" in snapshot.get("prompts", {}):
        stored = dict(snapshot["prompts"][f"{name}:{playbook}"])
        if not include_skill_body:
            stored.pop("skill_body", None)
        return stored
    from memstara.control.catalog import canonical_name

    playbook = canonical_name(playbook) if playbook else playbook
    if name == "board/hypothesis" and playbook == "hiv-model-knowledge-with-graph-augmentation":
        raise ValueError("The retired hybrid hypothesis skill requires a saved run prompt")
    path = AGENT_GUIDANCE_DIR / prompt_file(name, playbook)
    front, body = _read(path)

    if "goal" not in front:
        raise ValueError(f"{path}: no 'goal' in front matter")

    if playbook:
        if not _PLAYBOOK.search(body):
            raise ValueError(
                f"{path}: asked for the {playbook!r} playbook and has no {{{{playbook}}}} line to put it on"
            )
        from memstara.control.catalog import resolve

        item = resolve(playbook)
        if playbook == "shared-ml-reference":
            raise ValueError(
                "ML reference knowledge is not a selectable skill. Select an ML skill such as ml_logistic_regression."
            )
        if playbook == "shared-ml-results" and name != "board/report":
            raise ValueError(
                "ML Results Presenter is an Explanation agent skill. "
                "Select an ML skill such as ml_logistic_regression for the ML agent."
            )
        if playbook.startswith("shared-") and item and name != f"board/{item['stage']}":
            raise ValueError(f"{playbook}: skill belongs to {item['stage']}, not {name}")
        if playbook.startswith("user-") or (item and item.get("source", "").startswith("Shared document")):
            if not item:
                raise FileNotFoundError(f"Unknown user skill: {playbook}")
            text = item["content"]
        else:
            if not item:
                raise FileNotFoundError(f"Unknown skill: {playbook}; available: {playbook_names()}")
            book = next(path for stage, path in project_playbooks()
                        if stage == item["stage"] and path.stem == item["id"])
            _, text = _read(book)
            if not text:
                raise ValueError(f"{book}: the playbook is empty")
        body = _PLAYBOOK.sub(lambda _: f"{text}\n\n", body, count=1)

    # Whatever is left goes, playbook or not: a marker nobody filled is a line of syntax
    # for the model to puzzle over, and a second marker is a stage asking for two
    # standards, which is a prompt to fix rather than a case to support.
    body = _PLAYBOOK.sub("", body)
    body = _INCLUDE.sub(_resolve_include(path), body)

    if not body:
        raise ValueError(f"{path}: the prompt body is empty")

    if name == "board/ml":
        if playbook in ("ml_logistic_regression", "ml_xgboost"):
            body += "\n\n" + _read(AGENT_GUIDANCE_DIR / prompt_file("board/_ml_common"))[1]
    # The assembled body is what the model receives as its system instruction. The selected
    # skill can also be retained separately for the later feature review.
    definition = {"goal": front["goal"], "system_prompt": body}
    if include_skill_body and playbook:
        definition["skill_body"] = _INCLUDE.sub(_resolve_include(path), _PLAYBOOK.sub("", text))
    return definition


def _resolve_include(path: Path) -> Callable[[re.Match[str]], str]:
    """Resolve Board fragments by key and local fragments beside their prompt."""

    def _include(match: re.Match[str]) -> str:
        fragment = match.group(1)
        source = path.parent / f"{fragment}.md"
        if path.parent.name == "instructions" and path.parent.parent.parent == AGENT_GUIDANCE_DIR and fragment in BOARD_FOLDERS:
            source = AGENT_GUIDANCE_DIR / prompt_file(f"board/{fragment}")
        _, text = _read(source)
        return text

    return _include


# For a worked input to prompt_digest(), see test_two_playbooks_are_two_digests in
# ../../../tests/test_prompts.py.
def prompt_digest(name: str, playbook: str = "") -> dict[str, str]:
    """The sha256 of each field an agent is given, for a run's record.

    A digest and not the text: what a run directory is read for is *which wording
    produced this*, and two runs whose digests match were told the same thing — an
    answer a person gets in one glance and does not get from two copies of 13,000
    characters. The text is not lost by being left out, because the digest belongs to
    a commit: one file per agent under `src/memstara/agent_guidance/` means `git log` on that
    file is the list of every wording it has ever had.

    Digested **after** the comments are stripped and both includes resolved, so it is a
    digest of what the model received. Editing a `<!-- -->` block does not change it,
    and editing `_claim_preamble.md` changes it for all three stages that include it —
    both of which are the truth about that edit.

    **This is why `playbook` is an argument here and not only on `load_prompt`.** The run
    record is written from these digests (`src/memstara/pipeline/board.py`), so a playbook
    that reached the model without reaching the digest would leave the record unable to
    say which condition the run was — two runs told different things and recorded as
    having been told the same. The name is stored beside the digest as well, because a
    changed hash says *something moved* and not *which standard was applied*.

    Args:
        name: The same path `load_prompt` takes — ``"board/hypothesis"``.
        playbook: The same playbook `load_prompt` takes, and it must be the same one.

    Returns:
        ``{"goal": <hex>, "system_prompt": <hex>}``.

    Raises:
        FileNotFoundError, ValueError: Whatever `load_prompt` raises, unchanged.
    """
    return {
        field: hashlib.sha256(text.encode("utf-8")).hexdigest() for field, text in load_prompt(name, playbook).items()
    }

@lru_cache(maxsize=256)
def _verify_system_source(root: Path, content: str) -> None:
    """Accept a sequence of entire Markdown bodies, template fragments and goals.

    Frozen runs can predate the file-only contract. Verify the actual outbound
    message too, without rewriting the frozen snapshot or its audit history.
    """
    paths = set(root.glob("*/instructions/*.md")) | set(root.glob("*/skills/**/*.md"))
    paths.update(root.glob("shared/*.md"))
    # Previously frozen runs can still contain the original explicit-identity data instructions.
    paths.update((root / "data_agent/frozen").glob("data.md"))
    fragments = set()
    for path in paths:
        if path.stem.endswith("_KR") or "originals" in path.parts or _is_hiv_v3_draft(path, root) or not path.resolve().is_relative_to(root.resolve()):
            continue
        front, body = _read(path)
        if front.get("goal"):
            fragments.add(front["goal"])
        fragments.update(piece.strip() for piece in re.split(r"^\{\{\w+\}\}$", body, flags=re.M) if piece.strip())
    # Each splice is a whole-line include. Explore every matching boundary
    # so a short fragment cannot shadow a longer valid alternative.
    text = content.strip()
    pending = [0]
    visited = set()
    while pending:
        start = pending.pop()
        if start == len(text):
            return
        if start in visited:
            continue
        visited.add(start)
        for fragment in fragments:
            end = start + len(fragment)
            if text.startswith(fragment, start) and (end == len(text) or text[end] == "\n"):
                while end < len(text) and text[end] == "\n":
                    end += 1
                pending.append(end)
    raise ValueError("System message contains text outside the original agent_guidance instructions and skills")


def _verify_task_data(data) -> None:
    # A report or retry can wrap a previous request. Validate those envelopes
    # too. Source excerpts, user objectives and model-written results are data.
    if not isinstance(data, (dict, list)):
        raise ValueError("Expected structured model task data")
    if isinstance(data, list):
        for row in data:
            if isinstance(row, (dict, list)):
                _verify_task_data(row)
    else:
        if data.keys() & {"instructions", "instruction", "system_prompt", "developer_prompt",
                          "prompt", "guidance", "filter_guidance", "next_action"}:
            raise ValueError("Task data contains an additional model instruction")
        for name in ("task", "task_input", "report_input"):
            if name in data:
                nested = data[name]
                _verify_task_data(json.loads(nested) if isinstance(nested, str) else nested)


# For a worked input to verify_model_messages(), see
# test_wrapped_report_cannot_reintroduce_a_controller_instruction in
# ../../../tests/test_original_agent_guidance.py.
def verify_model_messages(messages) -> None:
    """Enforce source and request shape immediately before calling Motoro's transport."""
    for message in messages:
        role = message["role"]
        if role not in ("user", "system", "assistant", "tool"):
            raise ValueError("Unsupported model message role")
        if role not in ("system", "user"):
            continue
        content = message["content"]
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        for block in blocks:
            if role == "user" and block.get("type") == "image_url":
                continue
            if block.get("type") != "text":
                raise ValueError("Expected text in a pipeline model request")
            if role == "system":
                _verify_system_source(AGENT_GUIDANCE_DIR, block["text"])
            else:
                _verify_task_data(json.loads(block["text"]))
