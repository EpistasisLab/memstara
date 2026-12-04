# To trace how this module is used, follow its import in board.py and hybrid.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_agent_explorer.py and
# ../../../tests/test_scene_identity.py.
"""Board agent provisioning, trial perspectives and tool selection."""

from __future__ import annotations

import uuid  # run ids
from collections.abc import Sequence
from typing import Any

from motoro.runner import (
    create_agent,
    get_agent_by_name,
    update_agent,
)
from motoro.schemas.agent import ModelConfig

from memstara.pipeline.stage_contracts import CONTRACTS, WORKER_KEYS, LEGACY_QUESTION_TOOLS
from memstara.pipeline.stage_contracts import question_tool_names as question_tool_names
from memstara.pipeline.prompts import load_prompt

PERSPECTIVES: list[str] = [
    "from a metabolic-pathway perspective",
    "from a cardiovascular risk-factor perspective",
    "from a demographic and age perspective",
    "from a chronic-inflammation perspective",
    "from a lipid-metabolism perspective",
    "from a glycemic-control perspective",
    "from a lifestyle-factor perspective",
    "from an anthropometric-measurement perspective",
    "using laboratory measurements only",
    "using vital signs only",
    "using modifiable risk factors only",
    "using non-modifiable baseline factors only",
    "using only the best-evidenced markers",
    "using markers likely to be weakly correlated with each other",
    "using whatever is most routinely measured in clinical practice",
    "using the cheapest measurements to obtain",
    "using the markers least likely to be missing",
    "using markers that act through several pathways at once",
    "using markers specific to a single pathway",
    "aiming for maximum performance from the fewest columns",
]


# Minimum columns the hypothesis agent must choose (no upper bound — the agent
# decides how many OKF-grounded columns the hypothesis needs).
# src/memstara/trace/report.py uses this to flag runs where the agent chose nothing at all.
COLUMN_COUNT_MIN = 1


def perspective_for(trial: int) -> str:
    """Which angle this trial is asked to take.

    Trial number -> perspective phrase. It is a modulo (%), so past trial 20 it wraps
    back to the beginning.
    """
    return PERSPECTIVES[trial % len(PERSPECTIVES)]


def temperature_for(trial: int) -> float:
    """Add a little sampling diversity on top of the perspective diversity.

    0.30, 0.45, 0.60, 0.75 and 0.90 are used in rotation. The higher the temperature,
    the less predictable the model's answer.

    Is the perspective not enough on its own? No — at a low temperature the same
    perspective yields nearly the same answer every time. Both have to be shaken for
    20 trials to be worth 20 trials.
    """
    return round(0.3 + (trial % 5) * 0.15, 2)


# --------------------------------------------------------------------------- #
#  Agent provisioning — idempotent by name: found by name, created if absent
# --------------------------------------------------------------------------- #
#
# An agent is a **durable resource.** It is stored in core's DB and found again by the
# same name on the next run. So editing a prompt in this file does **not** reach an
# already-created agent by itself — `_ensure_agent` finds what differs and updates it.

# For a worked input to _ensure_agent(), see
# test_same_model_refreshes_changed_endpoint_and_generation_settings in
# ../../../tests/test_board_model_provisioning.py.
async def _ensure_agent(name: str, **kwargs: Any) -> Any:
    """Idempotent by name, but refresh the definition when it has drifted.

    Returning the existing agent untouched makes the --provider / --model flags
    silently ineffective, and it also means an edited file under `src/memstara/agent_guidance/`
    never reaches the running agent: an agent is a durable resource and its
    configuration was frozen at creation time. See `_ensure_agent_from_file` below.

    An agent's identity is its role (its name), not its model or its wording, so the
    right move is to keep the name and update what changed.
    """
    existing = await get_agent_by_name(name)
    if existing is None:
        return await create_agent(name=name, **kwargs)

    updates: dict[str, Any] = {}

    wanted_mc = kwargs.get("model_config")
    if wanted_mc is not None:
        # The ORM attribute is model_config_data; only the DB column is named
        # model_config (models/agent.py:49). Reading existing.model_config here
        # would pick up pydantic's own class attribute instead.
        current = existing.model_config_data or {}
        if current != wanted_mc.model_dump(mode="json"):
            updates["model_config"] = wanted_mc

    for attr in ("system_prompt", "goal"):
        wanted = kwargs.get(attr)
        if wanted is not None and getattr(existing, attr, None) != wanted:
            updates[attr] = wanted

    if updates:
        updated = await update_agent(existing.id, **updates)
        if updated is not None:
            return updated
    return existing


async def _ensure_agent_from_file(name: str, prompt: str, playbook: str = "", **kwargs: Any) -> Any:
    """`_ensure_agent`, with `goal` and `system_prompt` read from a prompt file.

    Args:
        name: The agent's name, from `BOARD_AGENT_NAMES`.
        prompt: Stable instruction key, for example "board/hypothesis".
        playbook: A behavioural standard to splice into that prompt, or "" for the
            prompt as written. Nothing below here needs to know: `_ensure_agent`
            compares the `system_prompt` it is handed against the stored one and
            updates it, so a run that attaches a playbook and one that does not
            reprovision the same agent in the same way.
        **kwargs: Passed straight through; `model_config` and `pattern_config` in
            practice.

    Returns:
        The agent, created or refreshed. `load_prompt` raises rather than handing
        back an empty prompt, so a mis-named or malformed file fails here, loudly,
        before any model is called.
    """
    return await _ensure_agent(name, **load_prompt(prompt, playbook), **kwargs)


# Compatibility views of the central stage inventory. Keep these five worker keys
# and durable names unchanged so old runs, cost records and UI schedules stay linked.
# New question generation and evidence review use separate per-execution agents.
BOARD_AGENT_NAMES = {key: f"memstara-board-{key}" for key in WORKER_KEYS}
BOARD_TOOLS = {key: set(CONTRACTS[key].tools) for key in WORKER_KEYS}
BOARD_SERVERS = {key: set(CONTRACTS[key].servers) for key in WORKER_KEYS}
QUESTION_TOOLS = set(LEGACY_QUESTION_TOOLS)  # Historical definition only.
QUESTION_SERVERS = set(CONTRACTS["question"].servers)


def hypothesis_agent_names(playbooks: Sequence[str]) -> list[str]:
    """One durable identity per skill, including single-hypothesis configurations.

    The legacy unsuffixed name remains for an empty skill. A nonempty skill must
    keep the same identity when another hypothesis is added or removed.
    """
    base = BOARD_AGENT_NAMES["hypothesis"]
    return [f"{base}-{book}" if book else base for book in (playbooks or [""])]


def _sole(books: dict[str, list[str]], stage: str) -> str:
    """The one playbook a single-agent stage was given, or "" for none.

    Only `hypothesis` runs an agent per standard. Every other stage takes at most
    one, which `board.main` refuses at argument-parsing time rather than here — this
    reads the first and would rather be given a list of one.
    """
    return (books.get(stage) or [""])[0]


# For a worked input to board_workers(), see test_agent_names_are_separate_across_independent_runs
# in ../../../tests/test_pipeline_workspace.py.
def board_workers(playbooks: dict[str, list[str]] | None = None, namespace: str = "") -> dict[str, tuple[str, str]]:
    """Worker key -> (agent name, the playbook that worker carries).

    **The one place that decides what the workers of a run are.** `provision_board_agents`
    builds its agents from this and `board.run` writes `prompts.json` from it, so the
    record and the agents cannot describe different runs — which they would the moment
    two functions each derived the key format from the same rule in their own words.

    The keys are worker keys: the stage name for the first agent of each stage, and
    `hypothesis#2`, `hypothesis#3`, … for the further hypothesis agents a run with
    several standards has. Use `stage_of` to get back to something `BOARD_TOOLS` can be
    keyed by.

    Args:
        playbooks: Stage -> the standards it was given, in worker order. Only
            `hypothesis` may hold more than one; `board.main` refuses the others.

    Returns:
        An ordered mapping, hypothesis workers first. `""` as a playbook means the
        prompt as written.
    """
    books = playbooks or {}
    hypothesis_books = books.get("hypothesis") or [""]
    out = {
        ("hypothesis" if k == 0 else f"hypothesis#{k + 1}"): (name, book)
        for k, (name, book) in enumerate(zip(hypothesis_agent_names(hypothesis_books), hypothesis_books, strict=True))
    }
    for stage in ("data", "ml", "interpreter", "report"):
        choices = (books.get(stage) or [""]) if stage == "interpreter" else [_sole(books, stage)]
        for k, book in enumerate(choices):
            key = stage if k == 0 else f"{stage}#{k + 1}"
            name = BOARD_AGENT_NAMES[stage]
            if stage == "interpreter" and book:
                name += f"-{book}"
            out[key] = (name, book)
    return {key: (f"{name}-{namespace}" if namespace else name, book) for key, (name, book) in out.items()}


# For a worked input to provision_board_agents(), see
# test_six_agent_profiles_reach_workers_and_question_run in
# ../../../tests/test_board_model_provisioning.py.
async def provision_board_agents(
    *,
    provider: str = "",
    model: str = "",
    playbooks: dict[str, list[str]] | None = None,
    namespace: str = "",
    stage_models: dict | None = None,
) -> dict[str, uuid.UUID]:
    """Create the board-driven agents (or find the existing ones)."""
    from memstara.stage_models import deployment_profiles, validate_profiles, for_stage

    profiles = validate_profiles(stage_models) if stage_models else deployment_profiles()
    react = {"execution_pattern": "reason_act"}

    out: dict[str, uuid.UUID] = {}
    for key, (name, book) in board_workers(playbooks, namespace).items():
        selected_model = ModelConfig(**for_stage(profiles, key))
        agent = await _ensure_agent_from_file(
            name,
            f"board/{stage_of(key)}",
            book,
            model_config=selected_model,
            pattern_config=react,
        )
        out[key] = agent.id
    return out


def stage_of(worker_key: str) -> str:
    """The stage a key from `provision_board_agents` belongs to.

    `"hypothesis#2"` -> `"hypothesis"`; every other key is already its own stage.
    Everything keyed by the five stages — `BOARD_TOOLS`, `BOARD_SERVERS`, the prompt
    path — must go through this, because a second hypothesis agent is a second
    **worker** and not a sixth stage.
    """
    return worker_key.split("#", 1)[0]


# --------------------------------------------------------------------------- #
#  Execution helpers
# --------------------------------------------------------------------------- #


# The caller supplies the servers and names allowed for a role. The returned definitions are the
# tools the worker can actually request.
# For a worked input to tools_for(), see test_mapping_stage_still_has_catalog in
# ../../../tests/test_question_input_isolation.py.
def tools_for(
    registry: Any,
    servers: set[str],
    *,
    only: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Select the tools an agent may use.

    Handing every agent every tool lengthens the prompt and invites calls to tools
    that are not that agent's business. Give each one only what it needs.

    *servers* narrows by server; *only* narrows further to named tools within them.

    Server granularity alone is not enough, and the gap showed up in a real run: the
    hypothesis agent once used `describe_dataset` to learn which columns existed, but that
    tool ships in the same server as `slice_columns`, so it was handed the cutter too —
    and called it once per trial, three times over a three-trial run. Cutting the
    dataset is the data stage's job. The point of separating the stages is that the
    final result can be traced to the hypothesis agent's judgement, and that only holds
    if it cannot do the other stages' work itself.

    The same shape is about to matter more. A shared work board arrives as one server
    holding tools for every stage — creating a task, claiming one, writing a result
    back. Without tool-level filtering, giving any agent the board would give it all
    of those, and "each agent only takes its own work" would stop being true.
    """
    server_ids = [
        key
        for key, entry in registry.servers.items()
        if entry.name in servers and (entry.owner_id is None or entry.is_system)
    ]
    picked = [t for t in registry.get_all_tools(server_ids=server_ids) if t.get("server") in servers]
    if only is None:
        return picked
    from memstara.evaluation import active_plan
    from memstara.pipeline.stage_contracts import optional_tools

    allowed = only | optional_tools(active_plan(), candidate=bool({"propose_questions", "create_task"} & only))
    result = [t for t in picked if t.get("tool_name") in allowed]
    from memstara.pipeline.question_isolation import enabled as question_isolation_enabled, tools_for as question_tools_for
    if "propose_questions" in only and question_isolation_enabled(active_plan()):
        result = question_tools_for(result, active_plan())
    return result
