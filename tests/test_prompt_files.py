# This test imports local code from ../src/memstara/paths.py and
# ../src/memstara/pipeline/prompts.py.
# Cases include "every agent has a loadable prompt" and "optional local rules do not change prompt
# inventory".
"""The prompt files this repository actually ships.

`tests/test_prompts.py` tests the loader against fixtures. This file tests the bundled Board
prompts, and it exists for one reason the loader tests cannot cover: **a prompt is now
edited by someone who never opens `core.py`.** That is the whole point of the move, and
it is also what removes the reader who used to notice.

`core.py` is not imported here, so the expected agent names are written out below rather
than read from `BOARD_AGENT_NAMES`. That duplication is deliberate and
it is not free: adding an agent means editing this list too. CI has no `../motoro`
checkout and no litellm, so a test that imported
`core.py` would fail on the runner and nowhere else — a duplicated list that fails loudly
is worth more than an import that cannot run.
"""

from __future__ import annotations

import pytest

from memstara.paths import AGENT_GUIDANCE_DIR
from memstara.pipeline.prompts import load_prompt, playbook_names, project_playbooks, prompt_file

AGENTS = [
    "board/hypothesis", "board/data", "board/ml", "board/interpreter",
    "board/concept_evidence_review", "board/blind_exploration",
    "board/final_feature_review", "board/report",
    "board/blind_exploration_no_knowledge",
]

#: Files that are not agents. A fragment has no goal and is never loaded on its own.
FRAGMENTS = ["board/_claim_preamble", "board/_ml_common", "board/_two_way_data"]

#: Optional local instructions, never a runtime prompt. Fresh clones omit them.
NOT_A_PROMPT = ["CLAUDE"]


def prompt_files() -> list:
    files = [*AGENT_GUIDANCE_DIR.glob("*/instructions/**/*.md"), *AGENT_GUIDANCE_DIR.glob("shared/**/*.md")]
    return sorted(path for path in files if not path.name.endswith("_KR.md"))


@pytest.mark.parametrize("name", AGENTS)
def test_every_agent_has_a_loadable_prompt(name):
    """A rename in `core.py` without the matching file rename fails here, not at run time.

    Provisioning is the first thing a run does, so the real failure is cheap too — but
    it needs Postgres and a model, and this does not.
    """
    prompt = load_prompt(name)
    assert prompt["goal"], f"{name}: empty goal"
    assert prompt["system_prompt"], f"{name}: empty system prompt"


@pytest.mark.parametrize(("name", "skill", "relative_path"), [
    ("board/exploration_instruction", "", "hypothesis_agent/instructions/exploration_instruction.md"),
    ("board/exploration_instruction_no_knowledge", "", "hypothesis_agent/instructions/exploration_instruction_no_knowledge.md"),
    ("board/blind_exploration", "addiction-psychiatric", "hypothesis_agent/instructions/exploration_instruction.md"),
    ("board/blind_exploration", "hiv-no-knowledge", "hypothesis_agent/instructions/exploration_instruction_no_knowledge.md"),
    ("board/concept_evidence_review", "", "hypothesis_agent/instructions/concept_evidence_review.md"),
    ("board/question_review", "", "hypothesis_agent/instructions/concept_evidence_review.md"),
    ("board/report", "shared-hiv", "explanation_agent/instructions/report.md"),
])
def test_recorded_prompt_source_matches_the_file_selected_for_the_skill(name, skill, relative_path):
    assert prompt_file(name, skill).as_posix() == relative_path
    assert (AGENT_GUIDANCE_DIR / prompt_file(name, skill)).is_file()


def test_retired_hybrid_skill_cannot_fall_back_to_the_generic_hypothesis_prompt(monkeypatch):
    monkeypatch.setattr("memstara.evaluation.active_plan", lambda: {})
    with pytest.raises(ValueError, match="retired hybrid"):
        load_prompt("board/hypothesis", "hiv-model-knowledge-with-graph-augmentation")


def test_no_file_is_unaccounted_for():
    """A prompt nothing loads is a prompt nobody knows is dead.

    The failure this catches is an agent renamed and its old file left behind: the run
    keeps working, and the stale file goes on being edited by whoever finds it first.
    """
    on_disk = {p.relative_to(AGENT_GUIDANCE_DIR).with_suffix("").as_posix() for p in prompt_files()}
    assert on_disk - set(NOT_A_PROMPT) == {prompt_file(name).with_suffix("").as_posix() for name in AGENTS + FRAGMENTS}


@pytest.mark.parametrize("name", AGENTS)
def test_the_outcome_column_is_never_named_to_an_agent(name):
    """`HIV_DETECTABLE` is the target and is never a feature.

    A model that can see the label does not predict it, it reads it. Until the prompts
    were files this rule was enforced only at the tool servers
    and was unenforceable in the prompt text.
    """
    prompt = load_prompt(name)
    assert "HIV_DETECTABLE" not in prompt["system_prompt"]
    assert "HIV_DETECTABLE" not in prompt["goal"]


def test_a_fragment_carries_no_goal():
    """`_claim_preamble.md` is included into three prompts, so a goal in it would be
    silently dropped — the loader returns only the including file's front matter."""
    for name in FRAGMENTS:
        text = (AGENT_GUIDANCE_DIR / prompt_file(name)).read_text(encoding="utf-8")
        assert not text.startswith("---"), f"{name}: a fragment must not declare front matter"


def test_the_shared_preamble_reaches_the_explicit_identity_claimers():
    """Only roles that supply their own worker identity receive the shared preamble."""
    marker = "Your work comes from a shared board"
    for stage in ("ml", "interpreter"):
        assert marker in load_prompt(f"board/{stage}")["system_prompt"], stage
    assert "worker" not in load_prompt("board/data")["system_prompt"]
    assert marker not in load_prompt("board/hypothesis")["system_prompt"]


def test_previous_data_prompt_remains_verifiable_on_resume():
    from memstara.pipeline.prompts import _read, verify_model_messages

    _, template = _read(AGENT_GUIDANCE_DIR / "data_agent/frozen/data.md")
    _, skill = _read(AGENT_GUIDANCE_DIR / "data_agent/skills/data_manual_split.md")
    _, shared = _read(AGENT_GUIDANCE_DIR / "shared/_claim_preamble.md")
    frozen = template.replace("{{playbook}}", skill).replace("{{_claim_preamble}}", shared)
    verify_model_messages([{"role": "system", "content": frozen}])


# --------------------------------------------------------------------------- #
#  The playbooks, which are prompt text by another route
# --------------------------------------------------------------------------- #
#
# Generic playbooks can be loaded at marked stages. Specialist aliases belong
# only to their owning stage, including the Heart Failure Explanation aliases.
MARKED_STAGES = ["board/ml", "board/hypothesis"]
SPECIALIST_PLAYBOOKS = {
    "report_heart_failure_cardiovascular": "board/report",
    "report_heart_failure_cardiorenal": "board/report",
}


def playbook_cases():
    for book in playbook_names():
        for stage in ([SPECIALIST_PLAYBOOKS[book]] if book in SPECIALIST_PLAYBOOKS else MARKED_STAGES):
            yield stage, book


def test_every_playbook_loads_into_an_appropriate_prompt():
    assert playbook_names(), "no playbooks — this test would then check nothing"
    for stage, book in playbook_cases():
        body = load_prompt(stage, book)["system_prompt"]
        assert body, f"{stage} + {book}: empty"
        assert body != load_prompt(stage)["system_prompt"], (
            f"{stage} + {book}: the playbook did not change the prompt"
        )


@pytest.mark.parametrize("book", SPECIALIST_PLAYBOOKS)
@pytest.mark.parametrize("stage", MARKED_STAGES)
def test_specialist_aliases_cannot_reach_other_agents(book, stage):
    with pytest.raises(ValueError, match="skill belongs to report"):
        load_prompt(stage, book)


def test_the_outcome_column_is_never_named_in_a_playbook():
    """Same rule as the prompts, same reason. A playbook reaches a model the same way a
    prompt does, and it is the newer of the two routes, so it is the one likely to be
    written without knowledge of the fixed-target extraction contract."""
    visible = set(playbook_names())
    for _, path in project_playbooks():
        book = path.stem
        if book not in visible:
            continue
        text = path.read_text(encoding="utf-8")
        assert "HIV_DETECTABLE" not in text, book


def test_no_comment_survives_into_a_playbook():
    for stage, book in playbook_cases():
        body = load_prompt(stage, book)["system_prompt"]
        assert "<!--" not in body and "-->" not in body, f"{stage} + {book}"


def test_a_playbook_carries_no_front_matter():
    """It is read by the same splitter as a prompt, which knows one key — `goal` — and
    would either raise on a playbook's keys or silently drop them into nothing."""
    visible = set(playbook_names())
    for _, path in project_playbooks():
        book = path.stem
        if book not in visible:
            continue
        text = path.read_text(encoding="utf-8")
        assert not text.startswith("---"), book


def test_no_comment_survives_into_a_prompt():
    """The `<!-- -->` blocks carry the reasoning and are for people, not models.

    Checked against the shipped files rather than a fixture because the cost of getting
    it wrong lands here: the comments are long, and a model reading them would be told
    about its own prompt's history.
    """
    for name in AGENTS:
        prompt = load_prompt(name)
        assert "<!--" not in prompt["system_prompt"], name
        assert "-->" not in prompt["system_prompt"], name


@pytest.mark.parametrize("local_rules", [False, True])
def test_optional_local_rules_do_not_change_prompt_inventory(tmp_path, monkeypatch, local_rules):
    """Both a fresh clone and a developer checkout must detect missing/extra prompts."""
    monkeypatch.setattr(__import__(__name__, fromlist=['AGENT_GUIDANCE_DIR']), 'AGENT_GUIDANCE_DIR', tmp_path)
    for name in AGENTS + FRAGMENTS:
        path = tmp_path / prompt_file(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test prompt", encoding="utf-8")
    if local_rules:
        (tmp_path / "CLAUDE.md").write_text("local instructions", encoding="utf-8")
    test_no_file_is_unaccounted_for()
    unexpected = tmp_path / "shared/obsolete.md"
    unexpected.write_text("obsolete prompt", encoding="utf-8")
    with pytest.raises(AssertionError):
        test_no_file_is_unaccounted_for()
    unexpected.unlink()
    (tmp_path / prompt_file(AGENTS[0])).unlink()
    with pytest.raises(AssertionError):
        test_no_file_is_unaccounted_for()
