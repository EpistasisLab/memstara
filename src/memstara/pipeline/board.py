#!/usr/bin/env python3
# To trace how this module is used, follow its import in proposal.py and ../control/service.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_combinations.py and
# ../../../tests/test_board_ablation.py.
"""Run experiments through the shared Board task queue."""

# How to read this file
# Role order within one replicate: Hypothesis → Data → ML → Interpretation → Explanation.
# Start at run() to follow one replicate (trial) of a dataset experiment.
# A wave groups the trials scheduled together. The six numbers below match
# the progress messages printed during a run.
#
# (1) Prepare the agents. Resolve the selected skills and models for each role.
# (2) Connect to the MCP servers that provide tools for this experiment.
# (3) Pick the tools each role can call. See agent_guidance/ for the Markdown
#     instructions and skills that tell an agent how to carry out its own work.
# (4) Start hypothesis exploration in explore_matcher_wave(). Follow explore_wave()
#     in hypothesis_exploration.py for the steps within a trial. The hypothesis agent
#     registers concepts, using OKF sources when enabled. The controller matches
#     concepts to candidate columns. The agent's
#     final feature selection becomes the input to a new data task on the board.
# (5) Process that task. Data prepares the selected columns and dataset splits.
#     ML trains and scores the model. The interpreter explains the saved results.
#     Each successful submit_result() in mcp_servers/blackboard.py updates the row:
#         data/ready -> ml/ready -> interpret/ready -> done
#     run_ready_tasks() checks the board and launches workers for ready tasks. This keeps each
#     trial in order while allowing workers on different trials to run concurrently.
# (6) check_wave_completion() verifies the saved task states. When the run calls
#     for a per-wave explanation, write_wave_report() saves it before the final report.
#
# To trace one worker's tool calls, follow call_agent() to Motoro's execute_run().
# To trace the handoff to the next worker, follow the task's type and status.

from __future__ import annotations

# ---- standard library -------------------------------------------------------
from contextvars import ContextVar
import argparse  # command-line arguments (things like --trials 3)
import asyncio  # async execution. Most functions in this file are async
import csv  # used to read only the dataset's first line (the column names)
import json  # the JSON strings the tools return, turned into Python values
import os  # reading environment variables
import re  # used for exactly one password-masking regex
import sys  # sys.executable (the path of this Python) and stderr output
import time  # used only to measure how long each stage took
import uuid  # turns the run_id string back into a UUID when writing trace files
from datetime import datetime
from pathlib import Path
from typing import Any

# ---- outside packages -------------------------------------------------------
import asyncpg  # PostgreSQL async driver. Used only to query the board directly

# ---- the rest of the package -------------------------------------------------
# LITELLM_LOG has to be set before litellm is imported, and `memstara.pipeline.core`
# below drags litellm in. There used to be a bare `import` of the env module here to force
# that order. It is gone: reaching this module at all runs `memstara/__init__.py`
# first, and that is where the variable is now set. See its docstring.
from memstara.env import load_env, model_environment_errors

# memstara/blackboard.py — the board table's definition and connection details
from memstara.blackboard import BoardBusy, dsn, run_lock
from memstara.pipeline.run_ownership import (
    RunOwnershipLost,
    RunLockCleanupError,
    ownership_lost,
    require_ownership,
    record_interruption,
    record_cleanup_warning,
)

# memstara/logging_setup.py — makes a directory per run and also keeps the log in a file
from memstara.logging_setup import drain_llm_requests, new_run_dir, setup_logging, tee_console

# memstara/pipeline/core.py — Board worker provisioning and tool permissions
from memstara.pipeline.core import (
    BOARD_SERVERS,  # the tool servers each stage is allowed to reach
    BOARD_TOOLS,  # the individual tool names each stage is allowed
    QUESTION_SERVERS,  # ...and the same two, for the hypothesis agent's other job
    question_tool_names,
    board_workers,  # the roster: worker key -> (agent name, its playbook)
    provision_board_agents,  # creates or fetches the agents on that roster
    stage_of,  # worker key -> stage; "hypothesis#2" is not a sixth stage
    tools_for,  # picks out of the registry only the tools to be used
)

# memstara/pipeline/prompts.py — what each agent is told, and its fingerprint
from memstara.pipeline.prompts import load_prompt, prompt_digest, prompt_file
from memstara.pipeline.failures import PipelineExecutionFailure
from memstara.pipeline import manual_split

# memstara/mcp_servers/frontmatter.py — the same reader the okf server uses for --skill.
# Imported so a malformed skill is refused here, by the same code that will enforce it,
# rather than a second parser that could come to disagree with it.
from memstara.mcp_servers.frontmatter import parse_field_filter

# memstara/paths.py, memstara/servers.py — where things are, and how the five tool
# servers are launched. One copy each, for both pipelines and for preflight.
from memstara.paths import DEFAULT_OUTPUT_DIR, PACKAGE_ROOT, AGENT_GUIDANCE_DIR
from memstara.servers import launch_table

# The function that writes one run out in a form a person can read. render is used
# rather than dump_all — dump_all presumes the todo_rows.json shape of the 02 path.
# See write_traces().
from memstara.trace.run import render

# ---- motoro (the repo next door, installed editable) ------------------
from motoro.mcp.registry import MCPServerRegistry
from motoro.runner import create_run, execute_run
from motoro.services.mcp_service import (
    get_server_by_name,
    hydrate_registry,
    register_server,
    update_server,
)

# The CLI uses this output root when the caller supplies no run directory.
OUT_DIR = DEFAULT_OUTPUT_DIR

# These workers claim tasks from the shared PostgreSQL queue.
# Only these roles claim ready rows. Hypothesis seeds the work; Explanation reads results after
# analysis.
CLAIMING_STAGES = ("data", "ml", "interpreter")

# How long to wait when every remaining task is in progress and none is stale yet.
# Staring at the board without a pause keeps the computer busy for no gain.
POLL_SECONDS = 15

# Keys are agent roles. Values are the task types stored in PostgreSQL.
# The interpreter worker therefore looks for tasks counted under "interpret/ready".
STAGE_TASK_TYPE = {"data": "data", "ml": "ml", "interpreter": "interpret"}


# --------------------------------------------------------------------------- #
#  The things that show the stages on screen
# --------------------------------------------------------------------------- #
#
# Why they are needed — following along in a debugger, the screen fills with logs and
# finding by eye which stage it is in is hard. These make (1) through (6) of "How to
# read this file" at the top visible on the screen as well.
#
# They go out on stdout. That is fine because this is the parent process — what the MCP
# protocol travels over is the children's stdout.

# Pair stage start and finish messages by display number. Elapsed times use the monotonic clock.
_STEP_STARTED: dict[str, float] = {}


# Console helpers format progress for the operator. Follow the board reads below to inspect actual task state.
def step(number: str, title: str, detail: str = "") -> None:
    """Mark the start of a stage boldly.

    e.g.
        ══════════════════════════════════════════════════════════
         (2) switch on the four machines
        ══════════════════════════════════════════════════════════
    """
    print()
    print("=" * 74)
    print(f" {number} {title}" + (f"   —   {detail}" if detail else ""))
    print("=" * 74)
    _STEP_STARTED[number] = time.monotonic()


def done(number: str, result: str = "") -> None:
    """The result of the stage just finished and how long it took, on one line.

    Why the time is printed with it — where the time goes has to be visible. Usually the
    stage that calls the LLM takes longer than all the rest put together.
    """
    took = time.monotonic() - _STEP_STARTED.get(number, time.monotonic())
    print(f"   ✓ {result}" + f"   ({took:.1f}s)" if result else f"   ✓ ({took:.1f}s)")


def note(text: str) -> None:
    """Report progress within a stage on one line. The indent shows it belongs to the stage."""
    print(f"   · {text}")


def _redacted_dsn() -> str:
    """The board's address with the password removed, safe to print in an error."""
    # postgresql://user:password@host/db  ->  postgresql://user:***@host/db
    # The connection address has to appear in the error message, but the password
    # must not go with it.
    return re.sub(r"://([^:/@]+):[^@]*@", r"://\1:***@", dsn())


# For a worked input to check_environment(), see
# test_preparation_failure_is_recorded_before_agents in ../../../tests/test_predictor_cache.py.
# region Startup checks and MCP connections
async def check_environment(
    provider: str = "",
    y_column: str = "",
    *,
    use_okf: bool = True,
    use_data: bool = True,
    prepare_matcher: bool = False,
    run_dir: Path | None = None,
    stage_models: dict | None = None,
) -> list[str]:
    """Everything missing, reported at once, before anything starts.

    What is missing is collected **all together** rather than reported one at a time.
    Fix one, run again, find another one missing — that is what this removes.

    An empty list coming back means "ready".

    Args:
        provider: legacy CLI model metadata. Credentials follow the selected profiles.
            Omit both provider and stage_models to skip model checks in data-only diagnostics.
        stage_models: frozen assignments, or current deployment profiles when omitted.
        y_column: the outcome variable chosen with `--y-column`. Checks that the name
            really is in the dataset. An empty string skips it.
    """
    problems: list[str] = []  # if there is even one thing in here, it does not run

    # Two databases, and they are not interchangeable. core keeps its agents and run
    # history in MOTORO_DATABASE_URL; the board and the results table live in Memstara's
    # own server (MEMSTARA_DATABASE_URL, compose.yml). Only the first is required
    # here — the second has a working default pointing at the compose container.
    #
    #   MOTORO_DATABASE_URL  : core's  — the people's role descriptions and run history (5453)
    #   MEMSTARA_DATABASE_URL : ours    — the board and the finished drawer              (5463)
    # Check only inputs used by this execution mode. A proposal run and a dataset run have different prerequisites.
    for name, hint in (
        ("AGENTIC_OKF_BUNDLE_DIR", "the knowledge source folder"),
        ("MEMSTARA_DATASET_PATH", "the dataset csv"),
        ("MEMSTARA_OUTPUT_DIR", "where sub-datasets go"),
        ("MOTORO_DATABASE_URL", "core's own database — agents and run history"),
    ):
        if name == "AGENTIC_OKF_BUNDLE_DIR" and not use_okf:
            continue
        if name == "MEMSTARA_DATASET_PATH" and not use_data:
            continue
        value = os.environ.get(name, "").strip()  # empty string if unset
        if not value:
            problems.append(f"{name} is not set — {hint}")

    # LLM credentials. Empty, and the first agent call dies with "Azure Anthropic
    # requests require an api_base" — after one seeding has already been spent. Caught
    # here, it stops without spending anything.
    #
    # main() loads optional environment files before checking effective values.
    if provider or stage_models is not None:
        problems.extend(model_environment_errors(provider, stage_models))

    # Reachability, not just presence. An unreachable board fails later as an opaque
    # tool error inside an agent, which reads like a prompt problem — and then the wrong
    # place gets fixed.
    try:
        # Open and close a real board connection here so a bad database configuration surfaces before agent startup.
        conn = await asyncpg.connect(dsn())
        await conn.close()
    except Exception as e:  # noqa: BLE001 - any failure to reach it is the same problem
        problems.append(
            f"Memstara's database is not reachable at {_redacted_dsn()} — {type(e).__name__}. "
            "Start it with `docker compose up -d` in this folder."
        )

    # The outcome column has to exist in the dataset, and nothing checked that until
    # now. A wrong `--y-column` was caught in src/memstara/mcp_servers/data.py, deep inside the data stage,
    # after every hypothesis agent had already been paid for — and the run still ended
    # "successfully" and wrote a report full of nulls. The default is `outcome`, which
    # is not a column in this cohort, so the default path always went that way.
    dataset = os.environ.get("MEMSTARA_DATASET_PATH", "").strip()
    if y_column and dataset:
        try:
            # Only the header row is read. The file is large and the answer is on line 1.
            with open(dataset, newline="", encoding="utf-8") as fh:
                header = next(csv.reader(fh))
        except Exception as e:  # noqa: BLE001 - unreadable and absent are the same problem here
            problems.append(f"MEMSTARA_DATASET_PATH cannot be read at {dataset} — {type(e).__name__}.")
        else:
            if y_column not in header:
                # Near-misses only, never the whole column list. src/memstara/mcp_servers/data.py hides the
                # outcome column from its error for a reason (an agent that learns the
                # name can use it as a feature); a console message is safer but the same
                # restraint keeps 1,393 names out of the terminal.
                near = [c for c in header if y_column.upper() in c.upper()][:5]
                hint = f" Did you mean: {', '.join(near)}?" if near else ""
                problems.append(
                    f"--y-column '{y_column}' is not a column in the dataset."
                    f"{hint} ({len(header)} columns in {Path(dataset).name})"
                )

    # Fresh registered inputs and legacy CSV runs share the same semantic-index
    # lifecycle. Repair derived artifacts BEFORE requiring their readiness.
    # Matcher preparation is conditional on a usable dataset and successful prerequisite checks.
    if prepare_matcher and use_data and not problems:
        from memstara.predictor_cache import ensure
        from memstara.pipeline.checkpoint import atomic_json

        # Publish setup progress while the matcher cache is being checked or built.
        def preparation_status(status, message):
            print(message, flush=True)
            if run_dir is not None:
                run_dir.mkdir(parents=True, exist_ok=True)
                progress_path = run_dir / "progress.json"
                try:
                    progress = json.loads(progress_path.read_text())
                    if not isinstance(progress, dict):
                        progress = {}
                except (OSError, ValueError):
                    progress = {}
                # Keep the other progress fields when replacing the preparation status.
                atomic_json(progress_path, {**progress, "preparation": {"status": status, "message": message}})

        preparation_status("running", "Preparing predictor search for the selected dataset.")
        try:
            # The receipt records what cache preparation actually did for the selected dataset.
            receipt = ensure()
        except Exception as exc:
            message = f"Predictor search preparation failed ({type(exc).__name__}): {exc}"
            preparation_status("failed", message)
            problems.append(message)
            return problems
        preparation_status("completed", f"Predictor search ready ({receipt['action']}).")

    # Discovery registers concepts first. The controller later matches them to columns.
    # Verify catalog and embedding metadata now so a stale index is caught before discovery.
    if use_data and dataset and Path(dataset).is_file():
        try:
            from memstara.matcher import config as matcher_config
            from memstara.matcher.catalog import load_catalog, verify_catalog
            from memstara.matcher.embedder import embeddings_stale
            from memstara.matcher.service import build_run_config, current_fingerprint

            matcher_run_config = build_run_config()
            # Compare the current dataset and matcher configuration with the saved catalog.
            fingerprint = current_fingerprint(matcher_run_config)
            stale_catalog = verify_catalog(matcher_config.CATALOG_JSON, fingerprint)
            if stale_catalog:
                problems.append("Predictor-mapping cache is not ready: " + stale_catalog)
            else:
                entries = load_catalog(matcher_config.CATALOG_JSON)
                # A valid catalog can still have outdated vectors. Check the texts in catalog order.
                stale_embeddings = embeddings_stale(
                    matcher_config.CATALOG_JSON,
                    match_texts=[entry.match_text for entry in entries],
                    cfg=matcher_run_config.embedding,
                )
                if stale_embeddings:
                    problems.append("Predictor-mapping embeddings are not ready: " + stale_embeddings)
        except Exception as e:  # noqa: BLE001 - fail before paid/model work
            problems.append(
                "Predictor-mapping cache preflight could not be completed: "
                f"{type(e).__name__}. Check MEMSTARA_DATASET_PATH and "
                "MEMSTARA_OUTCOME_COLUMN, then run `python -m memstara.preflight --quick`."
            )

    return problems


# For a worked input to setup_tools(), see
# test_ablation_never_hydrates_persisted_knowledge_servers in
# ../../../tests/test_board_ablation.py.
# This is the controller-side connection setup. To debug the body of an MCP tool, attach to its server process.
async def setup_tools() -> MCPServerRegistry:
    """Connect the five tool servers, including the board.

    This is where there come to be six programs. Each of the five lines below starts a
    separate program. They talk to each other by passing characters — not down anything
    like a phone line, just one side writing and the other reading.

    **Which is why attaching a debugger to this file will not stop inside them.** They
    are somebody else's program.
    """
    # Turns off the warning each child emits when running under a debugger:
    #
    #     Debugger warning: It seems that frozen modules are being used ...
    #
    # **It has to be set here.** debugpy checks the moment the child Python starts, so
    # turning it off inside the child's code is already too late. The parent has to put
    # it in beforehand, and it has to be on the allowlist in `src/memstara/config.py` to reach the
    # child at all.
    #
    # The warning itself is about the **inside** of the standard library and has nothing
    # to do with our code.
    os.environ.setdefault("PYDEVD_DISABLE_FILE_VALIDATION", "1")

    registry = MCPServerRegistry()  # the vessel holding the connected servers and their tools

    # The same five 02 starts, from the same table — memstara/servers.py. That the two
    # pipelines start an identical set is not a coincidence to be maintained by hand:
    # if 03's matcher went missing, its hypothesis agent would pick column names by eye
    # off `describe_dataset`, the two pipelines would choose columns by different means,
    # and their AUCs would stop being comparable without anything failing.
    #
    # `Server.command()` builds each command from `sys.executable` — the very Python
    # running this file — so the five machines come up in the same environment as
    # whatever started them.
    try:
        from memstara.evaluation import active_plan
        from memstara.pipeline.ablation import enabled

        if enabled(active_plan()):
            # Do not hydrate persisted servers: that would reconnect OKF too.
            from motoro.services.mcp_service import reconnect_server

            for name, command in launch_table():
                if name == "okf":
                    continue
                # Tool dispatch checks persisted registration IDs. Reconnect only
                # selected non-OKF entries through the public service API.
                server = await get_server_by_name(name)
                if server is None:
                    server = await register_server(name=name, transport="stdio", command=command, registry=registry)
                elif server.command != command:
                    server = await update_server(server.id, command=command, registry=registry)
                else:
                    server = await reconnect_server(server.id, registry=registry)
                entry = registry.servers.get(server.id) if server is not None else None
                if entry is None or entry.error:
                    raise RuntimeError(f"Ablation MCP startup failed: {name}")
            return registry
        # The normal path reconciles server definitions first, then connects them to this process's registry.
        for name, command in launch_table():
            existing = await get_server_by_name(name)  # already registered in core's DB?
            if existing is None:
                # A server never seen before — register it
                await register_server(name=name, transport="stdio", command=command, registry=registry)
            elif existing.command != command:
                # Already registered, but **the command that starts it has changed** (the
                # Python path moved, say). It gets updated. This one line is why changing
                # environments is followed automatically.
                await update_server(existing.id, command=command, registry=registry)

        # Actually connect to the registered servers and fetch their tool lists.
        failed = await hydrate_registry(registry=registry)
        if failed:
            # Say so if even one would not attach. It does not stop here — going as far as
            # the rest allow is better for finding out what is broken.
            print(f"!! MCP reconnect failed: {failed}", file=sys.stderr)
        return registry
    # Clean up partially connected servers if startup fails before the registry can be returned to run().
    except BaseException:
        # Cancellation during startup still owns partially opened tool sessions.
        try:
            await registry.disconnect_all()
        except Exception:
            pass  # Preserve the original startup/ownership failure.
        raise
# endregion


# Collects the agents called in this run, in the order they were called.
#
# Why a list and why not per trial — on the 02 path one trial passes through the four
# stages in turn, so it groups by `TodoRow.run_ids[stage]` (src/memstara/pipeline/core.py:184). The
# board path is different. **Which task a single `call_agent(data, ...)` picks up is
# decided by the board at that moment.** So it cannot be grouped by trial, and keeping
# the order they were called in is what matches the facts.
#
# The run_ids collected here are what the trace files are written from at the end of the
# run. Those files hold exactly what the agent asked each tool and what came back — which
# a debugger cannot show. Without collecting them, the records stay in core's DB but
# **which run was which stage cannot be told.**
_CURRENT_LOOP: ContextVar[int | None] = ContextVar("memstara_loop", default=None)
_CURRENT_TRIAL_RANGE: ContextVar[tuple[int, int] | None] = ContextVar("memstara_trial_range", default=None)
_CALLS: list[dict[str, Any]] = []
_CURRENT_FLAVORS: ContextVar[dict | None] = ContextVar("memstara_flavors", default=None)


_EXECUTION_GATE = None


# region Motoro worker calls and execution records
async def call_agent(*args, **kwargs):
    from memstara.pipeline.repair_state import attempt_context
    # A repair call carries the failed attempt alongside the original task input.
    if attempt := attempt_context.get():
        if len(args) > 1:
            args = (args[0], json.dumps({"task_input": args[1], "repair_attempt": attempt}), *args[2:])
        else:
            kwargs["prompt"] = json.dumps({"task_input": kwargs.get("prompt", ""), "repair_attempt": attempt})
    try:
        # The gate, when present, controls when this process may start the Motoro call.
        if _EXECUTION_GATE is None:
            return await _call_agent_uncontrolled(*args, **kwargs)
        return await _EXECUTION_GATE.call(_call_agent_uncontrolled, *args, **kwargs)
    except (PipelineExecutionFailure, RunOwnershipLost):
        raise
    except Exception as exc:
        from memstara.pipeline.failures import stop_execution

        stop_execution(_TRACE_DIR.parent if _TRACE_DIR else None, kwargs.get("stage", ""), _CURRENT_LOOP.get(), exc)


# For a worked input to _call_agent_uncontrolled(), see
# test_frozen_ml_prompt_gets_task_binding_on_resume in ../../../tests/test_ml_task_inputs.py.
async def _call_agent_uncontrolled(
    agent_id,
    prompt: str,
    *,
    tools,
    registry,
    temperature: float | None = None,
    stage: str = "",
) -> tuple[str, dict[str, Any]]:
    """Run one agent once; stop the execution if the agent fails.

    Call one person, set them to work, and take back what they said.

    **This is the only place in this file that calls a model.** It is the only place
    that costs money and time. Everything else is looking at the board or writing files,
    which is free.

    Args:
        stage: the label used in the trace file's name ("hypothesis" · "data" ·
            "report" …). Left empty, only the sequence number is used.

    Returns:
        ``(text, entry)``. `entry` is this call's own row in `_CALLS`, handed back rather
        than looked up. A caller that wants the record of the call it just made used to
        read `_CALLS[-1]`, which is only the right row while exactly one call is in
        flight — with two, the other one's append moves it. Returning it removes the
        assumption instead of documenting it.
    """
    from memstara.pipeline.failures import ensure_not_failed, stop_execution

    ensure_not_failed(_TRACE_DIR.parent if _TRACE_DIR else None)
    require_ownership()
    from memstara.evaluation import active_plan
    from memstara.pipeline.call_policy import prepare_call
    from memstara.pipeline.hybrid import BASE_CALL
    from memstara.pipeline.ablation import enabled

    # Inspect prepared here to see the stage-specific input and the tool list handed to Motoro.
    prepared = prepare_call(stage, prompt, tools, active_plan(), _CURRENT_LOOP.get())
    plan, prompt, tools = prepared.plan, prepared.prompt, prepared.tools
    isolate_question_inputs, semantic_review = prepared.isolated_question_inputs, prepared.semantic_review

    from memstara.stage_models import call_overrides

    overrides = call_overrides((plan or {}).get("stage_models"), stage, temperature)

    # core creates a "run" first and executes it afterwards. Being split in two is what
    # leaves the record in the DB, so it can be retraced later with src/memstara/trace/run.py.
    run = await create_run(agent_id=agent_id, user_input=prompt, model_config_overrides=overrides)

    # Written down **before** executing. The run_id has to survive even if it dies
    # mid-execution — a run that died is exactly the one worth retracing.
    #
    # Bound to a local, and every line below writes through that local rather than
    # through `_CALLS[-1]`. The two are the same row only while this is the only call in
    # flight. The moment a second call runs alongside, its append moves the end of the
    # list, and this call's status, error and trace file all land on the other one's row
    # — a mis-labelled trace being the worst of the three, because it looks like evidence.
    entry: dict[str, Any] = {
        "run_tag": (plan or {}).get("run_tag"),
        "seq": len(_CALLS),
        "loop": _CURRENT_LOOP.get(),
        "stage": stage or "?",
        "run_id": str(run.id),
        "prompt": prompt,
        "status": "started",
        "agent_id": str(agent_id),
        "started_at": time.time(),
        "allowed_tools": sorted({t[k] for t in tools for k in ("tool_name", "name") if t.get(k)}),
        "knowledge_condition": "no_okf" if enabled(plan) else "okf",
        "instruction_layers": list(prepared.instruction_layers),
    }
    # Associate this specific call with the combination, repetition and agent selected for the wave.
    flavors = _CURRENT_FLAVORS.get()
    if flavors:
        entry["generation_skill"] = next((a for a in flavors["agents"] if a.get("stage") == "hypothesis"), None)
        entry["combination"] = flavors["combination"]
        entry["repetition"] = flavors["repetition"]
        entry["skill"] = next((a for a in flavors["agents"] if a.get("agent_id") == str(agent_id)), None)
        if isolate_question_inputs and entry["generation_skill"]:
            entry["skill"] = {**entry["generation_skill"], "agent_id": str(agent_id), "phase": "isolated_question"}
    if isolate_question_inputs:
        entry["question_input_policy"] = plan["question_input_policy"]
        entry["dataset_access"] = "none"
    if semantic_review:
        from memstara.pipeline.archived_concept_assessment import frozen_layout
        layout = frozen_layout(plan)
        if layout:
            entry[layout.policy_key] = layout.version
        entry["skill"] = {"id": "concept-evidence-review", "title": "Concept evidence review",
                          "agent_id": str(agent_id), "phase": "semantic_review"}
    if flavors:
        if BASE_CALL.get():
            from memstara.pipeline.hybrid import SKILL as hybrid_skill

            entry["skill"] = {
                "id": hybrid_skill,
                "stage": "hypothesis",
                "phase": "baseline",
                "source_skill": "hiv-no-knowledge",
                "agent_id": str(agent_id),
            }
    if BASE_CALL.get():
        entry["hybrid_phase"] = "isolated_baseline"
    _CALLS.append(entry)
    write_execution_manifest(entry)

    # Motoro runs the selected agent with its allowed tools. One call can contain
    # several model turns. The run ID links those turns to this stage in the trace.
    from memstara.pipeline.diagnostics import call_context, call_loop

    context_token = call_context.set((str(_TRACE_DIR.parent), str(run.id), stage)) if _TRACE_DIR else None
    loop_token = call_loop.set(_CURRENT_LOOP.get())
    try:
        from memstara.pipeline.pause_runtime import active_timeout

        async with active_timeout(
            (plan or {}).get("runtime_timeouts", {}).get("agent_timeout_seconds", 600),
            _TRACE_DIR.parent if _TRACE_DIR else None,
        ):
            from memstara.pipeline.llm import PipelineLLMService

            # This is the Motoro runner path for a board worker. For individual model turns
            # during hypothesis exploration, see exploration_session.model_turn().
            result = await execute_run(
                run_id=run.id,
                registry=registry,
                available_tools=tools,
                llm_service=PipelineLLMService(principal_id=run.owner_id),
            )
    except BaseException as exc:
        entry["status"] = "cancelled" if isinstance(exc, asyncio.CancelledError) else "failed"
        entry["error"] = type(exc).__name__
        write_execution_manifest(entry)
        if isinstance(exc, Exception) and not isinstance(exc, RunOwnershipLost):
            stop_execution(_TRACE_DIR.parent if _TRACE_DIR else None, stage, _CURRENT_LOOP.get(), exc)
        raise
    finally:
        # Restore the caller's context even on cancellation so later traces keep their own loop identity.
        call_loop.reset(loop_token)
        if context_token is not None:
            call_context.reset(context_token)
        entry["duration_seconds"] = time.time() - entry["started_at"]
        write_execution_manifest(entry)
    entry["status"] = getattr(result.status, "value", str(result.status))
    if result.error:
        entry["error"] = str(result.error)
    write_execution_manifest(entry)
    # Latch immediately, before trace reads or another worker can start a new request.
    # A returned Motoro run still has a status and an error field. Check both before treating its output as complete.
    if result.error or result.status != "completed":
        stop_execution(
            _TRACE_DIR.parent if _TRACE_DIR else None, stage, _CURRENT_LOOP.get(), result.error or result.status
        )

    # The trace file for **this one call** is written the moment the run finishes.
    #
    # Why write it here — writing them all at the end is useless while debugging,
    # because the file does not exist until the whole run is over. Written here, the
    # instant you stop at a breakpoint on the line after `await call_agent(...)` you can
    # open `trace/00_hypothesis0.txt` and read what just happened — which tool was
    # called with which arguments and what came back.
    post_started = time.monotonic()
    await _trace_one(entry)
    trace_finished = time.monotonic()
    from memstara.experiment_registry import sync_after_agent as sync_registry

    if _TRACE_DIR:
        await sync_registry(_TRACE_DIR.parent, call=entry)
    mirror_finished = time.monotonic()

    # Spell out on screen what that person actually did. The untruncated version is in
    # the file under trace/.
    #
    # Everything this prints happens after its two awaits above, with no await in
    # between, so one call's block reaches the screen in a single slice. Two calls
    # running together interleave block by block, never line by line.
    from memstara.pipeline.reporting import show_console_summary

    await show_console_summary(show_what_agent_did, entry, _TRACE_DIR)
    if _TRACE_DIR:
        from memstara.execution_journal import save_call
        from memstara.experiment_registry import record_metrics

        save_call(_TRACE_DIR.parent, entry)
        # Time trace export and registry synchronization separately from the agent call.
        record_metrics(
            _TRACE_DIR.parent,
            {
                "operation": "agent_postprocessing",
                "agent_run_id": entry["run_id"],
                "loop": entry.get("loop"),
                "trace_seconds": trace_finished - post_started,
                "mirror_seconds": mirror_finished - trace_finished,
                "console_seconds": time.monotonic() - mirror_finished,
            },
        )

    from memstara.pipeline.call_policy import response_text
    # Return two values to the caller: the stage output as text and the record used for audit and
    # recovery.
    return response_text(result.output, stage), entry


def write_execution_manifest(call=None) -> None:
    """Publish call identities and states atomically for the run-scoped viewer."""
    if _TRACE_DIR is None:
        return
    root = _TRACE_DIR.parent
    if call is not None:
        from memstara.pipeline.generation_audit import record as record_generation

        record_generation(root, call, call.get("run_tag"))
    temporary = root / "execution.json.tmp"
    temporary.write_text(
        json.dumps(
            {
                "calls": [
                    {
                        k: c.get(k)
                        for k in (
                            "stage",
                            "run_id",
                            "status",
                            "started_at",
                            "duration_seconds",
                            "error",
                            "loop",
                            "seq",
                            "skill",
                            "combination",
                            "repetition",
                            "step_evidence",
                            "trace_status",
                            "generation_audit",
                            "generation_skill",
                            "instruction_layers",
                        )
                    }
                    for c in _CALLS
                ]
            }
        ),
        encoding="utf-8",
    )
    # Publish the completed manifest with a rename so a concurrent reader sees a whole JSON document.
    temporary.replace(root / "execution.json")
    from memstara.execution_journal import save_call
    from memstara.artifact_changes import changed

    changed(root / "execution.json")
    if call is not None:
        save_call(root, call)
# endregion


# For a worked input to settle_finished_workers(), see
# test_finished_data_worker_without_submission_requeues_not_fabricates in
# ../../../tests/test_board_read_recovery.py.
# region Worker recovery | Reconcile unfinished board tasks
async def settle_finished_workers(
    registry: MCPServerRegistry,
    run_tag: str,
    finished_workers: set[str] | None = None,
    interpretation_outputs: dict[str, tuple] | None = None,
) -> None:
    """Reconcile only returned workers; other pipeline paths may still be running."""
    # Read the board again after the worker returns. Its last tool call may already have advanced the task.
    refreshed = await board_state(registry, run_tag, state_only=True)
    for task in refreshed.get("tasks", []):
        # Restrict reconciliation to workers that just finished; other workers may still be
        # processing their rows.
        if finished_workers is not None and task.get("claimed_by") not in finished_workers:
            continue
        if task["status"] == "in_progress" and task["task_type"] == "interpret":
            from memstara.evaluation import active_plan

            if (active_plan() or {}).get("recovery_policy"):
                from memstara.pipeline.recovery import complete_interpretation

                worker = task.get("claimed_by", "")
                output = (interpretation_outputs or {}).get(worker)
                owned = [
                    t
                    for t in refreshed.get("tasks", [])
                    if t.get("claimed_by") == worker and t.get("status") == "in_progress"
                ]
                # Attach a returned narrative only when it is complete and there is exactly one
                # possible task for this worker.
                if (
                    output
                    and len(owned) == 1
                    and output[1].get("status") == "completed"
                    and complete_interpretation(output[0])
                ):
                    saved = await call_board_tool(
                        registry,
                        "submit_result",
                        {"task_id": task["task_id"], "worker": worker, "interpretation": output[0]},
                    )
                    # A successful submission commits the returned interpretation. Skip the retry path for this task.
                    if saved.get("ok"):
                        note(f"Controller saved the returned interpretation for task {task['task_id']}.")
                        # Record which agent run produced the narrative the controller submitted on
                        # its behalf.
                        if _TRACE_DIR:
                            with (_TRACE_DIR.parent / "controller_handoffs.jsonl").open("a") as audit:
                                audit.write(
                                    json.dumps(
                                        {
                                            "task_id": task["task_id"],
                                            "worker": worker,
                                            "agent_run_id": output[1].get("run_id"),
                                            "source": "completed_agent_response",
                                        }
                                    )
                                    + "\n"
                                )
                        continue
                    if saved.get("error"):
                        raise RuntimeError("Returned interpretation could not be committed safely")
                # If there is no usable final submission, ask the board whether the saved ML result supports recovery.
                recovered = await call_board_tool(
                    registry,
                    "recover_interpretation",
                    {"task_id": task["task_id"], "worker": task.get("claimed_by", "")},
                )
                if recovered.get("error"):
                    raise RuntimeError("Could not safely recover the unfinished interpretation")
                if recovered.get("ok"):
                    note(f"Interpretation task {task['task_id']} will retry once using the saved ML result.")
                    continue
        # For a finished Data worker, try the saved-data recovery path before finalizing the unfinished task.
        if finished_workers is not None and task["status"] == "in_progress" and task["task_type"] == "data":
            recovered = await call_board_tool(
                registry, "recover_data_handoff", {"task_id": task["task_id"], "worker": task.get("claimed_by", "")}
            )
            if recovered.get("error"):
                raise RuntimeError("Could not safely recover the unfinished data handoff")
            if recovered.get("ok"):
                note(f"Data task {task['task_id']} returned without submission; retrying the handoff.")
                continue
        # A Data or Interpretation task still claimed here has exhausted the recovery branches above.
        # Record the missing handoff.
        if task["status"] == "in_progress" and task["task_type"] in ("data", "interpret"):
            finalized = await call_board_tool(
                registry,
                "submit_result",
                {
                    "task_id": task["task_id"],
                    "worker": task.get("claimed_by", ""),
                    "error": "Worker finished without handing off a valid stage result. "
                    "Review the trace before retrying this trial.",
                    "execution_failed": True,
                },
            )
        # An ML call may exit after training. Let the board check the recorded result before deciding its task status.
        if task["task_type"] == "ml" and task["status"] == "in_progress":
            finalized = await call_board_tool(
                registry, "submit_result", {"task_id": task["task_id"], "worker": task.get("claimed_by", "")}
            )
            # If the board cannot finalize from the measured ML result, submit an explicit failed
            # outcome for this claim.
            if finalized.get("error"):
                finalized = await call_board_tool(
                    registry,
                    "submit_result",
                    {
                        "task_id": task["task_id"],
                        "worker": task.get("claimed_by", ""),
                        "error": "ML worker ended without a valid measured evaluation. "
                        "Review the tool trace and rerun this trial.",
                        "execution_failed": True,
                    },
                )
            if finalized.get("status") == "failed":
                note(f"ML task {task['task_id']} failed: {finalized.get('reason', 'evaluation failed')}")
        if task["status"] == "in_progress" and task["task_type"] in ("data", "ml", "interpret"):
            # An unacknowledged finalization leaves ownership uncertain. Stop before dispatching
            # another worker.
            if finalized.get("error") or not finalized.get("ok"):
                raise RuntimeError("Could not reconcile a finished worker with its task state")
# endregion


# For a worked input to call_report(), see test_report_dispatch_and_saved_status in
# ../../../tests/test_specialist_explanation.py.
# region Explanation | Generate and save reports
async def call_report(*args, **kwargs) -> tuple[str, dict[str, Any]]:
    """Run a scoped specialist when frozen; preserve historical report behavior."""
    from memstara.evaluation import active_plan
    from memstara.specialist_explanation import execute

    plan = active_plan() or {}
    # The saved policy selects the reporting path: scoped reports, the default call, or specialist explanation.
    if not plan.get("specialist_explanation_policy"):
        if plan.get("run_tag") and _TRACE_DIR is not None:
            from memstara.report_inputs import execute as execute_scoped_report

            return await execute_scoped_report(
                plan, _CURRENT_LOOP.get(), _TRACE_DIR.parent, args, kwargs, _call_report_default, call_board_tool
            )
        return await _call_report_default(*args, **kwargs)
    run_dir = _TRACE_DIR.parent if _TRACE_DIR else None
    text, entry = await execute(plan, _CURRENT_LOOP.get(), run_dir, args, kwargs, _call_report_default, call_board_tool)
    if entry.get("status") != "completed":
        if run_dir:
            save_report(run_dir, text, entry)
        from memstara.pipeline.failures import stop_execution

        stop_execution(
            run_dir,
            "report" if _CURRENT_LOOP.get() is not None else "report_assembly",
            _CURRENT_LOOP.get(),
            RuntimeError(entry.get("error", "Specialist Explanation failed")),
            **(
                {
                    "code": "final_report_assembly_failed",
                    "message": "Final report assembly failed. Completed analyses are retained. "
                    "Rebuild only the report; "
                    "do not rerun completed combinations.",
                }
                if _CURRENT_LOOP.get() is None
                else {}
            ),
        )
    return text, entry


# For a worked input to _call_report_default(), see
# test_report_revision_uses_frozen_target_without_replaying_tools in
# ../../../tests/test_report_completion.py.
async def _call_report_default(*args, **kwargs) -> tuple[str, dict[str, Any]]:
    """Retry the read-only reporting stage once; never replay data/ML writes."""
    from memstara.evaluation import active_plan
    from memstara.explanation_length import refine

    words = (active_plan() or {}).get("explanation_words")
    if words is not None:
        args = (args[0], json.dumps({"target_words": words, "report_input": args[1]}), *args[2:])
    for attempt in range(2):
        try:
            text, entry = await call_agent(*args, **kwargs)
        except PipelineExecutionFailure:
            raise
        except Exception as exc:
            text, entry = "", {"status": "failed", "error": type(exc).__name__}
        # A completed call needs nonempty text before length refinement can produce the report.
        if entry.get("status") == "completed" and text.strip():

            # A length revision receives the draft and assessment; the revision call below has an empty tool list.
            async def revise(previous, assessment):
                prompt = json.dumps({
                    "report_input": args[1],
                    "length_assessment": assessment,
                    "previous_narrative": previous,
                })
                return await call_agent(args[0], prompt, **{**kwargs, "tools": []})

            return await refine(text, entry, words, revise)
        if attempt == 0:
            note("Report did not complete; retrying the read-only report once using saved results.")
    return text, entry


def save_report(run_dir: Path, text: str, entry: dict[str, Any]) -> bool:
    """An empty or failed agent response must never become a successful report."""
    # Keep the status record even for a failed report. Only publish report.md when usable text exists.
    complete = entry.get("status") == "completed" and bool(text.strip())
    status = {
        "status": "completed" if complete else "failed",
        "agent_run_id": entry.get("run_id"),
        "error": None if complete else entry.get("error", "Explanation agent returned no report text"),
    }
    if entry.get("specialist_explanation"):
        status["specialist_explanation"] = entry["specialist_explanation"]
    if entry.get("explanation_length"):
        status["explanation_length"] = entry["explanation_length"]
    (run_dir / "report_status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    if complete:
        temporary = run_dir / "report.md.tmp"
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(run_dir / "report.md")
    return complete
# endregion


# The folder the trace files go to. run() sets it when it starts.
#
# Why it is global — `call_agent` does not know the run directory. Passed as an
# argument, all four call sites would have to carry it around, and that is baggage
# unrelated to what this file is trying to do.
_TRACE_DIR: Path | None = None


# region Diagnostics | Export agent calls, tool steps and execution factors
def _short(value: Any, width: int = 88) -> str:
    """Shorten one value to a single line. Line breaks are laid flat into spaces."""
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= width else s[:width] + " …"


async def show_what_agent_did(call: dict[str, Any]) -> None:
    """Spell out on screen **what the person just called actually did.**

    Why this is needed — if the screen says only "called the reporter", which tool that
    person called with which values and what they got back is invisible. All of it
    happens inside core, and a debugger does not show it either (core was left as a
    black box on purpose).

    It reads what core left in `run_steps` and shortens it into something readable. The
    **untruncated version** of the same content is written separately to
    `trace/NN_stage.txt` — this one is for skimming.

    One person's turn looks like this:

        sense    the instruction received
        reason   thinking —— "here is what I will do"
        act      acting —— call a tool, or give the final answer
        reason   thinking again (having seen the tool's result)
        act      ...
    """
    from motoro.runner import get_run, get_run_steps

    try:
        rid = uuid.UUID(call["run_id"])
        # Use the Motoro run ID to retrieve the ordered steps behind this controller call.
        run = await get_run(rid)
        steps = await get_run_steps(rid)
    except Exception as e:  # noqa: BLE001 - showing it must not block the run
        note(f"(could not read what it did: {type(e).__name__})")
        return

    # Compare the names in Motoro's recorded calls with the actual tool list supplied to this
    # invocation.
    call["actual_tools"] = [item.get("tool", "") for step in steps for item in _flatten_calls(step.tool_call)]
    call["tool_policy_violations"] = sorted(set(call["actual_tools"]) - set(call.get("allowed_tools", [])))
    tokens = (getattr(run, "token_usage", None) or {}) if run else {}
    cost = float(getattr(run, "cost_estimate", 0) or 0) if run else 0.0
    print(
        f"   ┌─ what {call['stage']} did "
        f"({len(steps)} steps · tokens {tokens.get('prompt_tokens', 0)}/"
        f"{tokens.get('completion_tokens', 0)} · ${cost:.4f})"
    )

    for s in steps:
        phase = getattr(s.phase, "value", str(s.phase))
        # The field is called `output`. The DB column is `output_data` but the Python
        # side exposes it as `output` — go by the column name and it is an AttributeError.
        out = s.output or {}

        # The console shows the recorded reason-step text only when that field is present in the
        # returned step.
        if phase == "reason":
            # What it made up its mind to do.
            thought = out.get("thought") if isinstance(out, dict) else None
            if thought:
                print(f"   │  think   {_short(thought)}")

        elif phase == "act":
            # If a tool was actually called, show its arguments and result. This is the
            # important part.
            tc = s.tool_call
            # One action step can batch several tool calls. Print each tool's arguments and result
            # separately.
            for one in _flatten_calls(tc):
                server = one.get("server", "?")
                tool = one.get("tool", "?")
                args = one.get("arguments", {})
                result = one.get("result", "")
                print(f"   │  tool    {server}.{tool}({_short(args, 70)})")
                print(f"   │          → {_short(result, 86)}")
            # A turn that gave only a final answer, with no tool.
            # A final answer can appear in an action result even when that step has no tool call.
            if not _flatten_calls(tc) and isinstance(out, dict):
                for r in out.get("results") or []:
                    if r.get("action") == "final_answer":
                        print(f"   │  answer  {_short(r.get('result', ''), 86)}")

    # For the requests sent to the model, **only the count and size** go on screen. One
    # request runs to tens of thousands of characters, and printing the raw text here
    # would make the screen unusable — the raw text is in the trace file.
    n_req = call.get("llm_requests", 0)
    if n_req:
        print(f"   │  req     {n_req} LLM calls — what was sent is in trace/{call['seq']:02d}_{call['stage']}.llm.txt")
    print("   └─")


def _flatten_calls(tool_call: Any) -> list[dict[str, Any]]:
    """Flatten the **three shapes** `tool_call` can arrive in into one.

    core may call several tools in one turn, so the shape splits:

        None or JSON's null      no tool was called
        {"server":…, "tool":…}   one was called
        {"calls":[{…},{…}]}      several were called

    Fail to reconcile this and a turn that called them in a batch is invisible
    altogether, or, the other way, an empty one gets counted as a call.
    """
    if not tool_call or tool_call == "null":
        return []
    # Some stored steps contain JSON text while others already contain a decoded call object.
    if isinstance(tool_call, str):
        try:
            tool_call = json.loads(tool_call)
        except json.JSONDecodeError:
            return []
    if not isinstance(tool_call, dict):
        return []
    # Motoro can record either a batch of calls or one tool directly. Callers iterate a list in both
    # cases.
    if "calls" in tool_call:
        return [c for c in tool_call["calls"] if isinstance(c, dict)]
    return [tool_call] if tool_call.get("tool") else []


# For a worked input to _trace_one(), see
# test_missing_steps_are_visible_without_blocking_saved_results in
# ../../../tests/test_stage_payload_evidence.py.
async def _trace_one(call: dict[str, Any]) -> None:
    """Write the trace file for one run. A failure here does not stop the pipeline.

    What goes in the file: status · tokens · cost · the thinking and acting of each step
    · **the arguments and results of the tool calls.** The last one is the point — it
    happens inside motoro, so a breakpoint cannot show it.
    """
    if _TRACE_DIR is None:
        return

    # **What has already been written is not written again.**
    #
    # The net at the end (write_traces) sweeps every call once more, and writing again
    # then creates the file afresh and **the LLM requests disappear** — requests are
    # drained as they are taken, so the second time there are 0 of them. That is how it
    # was actually lost and then found.
    if call.get("traced"):
        return

    # The sequence number distinguishes repeated calls to the same stage in this execution.
    stem = f"{call['seq']:02d}_{call['stage']}"
    path = _TRACE_DIR / f"{stem}.txt"
    llm_path = _TRACE_DIR / f"{stem}.llm.txt"
    try:
        from motoro.runner import get_run, get_run_steps
        from memstara.pipeline.request_evidence import write_private

        identifier = uuid.UUID(call["run_id"])
        # The trace associates the controller call with Motoro's persisted run and individual steps.
        run = await get_run(identifier)
        steps = await get_run_steps(identifier)
        if run is None or not steps:
            raise ValueError("Agent step evidence unavailable")
        # Use the Motoro run UUID for the private step file. The manifest stores its relative path
        # and verification metadata.
        relative = f"trace/{identifier}.steps.json"
        call["step_evidence"] = {
            "path": relative,
            **write_private(
                _TRACE_DIR.parent / relative,
                {
                    "schema_version": 1,
                    "run_id": str(identifier),
                    "stage": call["stage"],
                    "loop": call.get("loop"),
                    "input": call.get("prompt"),
                    "allowed_tools": call.get("allowed_tools", []),
                    "run": run,
                    "steps": steps,
                },
            ),
        }
        with path.open("w", encoding="utf-8") as fh:
            # readable=True — it is printed for a person to read. Nothing is truncated.
            # The only thing left out is **what another line already said** (see the
            # explanation of memstara.trace.run.render).
            await render(call["stage"], uuid.UUID(call["run_id"]), full=True, summary=False, stream=fh, readable=True)

        # The requests that were **sent to the model.** core does not store these, so
        # they are intercepted from litellm's log (see logging_setup). Draining empties
        # as it takes, so only what that agent called goes in — it does not get mixed up
        # with the next person's.
        #
        # **Why a file off to the side** — every call carries the whole conversation so
        # far all over again. Call it 6 times and the same content is stacked six deep
        # (261KB, measured). Appended to the trace file above, the body you actually
        # came to read would be buried underneath it.
        # Read the request bodies buffered for this Motoro run ID; concurrent calls have separate buffers.
        requests = drain_llm_requests(call["run_id"])
        call["llm_requests"] = len(requests)
        if requests:
            with llm_path.open("w", encoding="utf-8") as lf:
                print("=" * 100, file=lf)
                print(f"{len(requests)} requests {call['stage']} sent to the model", file=lf)
                print("the later ones carry the earlier conversation again — the last is the biggest.", file=lf)
                print("=" * 100, file=lf)
                for i, body in enumerate(requests, 1):
                    print(f"\n[{i}/{len(requests)}] " + "-" * 88, file=lf)
                    print(body, file=lf)
        # Set the export flag after writing the trace so a later pass can skip this call.
        call["traced"] = True
        call["trace_status"] = "exported"
    except Exception as e:  # noqa: BLE001 - a failure to record must not wreck the run
        # Keep the export outcome on the call record so a missing trace can be distinguished from an
        # unexecuted stage.
        call["trace_status"] = "unavailable"
        print(f"  trace failed {call['seq']:02d} {call['stage']}: {type(e).__name__}", file=sys.stderr)
    finally:
        try:
            from memstara.artifact_changes import changed

            changed(path)
            changed(llm_path)
            write_execution_manifest(call)
        except (OSError, TypeError, ValueError):
            print("Trace manifest write failed; audit evidence is incomplete", file=sys.stderr)


# For a worked input to write_traces(), see
# test_execution_factors_use_provisioned_combination_agents in
# ../../../tests/test_combinations.py.
async def write_traces(run_dir: Path) -> int:
    """The net that sweeps once more at the end. Returns how many were written.

    Normally `_trace_one` has already written each call as it happened, and what is
    already written is **skipped.** The reason this is kept is the **died halfway**
    case — if an exception is raised mid-run or Ctrl-C comes in, the last one may not
    have reached `_trace_one`.

    Without the skip, the file is written afresh and the LLM requests disappear (see
    the comment above).

    Why `memstara.trace.run.dump_all` is not used — that function assumes the per-trial
    `run_ids` shape of `todo_rows.json` (src/memstara/trace/run.py:162). The board path is not that
    shape, so `render()`, one layer below, is called directly.
    """
    # Exploration can produce factor records even when no board-worker calls were recorded.
    if not _CALLS:
        await write_factors(run_dir, [])
        return 0

    out_dir = run_dir / "trace"
    out_dir.mkdir(parents=True, exist_ok=True)

    # The list itself is left behind too. It is what src/memstara/trace/board.py, or a person
    # retracing by hand, reads later.
    (run_dir / "runs.json").write_text(json.dumps(_CALLS, ensure_ascii=False, indent=2), encoding="utf-8")

    from memstara.pipeline.checkpoint import atomic_json

    atomic_json(run_dir / "calls_checkpoint.json", _CALLS)

    # Finish any pending per-call exports before writing the aggregate factor summary.
    for call in _CALLS:
        await _trace_one(call)
    await write_factors(run_dir, _CALLS)
    return len(_CALLS)


async def write_factors(run_dir: Path, calls: list) -> None:
    from memstara.experiment_registry import identity
    from memstara.pipeline.checkpoint import atomic_json

    config_path = run_dir / "config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    explorations = []
    # Matcher-based exploration has its own DB records. Include these when assembling the experiment's role inventory.
    if config.get("hypothesis_policy", {}).get("mode") == "matcher_no_feedback":
        experiment, combination, _ = identity(config, run_dir)
        conn = await asyncpg.connect(dsn())
        try:
            # Scope persisted explorations by execution identity so another pipeline's model turns do
            # not enter the counts.
            explorations = [dict(row) for row in await conn.fetch(
                """SELECT exploration_id, pipeline_number, replicate, model_turns,
                          exploration_finished, stop_reason, technical_error, data_task_id
                   FROM memstara_hypothesis_explorations
                   WHERE experiment_id=$1 AND combination_id=$2 AND run_tag=$3
                   ORDER BY pipeline_number, replicate""",
                experiment, combination, config["run_tag"],
            )]
        finally:
            await conn.close()
    if not calls and not explorations:
        return
    roster_path = run_dir / "prompts.json"
    roster = json.loads(roster_path.read_text()) if roster_path.exists() else {}
    # Combination agents are provisioned per combination; the initial roster is
    # only a template and must not falsely report that those agents never ran.
    manifests = sorted(run_dir.glob("loop_*_flavors.json"))
    hypothesis_ids = {}
    # For scheduled combinations, rebuild the roster from the skills and agent IDs used in each loop.
    if manifests:
        roster = {}
        for path in manifests:
            manifest = json.loads(path.read_text())
            for agent in manifest["agents"]:
                if agent["stage"] == "hypothesis" and explorations:
                    hypothesis_ids[manifest["combination"], manifest["repetition"]] = agent["agent_id"]
                roster[agent["agent_id"]] = {
                    "stage": agent["stage"],
                    "agent_id": agent["agent_id"],
                    "playbook": agent["id"],
                    "skill_hash": agent["hash"],
                }
    # Link each exploration to the hypothesis agent assigned to that pipeline and repetition.
    for row in explorations:
        row["agent_id"] = (hypothesis_ids[row["pipeline_number"], row["replicate"]]
                           if manifests else roster["hypothesis"]["agent_id"])
    factors = []
    for key, agent in roster.items():
        # Underscore-prefixed roster entries contain run metadata; only agent entries contribute
        # factors.
        if key.startswith("_"):
            continue
        actual = [c for c in calls if c.get("agent_id") == agent.get("agent_id")]
        # Count exploration sessions with model turns alongside ordinary Motoro worker invocations.
        attempted = [e for e in explorations if e["agent_id"] == agent.get("agent_id") and e["model_turns"]]
        count = len(actual) + len(attempted)
        factors.append(
            {
                "agent": agent.get("stage", key),
                "agent_id": agent.get("agent_id"),
                "enabled": True,
                "skill": agent.get("playbook"),
                "called": bool(count),
                **({"execution": manual_split.POLICY} if agent.get("stage", key) == "data"
                   and config.get("data_execution_policy") == manual_split.POLICY else {}),
                "calls": count,
                "investigated": bool(attempted) or any(c.get("stage", "").startswith("hypothesis") for c in actual),
                "completed": sum(c.get("status") == "completed" for c in actual) + sum(
                    bool(e["data_task_id"] or e["stop_reason"] in {"no_features", "no_features_selected"}) for e in attempted
                ),
                **({"exploration_model_turns": sum(e["model_turns"] for e in attempted)} if attempted else {}),
            }
        )
    atomic_json(run_dir / "factors.json", {"agents": factors, "calls": calls, "explorations": explorations})
    print("Execution factors: " + json.dumps(factors))
# endregion


# region Blackboard | Read task state and call board tools
def board_tool_text(raw) -> str:
    """Validate transport evidence without exposing the provider's error content."""
    # For tuple responses the first element is the error flag and the second is the payload.
    if isinstance(raw, tuple):
        if len(raw) != 2 or raw[0] is not False:
            raise RuntimeError("Blackboard tool failed or returned an invalid response envelope")
        raw = raw[1]
    if not isinstance(raw, str) or not raw.strip():
        raise RuntimeError("Blackboard tool returned no response text")
    return raw


# For a worked input to board_state(), see test_driver_compact_poll_requests_only_scheduling_state
# in ../../../tests/test_board_read_recovery.py.
async def board_state(registry: MCPServerRegistry, run_tag: str, *, state_only=False) -> dict:
    """What is on the board right now, straight from the tool the agents use.

    The database is not searched directly; the board is read through **the same window
    the people use.** That way the board on my screen cannot drift out of step with the
    board they see.
    """
    server = await get_server_by_name("memstara-blackboard")
    if server is None:
        raise RuntimeError("Blackboard server is not registered")
    from motoro.services.mcp_service import call_server_tool

    from memstara.pipeline.board_reads import verified_read, BoardReadError

    query = {"run_tag": run_tag, **({"state_only": True} if state_only else {})}
    # Compact scheduler reads can be restricted to this wave; full board reads omit the range.
    bounds = _CURRENT_TRIAL_RANGE.get() if state_only else None
    if bounds is not None:
        query.update(trial_start=bounds[0], trial_end=bounds[1])

    async def read_once():
        async with asyncio.timeout(30):
            raw = await call_server_tool(server.id, "read_board", query, registry=registry)
        return decode_board_state(board_tool_text(raw))

    directory = _TRACE_DIR.parent if _TRACE_DIR else None
    try:
        # The scheduler relies on this verified read to distinguish an empty queue from an unavailable board.
        return await verified_read(
            read_once,
            directory=directory,
            operation={
                "server": "memstara-blackboard",
                "tool": "read_board",
                "run_tag": run_tag,
                "loop": _CURRENT_LOOP.get(),
                "state_only": state_only,
                "timeout_seconds": 30,
                "trial_start": query.get("trial_start"),
                "trial_end": query.get("trial_end"),
            },
        )
    except BoardReadError as exc:
        from memstara.pipeline.failures import stop_execution

        stop_execution(
            directory,
            "board",
            _CURRENT_LOOP.get(),
            exc,
            code="board_read_unavailable",
            message=f"Execution state could not be read ({exc.code}). Saved results are retained; "
            "see board_read_events.jsonl for recovery attempts.",
        )


def decode_board_state(text: str) -> dict:
    """An unavailable board is never evidence that all work is finished."""
    try:
        state = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError("Blackboard returned invalid JSON; pipeline cannot establish task state") from exc
    if isinstance(state, dict) and "error" in state:
        from memstara.pipeline.board_reads import response_error

        raise response_error(state)
    # Both fields come from the same board read. Reject malformed state before the scheduler counts
    # ready work.
    if not isinstance(state, dict) or not isinstance(state.get("tasks"), list) or type(state.get("count")) is not int:
        raise RuntimeError("Blackboard read failed or returned an invalid task collection")
    # A count mismatch makes the task list unsuitable for deciding that a wave has finished.
    if state["count"] != len(state["tasks"]):
        raise RuntimeError("Blackboard task count is inconsistent")
    return state


#: Matcher tools whose calls are worth keeping. Both live on the semantic-matcher
#: server; nothing else it exposes produces candidate lists.
_MATCHER_TOOLS = ("match_concepts", "match_concept")


def _matcher_call_failed(result: Any) -> bool:
    """Did this matcher call actually answer, or did it come back an error?"""
    if isinstance(result, dict):
        return "error" in result
    # A tool refusal can be returned as text, even when the transport itself succeeded.
    if isinstance(result, str):
        # Core refuses a tool outside the run's allowed set with a plain sentence,
        # not JSON — so it survives the parse above untouched and has to be read here.
        text = result.strip()
        return text.startswith("Not authorized") or "is not in this run's allowed tool set" in text
    return False


async def harvest_match_trace(registry: MCPServerRegistry, call: dict[str, Any]) -> tuple[int, int]:
    """Lift one agent run's matcher calls out of the trace and file them on the board.

    Preserve the complete tool calls on the board for historical and current runs.
    New selection-search runs also save CSV retrieval receipts and verified selected
    ranks during create_task; this trace contains the broader sequence of queries,
    candidates and unsuccessful submissions, not just the final selections.

    Why the driver does it rather than the agent or the matcher: the agent would
    have to hand-copy hundreds of candidate rows with nothing checking the copy,
    and the matcher would need board access it is deliberately built without. The
    trace already holds every call verbatim, so nobody has to be trusted.

    Both halves come out of the same run. The matcher calls are the ones worth
    keeping; the ``create_task`` calls in the same turn say which task they belong
    to, because the agent matched and then filed in one continuous turn.

    **Only calls that answered are filed.** `match_trace` is a record of candidates
    the matcher actually returned, never a count of attempts — a refused call proves
    nothing about the cohort and must not sit in the results table looking like it
    does. Refusals are counted and reported instead, because silently dropping them
    would make "the matcher was never called" and "every call was refused" look
    identical, and those need entirely different fixes.

    Args:
        registry: the live server registry, used to reach the board tool.
        call: one entry of `_CALLS` — the run whose trace is read.

    Returns:
        `(annotated, refused)` — how many tasks were annotated, and how many matcher
        calls came back an error and were left out. `(0, 0)` is normal for a stage that
        never matched, and also what a failure returns: a missing trace must not stop
        the pipeline, since the pipeline's actual work already succeeded by the time
        this runs.
    """
    from motoro.runner import get_run_steps
    from motoro.services.mcp_service import call_server_tool

    try:
        steps = await get_run_steps(uuid.UUID(call["run_id"]))
    except Exception as e:  # noqa: BLE001 - bookkeeping must not fail the run
        note(f"(could not read the matcher record: {type(e).__name__})")
        return 0, 0

    matcher_calls: list[dict[str, Any]] = []
    task_ids: list[int] = []
    refused = 0  # calls that came back an error and were left out

    # Walk the recorded tool calls to associate matcher activity with the tasks claimed during this invocation.
    for s in steps:
        for one in _flatten_calls(s.tool_call):
            tool = one.get("tool") or ""
            if tool in _MATCHER_TOOLS:
                # The result is a JSON string on the wire. Parse it so the board holds
                # a real object; a string of JSON inside JSONB is readable only by
                # parsing twice, and whoever reads it later will not know to.
                result = one.get("result") or ""
                try:
                    result = json.loads(result) if isinstance(result, str) else result
                except json.JSONDecodeError:
                    pass
                # Exclude refused calls from evidence attached to a task; return their count
                # separately.
                if _matcher_call_failed(result):
                    refused += 1
                    continue
                matcher_calls.append(
                    {
                        "tool": tool,
                        "arguments": one.get("arguments") or {},
                        "result": result,
                    }
                )
            elif tool == "create_task":
                # create_task answers {"task_id": N}. That is the only link between a
                # matcher call and the row it ended up justifying.
                try:
                    tid = json.loads(one.get("result") or "{}").get("task_id")
                except (json.JSONDecodeError, AttributeError):
                    tid = None
                if isinstance(tid, int):
                    task_ids.append(tid)

    # An attachment needs both a successful matcher call and a task ID returned by create_task.
    if not matcher_calls or not task_ids:
        return 0, refused

    server = await get_server_by_name("memstara-blackboard")
    written = 0
    if server is None:
        note("(could not attach matcher records: blackboard server is not registered)")
        return written, refused
    for tid in task_ids:
        try:
            await call_server_tool(
                server.id,
                "attach_match_trace",
                {"task_id": tid, "match_trace": json.dumps(matcher_calls, ensure_ascii=False)},
                registry=registry,
            )
            written += 1
        except Exception as e:  # noqa: BLE001 - same reason as above
            note(f"(could not attach the matcher record to task {tid}: {type(e).__name__})")
    return written, refused


# For a worked input to call_board_tool(), see
# test_driver_response_decode_failure_is_failed_not_completed in
# ../../../tests/test_board_read_recovery.py.
async def call_board_tool(registry: MCPServerRegistry, tool: str, args: dict[str, Any]) -> Any:
    """Call one board tool from the driver rather than through an agent.

    Bookkeeping the pipeline knows about and no agent does — that a wave has ended, that
    a trace is ready to file — has to be written by whoever knows it. These tools are
    kept out of BOARD_TOOLS so no agent can reach them.
    """
    from motoro.services.mcp_service import call_server_tool

    server = await get_server_by_name("memstara-blackboard")
    if server is None:
        raise RuntimeError("Blackboard server is not registered")
    from memstara.pipeline.board_reads import audit, exception_details

    directory = _TRACE_DIR.parent if _TRACE_DIR else None
    # Link this tool dispatch to its audit entries even if the reply cannot be decoded.
    correlation = str(uuid.uuid4())
    operation = {"server": "memstara-blackboard", "tool": tool, "loop": _CURRENT_LOOP.get(), "timeout_seconds": 30}
    operation.update(
        {key: args[key] for key in ("trial_start", "trial_end", "origin_wave", "feedback_before_trial") if key in args}
    )
    if tool in {"read_results", "read_questions", "read_board"}:
        # Retry only read-only operations. Never replay a claim or a submission.
        from memstara.pipeline.board_reads import verified_read, response_error, BoardReadError

        async def read_once():
            async with asyncio.timeout(30):
                raw = await call_server_tool(server.id, tool, args, registry=registry)
            text = board_tool_text(raw)
            try:
                response = json.loads(text)
            except json.JSONDecodeError as exc:
                raise RuntimeError("Blackboard tool returned invalid JSON") from exc
            if not isinstance(response, dict):
                raise BoardReadError("InvalidResponse")
            if response.get("error"):
                raise response_error(response)
            # Check the expected list for this tool before interpreting its rows as results, questions or tasks.
            collection = {"read_results": "results", "read_questions": "questions", "read_board": "tasks"}[tool]
            if not isinstance(response.get(collection), list):
                raise BoardReadError("InvalidCollection")
            audit(
                directory,
                1,
                "read_payload",
                operation=operation,
                correlation_id=correlation,
                response_bytes=len(text.encode("utf-8")),
                rows=len(response[collection]),
            )
            return response

        try:
            return await verified_read(read_once, directory=directory, attempts=3, operation=operation)
        except BoardReadError as exc:
            from memstara.pipeline.failures import stop_execution

            stop_execution(
                directory,
                "board",
                _CURRENT_LOOP.get(),
                exc,
                code="board_read_unavailable",
                message=f"Internal {tool} read failed ({exc.code}). Saved results are retained; "
                "see board_read_events.jsonl for scope and recovery attempts.",
            )
    began = time.monotonic()
    audit(directory, 1, "tool_started", operation=operation, correlation_id=correlation)
    try:
        # A state-changing tool gets one dispatch here. Repeating it after an ambiguous reply could repeat the operation.
        async with asyncio.timeout(30):
            raw = await call_server_tool(server.id, tool, args, registry=registry)
        text = board_tool_text(raw)
        try:
            response = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Blackboard tool returned invalid JSON") from exc
        if not isinstance(response, dict):
            raise RuntimeError("Blackboard tool response must be a JSON object")
    except Exception as exc:
        audit(
            directory,
            1,
            "tool_failed",
            type(exc).__name__,
            operation=operation,
            correlation_id=correlation,
            elapsed_seconds=time.monotonic() - began,
            exception=exception_details(exc),
        )
        raise
    audit(
        directory,
        1,
        "tool_completed",
        operation=operation,
        correlation_id=correlation,
        elapsed_seconds=time.monotonic() - began,
    )
    return response
# endregion


# For a worked input to questions_for_wave(), see test_question_failure_cancels_other_writer in
# ../../../tests/test_pipeline_compatibility.py.
# region Question bank | Retrieve or generate questions
async def questions_for_wave(
    registry: MCPServerRegistry,
    agents: dict[str, Any],
    by_stage: dict[str, Any],
    *,
    run_tag: str,
    wave: int,
    want: int,
    skill: str = "",
    excluded_question_ids: frozenset[int] = frozenset(),
    writer: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Ask for this wave's questions, then read back what was banked.

    The agent called here is the **hypothesis agent**, doing the other of its two jobs.
    It is handed `by_stage["question"]` rather than `by_stage["hypothesis"]`, and that
    difference is the whole separation: this call cannot reach `create_task`, so it
    cannot answer its own question, and the answering call cannot reach
    `propose_questions`, so it cannot write itself an easier one
    (`src/memstara/pipeline/core.py:448-466`).

    Read back rather than trust the return value: the agent answers in prose, and
    what matters is what actually landed in the bank. propose_questions is also the
    only thing that can reject a question, so its verdict is the one to read.

    Returns fewer than `want` without complaint. A wave that can only ground three
    questions in the corpus should propose three; padding to a target is exactly the
    habit that produced questions nothing could answer.

    Returns:
        ``(rows, recycled)``. `rows` is bank entries, newest first, at most `want`; an
        empty list means no experiment can be started. `recycled` is True after
        bounded attempts produced no executable question. Unused questions from
        this exact run and wave can be recovered; older waves are never reassigned.
        It is returned rather than only printed because the run is otherwise unable to
        tell "investigated something new" from "investigated the same thing again".
    """

    # A caller requesting zero questions can finish immediately without reading the board or invoking
    # an agent.
    if want <= 0:
        return [], True

    from memstara.evaluation import active_plan
    from memstara.pipeline.question_isolation import enabled as question_isolation_enabled, generate as generate_isolated_questions
    # This helper handles the question-writing paths. The dataset exploration loop in run() calls explore_matcher_wave().
    if question_isolation_enabled(active_plan()):
        return await generate_isolated_questions(
            sys.modules[__name__], registry, agents, by_stage, run_tag=run_tag, wave=wave,
            want=want, excluded_question_ids=excluded_question_ids, writer=writer,
        )

    snapshot = active_plan() or {}
    # Pass the originating run and wave to the writer so its submissions can be retrieved for this
    # request.
    ask = {"origin_run": run_tag, "origin_wave": wave, "target": snapshot.get("y_column"),
           "objective": snapshot.get("question"), "scope": skill}
    from memstara.pipeline import hybrid, iteration_learning

    if hybrid.selected(snapshot, wave):
        ask["baseline"] = await hybrid.prepare_baseline(
            snapshot, wave, registry, by_stage["hybrid_base"], call_agent
        )
    if iteration_learning.enabled(snapshot):
        history = await call_board_tool(
            registry, "read_board", {"run_tag": run_tag, "feedback_before_trial": wave * snapshot["trials"]}
        ) if wave else {"tasks": []}
        if not isinstance(history, dict) or "tasks" not in history or history.get("error"):
            raise RuntimeError("Cannot read prior iteration evidence")
        # Derive feedback from the retrieved task rows before including it in the next writer input.
        feedback = iteration_learning.summarize(history["tasks"], snapshot, wave)
        iteration_learning.save_feedback(feedback)
        ask["prior_iteration"] = feedback
    try:
        # The response supplies regeneration feedback only. Success still requires
        # reading verified questions back from the bank.
        #
        # `stage=` is the console and trace label only (`:502-503`); the run is recorded
        # against the agent id. "question" rather than the agent's own name because the
        # label's job is to say which of the two jobs a line is about, and the Log panel
        # is the one place a reader sees these strings.
        #
        # Each configured hypothesis standard writes a share of the total budget.
        # Writers execute concurrently; a budget smaller than the roster activates
        # only the first `want` workers. This avoids multiplying question volume.
        writers = [(k, agent) for k, agent in agents.items() if k.startswith("hypothesis")]

        async def write_one(slot, key, agent):
            # Split the requested count evenly across writers; the first slots receive the remainder.
            allocation = want // len(writers) + (slot < want % len(writers))
            if not allocation:
                return
            from memstara.pipeline.question_regeneration import remember_writer, writer_feedback
            # Each writer receives its own identifier and allocation even when several write
            # concurrently.
            request = {**ask, "writer": key, "limit": allocation}
            feedback = writer_feedback(key)
            if feedback:
                request["regeneration"] = json.loads(feedback)
            if attempt:
                from memstara.pipeline.question_repair import retry_instructions
                previous = retry_instructions(snapshot, wave, key)
                if previous:
                    rejected = json.loads(previous).get("rejected", [])
                    request["validation_failures"] = [
                        {field: item[field] for field in ("code", "column", "index", "question_id") if field in item}
                        for item in rejected if isinstance(item, dict)
                    ]
            result = await call_agent(
                agent,
                json.dumps(request),
                tools=by_stage["question"],
                registry=registry,
                stage=f"question{wave}-{slot + 1}",
            )
            # Retain the returned call metadata so later recovery can locate this writer's attempt.
            if isinstance(result, tuple) and len(result) == 2:
                remember_writer(key, result[0])

        for attempt in range(2):
            # Recover a saved but not yet executed question from THIS wave only.
            # Never reassign an older question to a different feedback context.
            current = await call_board_tool(
                registry, "read_questions", {"status": "open", "limit": 200, "origin_run": run_tag, "origin_wave": wave}
            )
            if not isinstance(current, dict) or current.get("error") or "questions" not in current:
                raise RuntimeError("Question bank unavailable; generation cannot safely be replayed")
            fresh = [
                q
                for q in current["questions"]
                if q.get("origin_run") == run_tag
                and q.get("origin_wave") == wave
                and not q.get("times_used", 0)
                and q.get("question_id") not in excluded_question_ids
                and (writer is None or q.get("writer") == writer)
            ]
            # Look for questions already recorded for this wave before spending another hypothesis call on the same allocation.
            if fresh:
                return fresh[:want], False
            if attempt:
                ask["submission_status"] = "no_persisted_question"
            # Launch the writers together; each write_one call has its own slot and per-writer limit.
            tasks = [asyncio.create_task(write_one(i, k, a)) for i, (k, a) in enumerate(writers)]
            try:
                await asyncio.gather(*tasks)
            finally:
                # A rejected provider request is not an empty question bank. Stop
                # sibling writers promptly instead of waiting for another paid turn.
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        # Query persisted questions after the writers finish to find the IDs available to this wave.
        after = await call_board_tool(
            registry, "read_questions", {"status": "open", "limit": 200, "origin_run": run_tag, "origin_wave": wave}
        )
        if not isinstance(after, dict) or after.get("error") or "questions" not in after:
            raise RuntimeError("Question bank unavailable after generation")
        fresh = [
            q
            for q in after["questions"]
            if q.get("origin_run") == run_tag
            and q.get("origin_wave") == wave
            and not q.get("times_used", 0)
            and q.get("question_id") not in excluded_question_ids
            and (writer is None or q.get("writer") == writer)
        ]
        if fresh:
            return fresh[:want], False
        note("No executable question after two attempts; no fallback or completed iteration is claimed.")
        # The second pass still yielded no eligible questions. Report an empty result to the caller.
        return [], True
    except PipelineExecutionFailure:
        raise
    except Exception as exc:
        # Do not hide infrastructure failures as a depleted corpus or restart a
        # mutation when the read-back itself is unavailable.
        raise RuntimeError("Question generation could not be verified") from exc
# endregion


# For a worked input to summarise(), see test_failed_tasks_do_not_keep_retry_loop_alive in
# ../../../tests/test_v1_configuration.py.
# region Scheduling inputs | Count ready tasks and resolve skills
def summarise(tasks: list[dict]) -> tuple[dict[str, int], list[tuple[int, int]]]:
    """Counts per (type, status), and which tasks have actually been retried.

    `attempts` counts *claims*, not failures. A task that goes data -> ml -> interpret
    is claimed three times and finishes with attempts=3, having failed nothing. Reading
    that number as a retry count made a clean run print "retried up to 3 times", which is
    the opposite of the truth.

    That matters more here than it would elsewhere: retries are unlimited by decision,
    so this display is the only thing telling a person whether to stop. A false alarm
    makes it useless.

    A task is being retried when it has been claimed more times than the stages it has
    passed through. `stage_index` gives how many claims a healthy task would have had
    by now.

    Two things come back:

        counts   {"data/ready": 2, ...}   who has how many sheets waiting — this is printed
        retried  [(sheet number, extra), ...]   **only the sheets that came back.** To see
                                                whether anything is stuck
    """
    # If a sheet had come this far normally, **how many times should it have been torn
    # off?** Once by the data person, once more by the ml person, once more by the
    # interpreter.
    stage_index = {"data": 1, "ml": 2, "interpret": 3}
    counts: dict[str, int] = {}
    retried: list[tuple[int, int]] = []

    # Group task rows by type and status so the scheduler can count ready work independently for each stage.
    for t in tasks:
        status, ttype = t["status"], t["task_type"]

        # Completed and failed rows no longer occupy the ready or in-progress queues.
        if status not in ("ready", "in_progress"):
            continue

        # Only what is not finished is counted. What is done stays out of the status line.
        if status in ("ready", "in_progress"):
            counts[f"{ttype}/{status}"] = counts.get(f"{ttype}/{status}", 0) + 1

        # 'ready' means that person has not torn it off **yet**, so one is subtracted.
        expected = stage_index.get(ttype, 0) - (1 if status == "ready" else 0)
        # times actually torn off - times it would have been if all went well = extra.
        # Greater than 0 means the sheet **came back because someone tried and failed.**
        extra = (t.get("attempts") or 0) - max(expected, 0)
        if extra > 0:
            retried.append((t["task_id"], extra))

    # Return queue sizes for scheduling and individual retry counts for recovery decisions.
    return counts, retried


#: The stages `--playbook-*` exists for. Not `BOARD_AGENT_NAMES` and not `stores.HOME`,
#: although it happens to hold the same five names: this list answers *which prompts may
#: be given a behavioural standard*, and a stage could be added to the pipeline without
#: being one. Written out so that adding a stage does not silently add a flag.
PLAYBOOK_STAGES = ("hypothesis", "data", "ml", "interpreter", "report")


def chosen_playbooks(args: argparse.Namespace) -> dict[str, list[str]]:
    """Stage -> the standards this run gave it, in worker order."""
    out: dict[str, list[str]] = {}
    for stage in PLAYBOOK_STAGES:
        # The public CLI calls the report role explanation; internally its stage key is report.
        field = "playbook_explanation" if stage == "report" else f"playbook_{stage}"
        selected = getattr(args, field, getattr(args, f"playbook_{stage}", ""))
        # Keep skill order from the CLI because worker-slot assignment can depend on it.
        names = [b.strip() for b in selected.split(",") if b.strip()]
        if names:
            out[stage] = names
    return out
# endregion


# region Hypothesis | Explore concepts and hand selected features to Data
async def explore_matcher_wave(registry, root, plan, wave, trials, previous_failures):
    from memstara.pipeline.hypothesis_exploration import explore_wave

    # Enter hypothesis_exploration.py. Its loop opens a DB connection for each trial
    # and returns the data task IDs and any interruptions to board.run().
    return await explore_wave(
        lambda: asyncpg.connect(dsn()), root, plan, wave, trials,
        registry=registry, wait=_EXECUTION_GATE.wait if _EXECUTION_GATE else None,
        previous_failures=previous_failures,
    )


def record_empty_wave(run_dir, wave, trials, matcher_wave):
    """Record why discovery handed no replicates to the data stage."""
    from memstara.pipeline.exploration import INSUFFICIENT_EVIDENCE, record_round

    descriptions = {
        "no_features_selected": "The hypothesis agent selected none of the matched features.",
        "no_features": "Registered concepts matched no eligible dataset columns.",
        "insufficient_evidence": INSUFFICIENT_EVIDENCE,
        "turn_limit_without_proposal": "Model turn limit reached without a registered proposal.",
        "ended_without_proposal": "No proposal or evidence explanation after completion prompts.",
    }
    # Start with a reason per trial, then add any more specific details and failures recorded by
    # exploration.
    reasons = {
        trial: descriptions.get(reason, reason) for trial, reason in matcher_wave.no_task_reasons.items()
    }
    reasons.update(matcher_wave.no_task_details)
    reasons.update((trial, error["reason"]) for trial, error in matcher_wave.failures.items())
    detail = "; ".join(f"Replicate {trial + 1}: {reason}" for trial, reason in sorted(reasons.items()))
    outcomes = {matcher_wave.no_task_reasons.get(trial) for trial in trials}
    reason_code = None
    # Assign a shared block reason only when the trials agree and none was interrupted.
    if not matcher_wave.failures and len(outcomes) == 1:
        reason = outcomes.pop()
        if reason in {"insufficient_evidence", "no_features_selected"}:
            reason_code = reason
    record_round(run_dir, wave + 1, "blocked", detail or "Exploration produced no data tasks.",
                 reason_code=reason_code)
# endregion


# region Data, ML and Interpretation | Dispatch ready tasks
async def run_ready_tasks(
    args, run_dir, registry, wave, trials, wave_plan, agents, by_stage, live_workers, missing_trials,
):
    """Dispatch data, ML and interpreter workers as their board tasks become ready."""
    from memstara.pipeline.exploration import write_progress

    state = await board_state(registry, args.run_tag, state_only=True)
    lost_here = [i for i in missing_trials if i in trials]
    done(
        "(4)",
        f"{state['count']} sheets on the board"
        + (
            f" · {len(lost_here)} of {args.trials} trials ended empty-handed "
            f"({', '.join(str(i) for i in lost_here)})"
            if lost_here
            else ""
        ),
    )
    step("(5)", "run until the board is empty", "stop it with Ctrl-C and the board is still there")
    polling_laps = 0
    while True:
        # Let active calls settle, but do not poll the board or publish
        # fictitious progress while the execution is paused.
        if _EXECUTION_GATE:
            await _EXECUTION_GATE.wait()
        state = await board_state(registry, args.run_tag, state_only=True)
        # Only tasks from the current wave contribute to its progress display and failure check.
        current_tasks = [t for t in state["tasks"] if t["trial"] in trials]
        from memstara.pipeline.failures import ensure_tasks_not_failed

        ensure_tasks_not_failed(run_dir, wave + 1, current_tasks)
        # This value labels progress. Ready task counts below determine which workers actually start.
        current_stage = live_workers.progress_stage(current_tasks, seed_done=True)
        write_progress(run_dir, wave + 1, current_stage, current_tasks)
        # Observe this run only.
        counts, retried = summarise(state["tasks"])  # status · what came back

        # Collect workers that have returned, then reconcile their claimed tasks before allocating more slots.
        # region Worker recovery | Settle calls that have returned
        outcomes = await live_workers.completed()
        for _, outcome in outcomes:
            if isinstance(outcome, PipelineExecutionFailure):
                raise outcome
            if isinstance(outcome, BaseException):
                note(f"Worker failed: {type(outcome).__name__}: {outcome}")
        if outcomes:
            await settle_finished_workers(
                registry,
                args.run_tag,
                {f"{STAGE_TASK_TYPE[stage]}#{slot}" for (stage, slot), _ in outcomes},
                {
                    f"interpret#{slot}": outcome
                    for (stage, slot), outcome in outcomes
                    if stage == "interpreter" and isinstance(outcome, tuple) and len(outcome) == 2
                },
            )
        # endregion
        # Exit only after the board has no pending work and every launched worker has returned.
        if not counts and not live_workers.active:
            done("(5)", f"the board is empty — after {polling_laps} laps")
            break

        polling_laps += 1
        desc = " · ".join(f"{k} {v}" for k, v in sorted(counts.items()))

        # Named, not aggregated: "somewhere retried 5 times" does not tell a person
        # which task is stuck, and stuck-ness is what they are deciding about.
        #
        # Naming this `note` would shadow the note() function defined above, and
        # then calling note(...) inside this loop would die with a TypeError.
        stuck = ""
        if retried:
            worst = sorted(retried, key=lambda p: -p[1])[:3]  # the worst three only
            stuck = "  ← came back: " + ", ".join(f"#{tid} ×{n}" for tid, n in worst)
        print(f"   [lap {polling_laps:>3}] {desc}{stuck}")

        # Give up on tasks that keep coming back. `retried` already counts the
        # extra claims. A terminal failure is observed on the next board read
        # and stops the execution before any further worker is launched.
        if args.max_attempts:
            # Intersect retry counts with ready rows so an active claim is not retired mid-call.
            ready_ids = {t["task_id"] for t in state["tasks"] if t["status"] == "ready"}
            doomed = [tid for tid, n in retried if n >= args.max_attempts and tid in ready_ids]
            if doomed:
                lost = await give_up_on(doomed)
                missing_trials.extend(t for t in lost if t not in missing_trials)
                note(
                    f"gave up on task {', '.join(f'#{t}' for t in doomed)} — "
                    f"it came back more than {args.max_attempts} times. That trial "
                    f"stays empty-handed"
                )
                # Go round again so what was closed drops out of the status line.
                continue

        # (5) Start workers for the task types currently marked ready.
        # A data worker on one trial can run alongside an ML worker on another.
        # Each worker claims its own row atomically in claim_task().
        worked = False
        for stage in CLAIMING_STAGES:  # data → ml → interpreter order
            ttype = STAGE_TASK_TYPE[stage]
            waiting = counts.get(f"{ttype}/ready", 0)
            if not waiting:
                continue  # no sheet for this person to take

            # With the manual-split execution policy the backend handles the ready data task directly, without a Motoro call.
            # region Data | Execute the configured backend manual split
            if stage == "data" and (wave_plan or {}).get("data_execution_policy") == manual_split.POLICY:
                await manual_split.run_next(args.run_tag)
                worked = True
                continue
            # endregion

            # Never more workers than there are sheets. An extra worker claims
            # nothing, is told "nothing to claim", and reaches that conclusion at
            # the price of a whole model call. The flag is a ceiling on how many
            # may run, not an instruction to run that many.
            #
            # `interpreter` is the stage's name and `interpret` is the name on the
            # sheet; the flag is spelled --interpret-agents, after the sheet, which
            # is what STAGE_TASK_TYPE is for.
            from memstara.interpretation_fanout import pending_slots

            # Interpretation may require a specific specialist slot. Other stages can use any available slot.
            eligible = pending_slots(state["tasks"]) if stage == "interpreter" else None
            for k in live_workers.available(stage, getattr(args, f"{ttype}_agents"), waiting, eligible):
                wid = f"{ttype}#{k}"
                task_input = {"run_tag": args.run_tag, "task_type": ttype}
                call_registry, call_tools = registry, by_stage[stage]
                if stage == "data" and (wave_plan or {}).get("data_worker_binding") == "controller_v1":
                    from memstara.pipeline.data_tool_binding import DataToolRegistry

                    call_registry = DataToolRegistry(registry, wid, args.run_tag)
                    # Bind the controller's worker identity to Data tools so the model can submit the task it claimed.
                    call_tools = call_registry.catalogue(call_tools)
                else:
                    task_input["worker"] = wid

                # Shared launch site: stage selects the Data, ML or Interpretation agent;
                # ttype selects the matching board queue (data, ml or interpret).
                # region Data, ML and Interpretation | Launch the assigned Motoro worker
                live_workers.launch(
                    stage,
                    k,
                    call_agent(
                        agents.get(stage if k == 1 else f"{stage}#{k}", agents[stage]),
                        json.dumps(task_input),
                        tools=call_tools,
                        registry=call_registry,
                        # Each worker gets its own trace file. Left as `stage`, two
                        # workers of one type would write trace/NN_data.txt over each
                        # other and the losing one's record would simply be absent.
                        stage=wid,
                    ),
                )
                # endregion
            worked = True

        # Reclaim only when no live worker can still own a task. A busy stage
        # does not prevent free stages from picking up newly ready work.
        # Only attempt stale-claim recovery when this polling pass launched nothing and no local worker is active.
        if not live_workers.active and not worked:
            await reclaim_stalled(registry, args.run_tag, args.stale_after)
        await live_workers.wait()
# endregion


# region Wave completion | Verify saved task outcomes
async def check_wave_completion(registry, run_tag, run_dir, wave, trials, expected_trials):
    """Record question outcomes and verify the persisted task states after the workers finish."""
    from memstara.pipeline.exploration import record_round

    try:
        folded = await call_board_tool(registry, "record_question_outcomes", {"run_tag": run_tag})
        if folded.get("questions_updated"):
            note(
                f"wrote this score onto {folded['questions_updated']} questions"
                + (
                    f" · {folded['questions_retired']} were used up and retired"
                    if folded.get("questions_retired")
                    else ""
                )
            )
    except Exception as e:  # noqa: BLE001 - bookkeeping must not fail the run
        note(f"(could not write the score into the question bank: {type(e).__name__})")

    # Read the board again after workers finish. A worker returning from a
    # model call alone does not establish that its task reached "done".
    # Re-read durable task state after collecting outcomes. This read supplies the rows used for the completion decision.
    verified_state = await board_state(registry, run_tag, state_only=True)
    verified_tasks = [t for t in verified_state["tasks"] if t["trial"] in trials]
    # Compare the number of rows with the expected trial count, then check every row's terminal status.
    analysis_complete = (
        bool(expected_trials)
        and len(verified_tasks) == len(expected_trials)
        and all(t["status"] == "done" for t in verified_tasks)
    )
    record_round(
        run_dir,
        wave + 1,
        "analysis_complete" if analysis_complete else "blocked",
        "" if analysis_complete else "One or more hypotheses produced no task or an analysis failed.",
    )
    return analysis_complete, verified_tasks
# endregion


# region Explanation | Write the wave report
async def write_wave_report(
    checkpoint, registry, run_tag, run_dir, wave, trials, report_agent, report_tools,
    seeded_total, waves_run, expected_trials, missing_trials,
):
    """Checkpoint the explanation call, then record whether the whole wave completed."""
    from memstara.pipeline.exploration import record_round, write_progress

    write_progress(run_dir, wave + 1, "report")
    # Save the explanation for this wave before final aggregation.
    # Explanation agent: call the report worker with this wave's completed analysis.
    # The checkpoint identifies this wave's report phase so recovery can reuse a completed call.
    text, report_entry = await checkpoint.phase(
        f"{wave}:report",
        lambda: call_report(
            report_agent,
            json.dumps({"run_tag": run_tag, "report_phase": "interim",
                        "trials_requested": seeded_total, "waves_run": waves_run}),
            tools=report_tools,
            registry=registry,
            stage="report",
        ),
    )
    report_saved = save_report(run_dir, text, report_entry)
    wave_state = await board_state(registry, run_tag, state_only=True)
    wave_tasks = [t for t in wave_state["tasks"] if t["trial"] in trials]
    # Wave completion requires a saved report, expected work, no missing trials here and finished board rows.
    successful = (
        report_saved
        and not any(t in trials for t in missing_trials)
        and len(wave_tasks) >= len(expected_trials)
        and bool(expected_trials)
        and all(t["status"] == "done" for t in wave_tasks)
    )
    record_round(
        run_dir,
        wave + 1,
        "completed" if successful else "blocked",
        "" if successful else "Analysis or report incomplete; saved results remain available.",
    )
    write_progress(run_dir, wave + 1, "report", wave_tasks, completed=successful)
# endregion


# region Run setup and recovery
def open_run_checkpoint(args, run_dir, retry_loops):
    """Open saved progress on resume or record the starting wave and retry settings for a new run."""
    from memstara.pipeline.checkpoint import Checkpoint, atomic_json

    # Report-only runs skip the analysis checkpoint. Dataset runs create it or reopen it on resume.
    checkpoint = None if args.report_only else Checkpoint(run_dir, resume=args.resume)
    _EXECUTION_GATE.checkpoint = checkpoint
    if checkpoint and not args.resume:
        first_loop = getattr(args, "start_loop", 1)
        if not 1 <= first_loop <= args.waves:
            raise ValueError("Retry position exceeds the frozen schedule")
        # The CLI counts loops from one; the scheduler resumes from a zero-based wave index.
        checkpoint.state["next_wave"] = first_loop - 1
        checkpoint.save()
        # A selective retry gets its own execution directory and records the tag of the source
        # execution.
        if getattr(args, "retry_source_run", ""):
            atomic_json(
                run_dir / "retry_lineage.json",
                {
                    "source_run_tag": args.retry_source_run,
                    "first_loop": first_loop,
                    "last_loop": args.waves,
                    "mode": "retry_incomplete_combinations" if retry_loops else "new_attempt_from_failed_loop",
                    **({"selected_loops": retry_loops} if retry_loops else {}),
                    "prior_results": "retained_in_source_execution",
                    **(
                        {"skill_updates": json.loads(args.retry_skill_updates)}
                        if getattr(args, "retry_skill_updates", "")
                        else {}
                    ),
                    "validation_reserve": "new_execution_partition",
                },
            )
        # Save the launch arguments so a later resume can reconstruct this execution.
        atomic_json(run_dir / "resume_arguments.json", vars(args))
    return checkpoint


async def prepare_run_records(args, run_dir):
    """Initialize the board, run registry and trace directory, restoring the call journal on resume."""
    from memstara.blackboard import create

    await create()  # Apply additive result/provenance columns before the first tool call.
    from memstara.experiment_registry import sync as sync_registry

    # Publish the run identity before generating traces or receiving the first agent result.
    await sync_registry(run_dir, evidence=False)
    log_path = setup_logging(level="DEBUG" if args.verbose else "INFO", log_file=run_dir / "run.jsonl")

    # Decide where the trace files go first. It has to be made **before** the first agent
    # is called, so a file appears the moment that call ends — that is why it can be read
    # while debugging.
    global _TRACE_DIR
    _TRACE_DIR = run_dir / "trace"
    _TRACE_DIR.mkdir(parents=True, exist_ok=True)
    # Resume restores progress from the run directory before new stage work is dispatched.
    if args.resume:
        from memstara.execution_journal import load_calls

        # Restore earlier call entries into the existing list before appending new worker traces.
        _CALLS[:] = load_calls(run_dir)
    print()
    print("=" * 74)
    print(f" board pipeline — run named '{args.run_tag}'")
    print("=" * 74)
    print(f"   trials      {args.trials if not args.report_only else '(report only)'}")
    print(f"   outcome     {args.y_column}")
    print(f"   data        {os.environ.get('MEMSTARA_DATASET_PATH', '(none)')}")
    print(f"   knowledge   {os.environ.get('AGENTIC_OKF_BUNDLE_DIR', '(none)')}")
    print(f"   skill       {args.skill or '(whole bundle)'}")
    # One line per stage, and a stage with several standards prints all of them —
    # "hypothesis=a,b,c" is the thing worth seeing before a run of three workers starts.
    _books = " · ".join(f"{s}={','.join(b)}" for s, b in chosen_playbooks(args).items())
    print(f"   playbooks   {_books or '(none)'}")
    print(f"   record dir  {run_dir}")
    print(f"   trace files {_TRACE_DIR.name}/  (one more each time a person is called)")
    return log_path


async def provision_run_agents(args, run_dir, stage_models):
    """Provision the configured agents and record the prompt fingerprint for each worker."""
    # (1) Resolve the configured skills and models into agents for this run.
    step("(1)", "provision the configured agents", "fetch the role descriptions")
    playbooks = chosen_playbooks(args)
    # The worker roster reflects the selected hypothesis and interpretation standards.
    # `workers` is the roster —
    # provisioning builds the agents from it and `prompts.json` below is written from it.
    workers = board_workers(playbooks, args.run_tag if args.pipeline_id else "")
    # Provision the agent IDs that later select the model and role at dispatch time.
    agents = await provision_board_agents(
        provider=args.provider,
        model=args.model,
        playbooks=playbooks,
        namespace=args.run_tag if args.pipeline_id else "",
        stage_models=stage_models or None,
    )
    done("(1)", f"{len(agents)} ready — {' · '.join(agents)}")

    # What each of them was told is a file now, and files change between runs. The run
    # directory does not answer *which wording produced this* by being looked at:
    # `report.md` is the answer and `board.json` the work; `src/memstara/trace/run.py:344`
    # records the system prompt's **length** and no more. The text itself is not lost —
    # it is inside `trace/NN_stage.llm.txt`, written by `_trace_one` — but that file is
    # the whole request stacked once per call, and it exists only where litellm's log was
    # intercepted. Comparing two runs there is reading; comparing two digests is looking.
    # So write the fingerprints down here, right after provisioning and before the first
    # model call, while what was sent is exactly what was just read.
    #
    # Keyed off `agents` rather than off `BOARD_AGENT_NAMES` so the record cannot come
    # to describe a stage that was not provisioned. The names and the standards come from
    # `board_workers`, which is the same function provisioning built the agents from —
    # deriving them here a second time is how a record comes to describe a run that did
    # not happen.
    #
    # **The keys are workers, not stages.** A run with several hypothesis standards has
    # `hypothesis`, `hypothesis#2`, … and each carries its own playbook name and its own
    # digest, which is what makes "which file went to which worker" answerable from the
    # run directory. `file` is the stage's prompt and is therefore the same for all of
    # them; the digests differ because the standard spliced into it differs.
    #
    # `_run` is not a stage, and the underscore is what says so. The skill belongs in
    # this file rather than in a new one because it answers the same question the
    # digests answer — *what produced this run* — and a branch of the corpus decides
    # what could be found at least as much as a wording decides what was asked.
    #
    # The playbook is recorded **per stage and by name**, beside the digest that already
    # covers it. The digest alone would say *this stage was told something different* and
    # not *which standard it was told to work to*; the name alone would not survive the
    # file being edited afterwards. Null where a stage was given none, rather than absent,
    # so a reader can tell "no standard" from "written before playbooks existed".
    instruction_root = Path("src/memstara") / AGENT_GUIDANCE_DIR.relative_to(PACKAGE_ROOT)
    from memstara.evaluation import active_plan

    llm_only = (active_plan() or {}).get("hypothesis_policy", {}).get("llm_only_exploration")

    # Resolve the instruction file whose path will appear in this worker's prompts.json entry.
    def worker_prompt_file(worker, book):
        stage = stage_of(worker)
        if stage == "hypothesis" and llm_only:
            return prompt_file("board/exploration_instruction_no_knowledge")
        return prompt_file(f"board/{stage}", book)

    (run_dir / "prompts.json").write_text(
        json.dumps(
            {
                "_run": {"run_tag": args.run_tag, "skill": args.skill or None},
                **{
                    key: {
                        "agent": name,
                        "agent_id": str(agents[key]),
                        "file": (instruction_root / worker_prompt_file(key, book)).as_posix(),
                        "playbook": book or None,
                        **prompt_digest(f"board/{stage_of(key)}", book),
                    }
                    for key, (name, book) in workers.items()
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    note("prompts.json — the sha256 of what each of them was told")
    return agents


async def reconcile_resumed_tasks(registry, run_tag, checkpoint):
    """Finish interrupted split work and verify task ownership before resuming wave dispatch."""
    from memstara.evaluation import active_plan

    saved_plan = active_plan() or {}
    if saved_plan.get("data_execution_policy") == manual_split.POLICY:
        saved_board = await board_state(registry, run_tag, state_only=True)
        # Reconcile interrupted backend split work before inspecting outstanding task ownership.
        await manual_split.finish_interrupted(saved_board["tasks"], saved_plan)
    if checkpoint.state.get("calls") or any(p["status"] != "done" for p in checkpoint.state["phases"].values()):
        from memstara.pipeline.paused_recovery import reconcile

        await reconcile(checkpoint, run_tag, asyncpg.connect, dsn())
    recovery_board = await board_state(registry, run_tag, state_only=True)
    if recovery_board.get("error") or "tasks" not in recovery_board:
        raise RuntimeError("Cannot verify saved task state for recovery")
    if any(t.get("status") == "in_progress" for t in recovery_board["tasks"]):
        from memstara.pipeline.checkpoint import RecoveryBlocked

        # At least one task still has an owner after reconciliation. Dispatching it again could duplicate work.
        raise RecoveryBlocked("Uncommitted task ownership requires review before recovery")
# endregion


# For a worked input to run(), see test_disabled_hypothesis_cannot_reach_execution in
# ../../../tests/test_hypothesis_skill_visibility.py.
# ================ START OF CONTROLLER | Run the experiment ================
# region Controller | Run the experiment
async def run(args: argparse.Namespace, run_dir: Path) -> int:
    """The body of the run. (1) through (6) of "How to read this file" at the top are
    here, in that order."""
    # Execution order within one dataset wave
    # 1. Hypothesis | Explore concepts and hand selected features to Data
    #    Input: the wave plan and trial IDs. Return: an ExplorationWave with Data task IDs and per-trial outcomes.
    # 2. Data, ML and Interpretation | Dispatch ready tasks
    #    Input: ready board tasks and assigned workers/tools. Return: None. Each stage saves its result for the next.
    # 3. Wave completion | Verify saved task outcomes
    #    Input: expected trial IDs and saved board rows. Return: a completion flag and the rows checked.
    # 4. Explanation | Decide whether to write the wave report
    #    Input: report policy and wave outcomes. If called, the report function returns None and saves report status.
    _CURRENT_TRIAL_RANGE.set(None)
    from memstara.control.catalog import ensure_explanation_enabled, ensure_hypothesis_enabled

    ensure_hypothesis_enabled(chosen_playbooks(args).get("hypothesis", []))
    ensure_explanation_enabled(chosen_playbooks(args).get("report", []))
    # A combination schedule can assign different skills to each wave; validate those assignments too.
    schedule = json.loads(getattr(args, "combination_plan", "") or "null")
    if schedule:
        ensure_hypothesis_enabled([item["id"] for item in schedule.get("skills", {}).get("hypothesis", [])])
        ensure_explanation_enabled([item["id"] for item in schedule.get("skills", {}).get("report", [])])
    if getattr(args, "data_mode", "dataset") == "proposal":
        from memstara.pipeline.proposal import run as run_proposal

        # Proposal mode has its own driver and exits here before dataset worker setup.
        return await run_proposal(args, run_dir)
    from memstara.pipeline.exploration import ExecutionGate

    global _EXECUTION_GATE
    _EXECUTION_GATE = ExecutionGate(run_dir)
    from memstara.pipeline.preparation import prepare_execution

    # This is the common setup for a dataset execution. Inspect the prepared state before following a particular wave.
    prepared = await prepare_execution(args, run_dir, chosen_playbooks(args))
    combination_plan = prepared.combination_plan
    from memstara.pipeline.retry_selection import from_arguments

    # A selective retry can visit only specified loop numbers within the original schedule.
    retry_loops = from_arguments(args, args.waves)
    # Use the model assignments resolved during preparation for subsequent agent provisioning.
    stage_models = prepared.stage_models
    from memstara.pipeline.checkpoint import atomic_json

    checkpoint = open_run_checkpoint(args, run_dir, retry_loops)
    log_path = await prepare_run_records(args, run_dir)
    agents = await provision_run_agents(args, run_dir, stage_models)

    # (2) Connect the MCP tool servers before building the tool lists for each role.
    step("(2)", "switch on the four machines", "this is where there come to be five programs")
    from memstara.pipeline.scheduler import StageWorkers

    # Track the asynchronous worker calls for this run separately from task ownership in PostgreSQL.
    live_workers = StageWorkers()
    # Startup is not user-paused work and must retain a finite connection cap.
    async with asyncio.timeout(300):
        # Create live MCP connections before selecting which registered tools each stage may use.
        registry = await setup_tools()
    done("(2)", "paper store · data machine · learning machine · board window")
    try:
        # (3) Build each role's tool list from its permitted servers and tool names.
        by_stage = {stage: tools_for(registry, BOARD_SERVERS[stage], only=BOARD_TOOLS[stage]) for stage in BOARD_TOOLS}
        # Questions use a separate isolated agent. Both provisioning and startup
        # validation resolve the frozen policy from the central stage inventory.
        from memstara.evaluation import active_plan

        # Build the question tool list separately because that isolated role has its own permitted
        # servers.
        question_tools = question_tool_names(active_plan())
        by_stage["question"] = tools_for(
            registry,
            QUESTION_SERVERS,
            only=question_tools,
        )
        from memstara.pipeline.failures import require_tools
        from memstara.evaluation import active_plan

        from memstara.pipeline.stage_contracts import required_tools
        required = required_tools(active_plan(), report_only=args.report_only, no_curator=args.no_curator)
        # Only a plan with the hybrid policy needs a separate set of baseline tools.
        if (active_plan() or {}).get("hybrid_policy"):
            from memstara.pipeline.hybrid import BASE_TOOLS
            by_stage["hybrid_base"] = tools_for(registry, {"memstara-blackboard"}, only=set(BASE_TOOLS))
        # Fail during setup if a required tool is missing from the live role-specific catalog.
        require_tools(by_stage, required, run_dir)
        # Print who got what. Later it can be confirmed from the log alone.
        step("(3)", "decide who gets which button", "cut them off from other people's work")
        _ROLE = {
            "hypothesis": "hypothesis agent (answering)",
            "data": "data agent",
            "ml": "ml agent",
            "interpreter": "interpreter agent",
            "report": "explanation agent",
            "question": "hypothesis agent (asking)",
        }
        # Log the resolved tool names from the connected servers so the run records what each role
        # could request.
        for stage, ts in by_stage.items():
            names = sorted(x["tool_name"] for x in ts)
            print(f"   {_ROLE.get(stage, stage):<30} {len(names)}  {' · '.join(names)}")
        # Sets of buttons, not people. There are more sets than agents because the
        # hypothesis agent gets two, and saying "handed out to 6" about 5 agents is the
        # kind of number someone would later quote.
        done("(3)", f"{len(by_stage)} sets of buttons for {len(BOARD_TOOLS)} agents")

        # A report-only request uses saved results and skips exploration and analysis.
        # Report-only execution uses saved analysis and returns here without entering the hypothesis or worker loops.
        if args.report_only:
            from memstara.pipeline.feature_audit import generate as generate_feature_audit

            _CURRENT_LOOP.set(None)
            step("(6)", "wrap up at the end", f"read the finished drawer of '{args.run_tag}' — (4) and (5) are skipped")
            note("call the explanation agent once (the only LLM call of this run)")
            text, report_entry = await call_report(
                agents["report"],
                json.dumps({"run_tag": args.run_tag, "skill": args.skill}),
                tools=by_stage["report"],
                registry=registry,
                stage="report",
            )
            # Rebuild the feature audit alongside the report using the analysis that is already
            # saved.
            audit_status = await generate_feature_audit(run_dir)
            if audit_status["status"] != "completed":
                note("Feature audit unavailable; see feature_audit/status.json. Analysis results are preserved.")
            if not save_report(run_dir, text, report_entry):
                note("Report failed; see report_status.json and the report trace. Analysis results are preserved.")
                return 1
            done("(6)", f"report {len(text.splitlines())} lines → report.md")
            print()
            print(text)
            return 0

        # (4) Each wave has a range of trial IDs. Keep track of trials that produced
        # no board task so the final status also accounts for missing analyses.
        if checkpoint is None:
            raise RuntimeError("Empirical execution requires a durable checkpoint")
        missing_trials: list[int] = list(checkpoint.state["missing_trials"])

        # Verify saved task ownership before dispatching work from the checkpoint.
        if args.resume:
            await reconcile_resumed_tasks(registry, args.run_tag, checkpoint)
        recovered = 0 if args.resume else await reclaim_stalled(registry, args.run_tag, args.stale_after)
        if recovered:
            note(f"returned {recovered} tasks left by the last run to the queue — carrying on")

        # Carry the checkpoint counters into the wave loop. waves_run counts waves visited;
        # seeded_total counts the trials handed to Data and is passed to Explanation.
        dry_streak = checkpoint.state["dry_streak"]
        waves_run = checkpoint.state["waves_run"]  # Seeded waves may be fewer than args.waves.
        seeded_total = checkpoint.state["seeded_total"]  # Actual hypotheses requested; used by Explanation.
        from memstara.pipeline.exploration import (
            rounds,
            report_block_reason,
            write_progress,
            record_round,
            round_summary,
            finalize_rounds,
        )

        # On resume, start from the saved next_wave. On selective retry, visit only the requested loops.
        async for wave in rounds(
            args.waves, args.continuous, run_dir, start=checkpoint.state["next_wave"], selected=retry_loops
        ):
            from memstara.combinations import execution_label
            from memstara.pipeline.continuation_review import enabled as review_continuation, defer
            from memstara.pipeline.stage_contracts import hypothesis_mode

            wave_plan = active_plan()
            mode = hypothesis_mode(wave_plan, wave)
            if (wave_plan or {}).get("hypothesis_policy", {}).get("mode"):
                note(f"Hypothesis mode for loop {wave + 1}: {mode}")
            if mode != "matcher_no_feedback":
                raise ValueError("The legacy dataset question writer is retired. Start a new dataset experiment.")
            continue_after_review = review_continuation(wave_plan)

            note(execution_label(wave + 1, combination_plan) + " · starting research process")
            _CURRENT_LOOP.set(wave + 1)
            # Store the half-open trial range used by this wave's compact board reads.
            _CURRENT_TRIAL_RANGE.set((wave * args.trials, (wave + 1) * args.trials))
            # For a scheduled combination, resolve this wave's model and skill assignments before exploring any trial.
            if combination_plan:
                from memstara.combinations import prepare_loop

                agents, flavors, playbooks, namespace = await prepare_loop(
                    combination_plan,
                    wave + 1,
                    provider=args.provider,
                    model=args.model,
                    run_tag=args.run_tag,
                    provision=provision_board_agents,
                    stage_models=stage_models or None,
                )
                _CURRENT_FLAVORS.set(flavors)
                workers = board_workers(playbooks, namespace)
                atomic_json(run_dir / f"loop_{wave + 1}_flavors.json", flavors)
            # Publish the round and stage so progress is visible before exploration starts.
            record_round(run_dir, wave + 1, "running")
            write_progress(run_dir, wave + 1, "hypothesis")
            base = wave * args.trials  # trial numbers carry on across waves
            if args.continuous or args.waves > 1:
                print(f"\n{'─' * 68}\n round {wave + 1}/{'continuous' if args.continuous else args.waves}\n{'─' * 68}")

            # Internal trial IDs start at zero. With two trials per wave, the first wave
            # processes IDs 0 and 1, displayed as Replicates 1 and 2.
            trials = range(base, base + args.trials)
            # Step into this call to follow concept discovery, controller matching and final
            # feature selection. On return, matcher_wave.tasks maps trial IDs to data task IDs.
            # region 1. Hypothesis | Explore concepts and hand selected features to Data
            # Inputs: registry (connected tools), run_dir (artifacts), wave_plan (frozen settings),
            # wave (zero-based index), trials (trial IDs), and any checkpointed failures for this wave.
            # Returns: ExplorationWave.tasks maps trial ID to Data task ID. Its other fields are
            # failures, no_task_reasons and no_task_details. The selected columns live on the Data task.
            # To inspect a saved result, open /developer.html?view=generation-review, select its
            # Pipeline/Replicate and inspect the Concept–Feature Similarity table. The run export is
            # feature_audit/historical_mappings_core_EN.csv (Requested concept / Actual feature).
            # For the full discovery record, look up this exploration_id in the hypothesis tables:
            # memstara_hypothesis_concepts stores registered concepts, including those with no match;
            # memstara_hypothesis_feature_matches stores candidate rows by concept_id;
            # memstara_hypothesis_explorations.final_feature_selection stores input.candidates and columns.
            # Follow one trial in Python: start at explore_matcher_wave() in this file.
            # It calls hypothesis_exploration.explore_wave(), which calls explore() once per
            # trial on the normal path. Return here after handoff() produces the Data task ID.
            matcher_wave = await explore_matcher_wave(
                registry, run_dir, wave_plan, wave, trials,
                checkpoint.state.get("exploration_failures", {}).get(str(wave)),
            )
            # Save interruptions by trial so a resumed wave can recover the affected trials.
            checkpoint.record_exploration(wave, matcher_wave.failures)
            for trial, error in matcher_wave.failures.items():
                note(f"Replicate {trial + 1}: {error['stage']} interrupted ({error['reason']})")
            missing_trials = [i for i in missing_trials if i not in trials]
            # A trial with no data task cannot reach ML. Keep its ID for completion checks and reporting.
            missing_trials.extend(i for i in trials if i not in matcher_wave.tasks)
            # Without a data task, this wave has nothing to dispatch to Data, ML or Interpretation.
            if not matcher_wave.tasks:
                record_empty_wave(run_dir, wave, trials, matcher_wave)
                waves_run += 1
                checkpoint.advance(wave, dry_streak=0, waves_run=waves_run,
                                   seeded_total=seeded_total, missing_trials=missing_trials)
                continue
            # endregion

            waves_run += 1
            # Only trials handed to Data have board work that can be checked for analysis completion.
            # region 2. Data, ML and Interpretation | Dispatch ready tasks
            expected_trials = list(matcher_wave.tasks)
            seeded_total += len(expected_trials)
            step("(4)", "use matcher data tasks", f"{len(expected_trials)} replicate data tasks are ready")
            # Data → ML → Interpretation: dispatch each stage when its board task becomes ready.
            # Inputs: args and wave_plan supply settings; run_dir, wave and trials identify the work.
            # registry, agents, by_stage and live_workers supply tool access, agent IDs and worker slots.
            # The scheduler reads ready tasks from the board. Data hands its split to ML; ML hands its
            # evaluation to Interpretation. Returns None; results persist on the board, and the scheduler
            # can append exhausted trials to the caller's missing_trials list.
            await run_ready_tasks(
                args, run_dir, registry, wave, trials, wave_plan, agents, by_stage, live_workers, missing_trials,
            )
            # endregion
            # Controller: verify that the expected analysis tasks reached done.
            # region 3. Wave completion | Verify saved task outcomes
            # Inputs: registry and run_tag identify the board; run_dir and wave identify the record.
            # trials filters the rows; expected_trials contains the trial IDs handed to Data.
            # Returns: (bool, list of board rows). True requires a nonempty expectation, equal row
            # counts and every filtered row marked done. Also records analysis_complete or blocked.
            analysis_complete, verified_tasks = await check_wave_completion(
                registry, args.run_tag, run_dir, wave, trials, expected_trials,
            )

            # Scoped final reports aggregate existing explanations; even a single
            # ordinary Loop must create its explanation before aggregation.
            from memstara.pipeline.executable_question import require_analysis

            if continue_after_review and not analysis_complete:
                defer(run_dir, wave, "Mapping or analysis did not produce a complete task set; inspect recorded attempts.")
                checkpoint.advance(wave, dry_streak=dry_streak, waves_run=waves_run,
                                   seeded_total=seeded_total, missing_trials=missing_trials)
                continue
            # Apply the analysis requirement to the saved task rows before requesting an explanation.
            require_analysis(verified_tasks, expected_trials, run_dir, wave + 1)
            # endregion
            # region 4. Explanation | Decide whether to write the wave report
            scoped_report = bool((active_plan() or {}).get("run_tag")) and not (active_plan() or {}).get(
                "specialist_explanation_policy"
            )
            # An interrupted exploration leaves the wave blocked. Otherwise this branch decides whether to request a wave report.
            if matcher_wave.failures:
                record_round(run_dir, wave + 1, "blocked", "Hypothesis exploration interrupted; see replicate failure stages.")
            elif combination_plan or args.continuous or args.waves > 1 or scoped_report:
                # Explanation: write the report when this wave requires one.
                # Inputs: checkpoint, registry, run tag/directory, wave, trials, and the Explanation
                # agent and tools. seeded_total and waves_run are cumulative; expected_trials and
                # missing_trials are used to check this wave. The agent receives the interim report
                # request. The function returns None, writes report_status.json, publishes report.md
                # on success, and records wave status and progress.
                await write_wave_report(
                    checkpoint, registry, args.run_tag, run_dir, wave, trials, agents["report"], by_stage["report"],
                    seeded_total, waves_run, expected_trials, missing_trials,
                )
            # endregion
            checkpoint.advance(
                wave,
                dry_streak=dry_streak,
                waves_run=waves_run,
                seeded_total=seeded_total,
                missing_trials=missing_trials,
            )

        # (6) Leave the wave scope and evaluate the run as a whole. Check for
        # interrupted exploration before final validation and report generation.
        _CURRENT_LOOP.set(None)
        _CURRENT_TRIAL_RANGE.set(None)
        summary = round_summary(run_dir)
        if checkpoint.state.get("matcher_recovery"):
            # Leave the checkpoint positioned for another attempt at the interrupted hypothesis work.
            checkpoint.rewind_exploration()
            exploration_failures = checkpoint.state.get("exploration_failures", {})
            stages = sorted({error["stage"] for failures in exploration_failures.values() for error in failures.values()})
            reason = ", ".join(stages) or "matcher"
            atomic_json(run_dir / "pipeline_status.json", {
                "status": "incomplete", "recovery_kind": "hypothesis_exploration_interrupted",
                "replicate_failures": exploration_failures, "missing_trials": missing_trials,
                "message": f"Hypothesis exploration interrupted ({reason}). Resume the saved execution after recovery.",
            })
            return 1
        journal_path = run_dir / "iteration_outcomes.json"
        # Read the per-wave journal to distinguish a recorded scientific block from an unexplained
        # interruption.
        journal = json.loads(journal_path.read_text()) if journal_path.exists() else {}
        block_reasons = {int(k): reason for k, row in journal.items()
                         if (reason := report_block_reason(row, int(k), args.trials))}
        # Separate unexplained missing trials from trials whose wave already records a reporting block reason.
        unresolved_trials = [trial for trial in missing_trials if trial // args.trials + 1 not in block_reasons]
        if not seeded_total and unresolved_trials and "matcher_recovery" in checkpoint.state:
            atomic_json(run_dir / "pipeline_status.json", {"status": "incomplete", "missing_trials": missing_trials,
                        "exploration": summary, "report_completed": False})
            checkpoint.finish()
            return 1
        if not seeded_total and (summary or {}).get("skipped", 0):
            from memstara.pipeline.feature_audit import generate as generate_feature_audit

            audit_status = await generate_feature_audit(run_dir)
            atomic_json(
                run_dir / "pipeline_status.json",
                {
                    "status": "no_findings",
                    "feature_audit": audit_status,
                    "report_completed": False,
                    "unfinished_task_ids": [],
                    "missing_trials": [],
                    "exploration": summary,
                    "message": (
                        "All attempted combinations lacked an executable question; no analysis or report was produced."
                    ),
                },
            )
            checkpoint.finish()
            return 0
        step("(6)", "wrap up at the end", "the explanation agent reads the finished drawer")
        # How many trials were seeded is told to the reporter, because the results table
        # cannot say it. read_results only returns rows that exist, so a trial that died
        # before create_task is invisible there — and a report that silently describes
        # three results as if three were all that were attempted is a false report.
        from memstara.pipeline.final_board import report_tasks, archive_board
        final_validation = None
        two_way_evaluation = False
        config_path = run_dir / "config.json"
        validate_reserve = False
        if config_path.is_file() and not args.report_only:
            from memstara.final_validation import run as run_final_validation
            from memstara.evaluation import active_plan

            frozen_config = active_plan() or json.loads(config_path.read_text())
            two_way_evaluation = frozen_config.get("partition_policy") == "two_way_stratified_v1"
            validate_reserve = not two_way_evaluation
        # Load the report's task set before final validation and the run-level Explanation call.
        tasks = await report_tasks(args.run_tag, run_dir, detailed=validate_reserve)
        if validate_reserve:
            final_validation = run_final_validation(run_dir, frozen_config, tasks)
            note("final independent validation: " + str(final_validation.get("status", "unknown")))
        incomplete = [
            {"trial": t["trial"], "status": t["status"], "error": t.get("error", "")}
            for t in tasks
            if t["status"] != "done"
        ]
        del tasks
        # region Explanation | Assemble the final report
        text, report_entry = await checkpoint.phase(
            "final_report",
            lambda: call_report(
                agents["report"],
                json.dumps({"run_tag": args.run_tag, "skill": args.skill, "trials_seeded": seeded_total,
                            "waves_run": waves_run, "waves_requested": args.waves, "missing_trials": missing_trials,
                            "rounds": round_summary(run_dir), "unfinished": incomplete,
                            "two_way_evaluation": two_way_evaluation, "final_validation": final_validation}),
                tools=by_stage["report"],
                registry=registry,
                stage="report",
            ),
        )
        report_ok = save_report(run_dir, text, report_entry)
        # endregion
        finalize_rounds(run_dir, report_ok)
        summary = round_summary(run_dir)
        if summary:
            journal = json.loads((run_dir / "iteration_outcomes.json").read_text())
            write_progress(run_dir, max(map(int, journal)), "report", completed=summary["outcome"] == "completed")

        # The last state of the board is saved whole as well. It is what a later retrace
        # reads.
        task_count, unfinished = await archive_board(args.run_tag, run_dir)
        print(f"\n{'=' * 68}\n{text}\n{'=' * 68}")
        print(f"\nrun directory: {run_dir}")
        report_file = "report.md" if report_ok else "report_status.json (failed)"
        print(f"  {report_file} · board.json ({task_count} tasks) · prompts.json")
        if log_path:
            print(f"  {log_path.name}")
        if not report_ok:
            note("Report failed; see report_status.json. Completed analysis results are preserved.")
        # A run with no final-validation requirement can pass this check without a validation record.
        validation_ok = final_validation is None or final_validation.get("status") == "completed"
        if not task_count and block_reasons and (final_validation or {}).get("status") == "not_run":
            validation_ok = True
        successful_analyses = (
            report_ok
            and validation_ok
            and (task_count > 0 or bool(block_reasons))
            and not unfinished
            and not unresolved_trials
            and (summary or {}).get("blocked", 0) == len(block_reasons)
        )
        skipped = (summary or {}).get("skipped", 0)
        # Preserve the distinction between all waves completing and a successful run containing skipped waves.
        complete = successful_analyses and not skipped
        from memstara.pipeline.feature_audit import generate as generate_feature_audit

        audit_status = await generate_feature_audit(run_dir)
        if audit_status["status"] != "completed":
            note("Feature audit unavailable; see feature_audit/status.json. Analysis results are preserved.")
        (run_dir / "pipeline_status.json").write_text(
            json.dumps(
                {
                    "status": "completed"
                    if complete
                    else "completed_with_skips"
                    if successful_analyses
                    else "incomplete",
                    "exploration": summary,
                    "report_completed": report_ok,
                    "blocked_insufficient_evidence": sorted(k for k, v in block_reasons.items() if v == "insufficient_evidence"),
                    "blocked_no_features_selected": sorted(k for k, v in block_reasons.items() if v == "no_features_selected"),
                    "feature_audit": audit_status,
                    "unfinished_task_ids": unfinished,
                    "missing_trials": sorted(set(missing_trials)),
                    "final_validation": final_validation,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        checkpoint.finish()
        return 0 if successful_analyses else 1
    except asyncio.CancelledError:
        from memstara.pipeline.exploration import close_active_round
        from memstara.pipeline.paused_recovery import enabled as durable_pause
        from memstara.pipeline.board_reads import record_stop

        # A saved pause request selects resumable cancellation. Leave the checkpoint open for the
        # next process.
        if durable_pause(run_dir) and (run_dir / "pause.request").exists():
            # A service shutdown during an acknowledged pause is not user Stop.
            # Keep call receipts, tasks and checkpoint open for a fresh process.
            close_active_round(run_dir, "interrupted", "Paused execution preserved for Resume.")
            record_stop(run_dir, "paused", loop=_CURRENT_LOOP.get(), code="pause_preserved", run_tag=args.run_tag)
            raise
        # When controller ownership is lost, another controller may own the run. Follow this branch before normal cancellation cleanup.
        if ownership_lost():
            # Preserve unfinished checkpoint calls/phases: their effects must not
            # be blindly replayed. No database cleanup after losing ownership.
            close_active_round(run_dir, "interrupted", "Database execution ownership lost; saved results retained.")
            record_stop(
                run_dir, "interrupted", loop=_CURRENT_LOOP.get(), code="execution_ownership_lost", run_tag=args.run_tag
            )
            raise
        # When cancellation reaches this branch the controller still owns the run and can close the
        # attempt.
        if checkpoint:
            checkpoint.finish()
        close_active_round(run_dir, "interrupted", "Stopped by the user; this attempt was not completed.")
        record_stop(run_dir, "cancelled", loop=_CURRENT_LOOP.get(), code="execution_cancelled", run_tag=args.run_tag)
        await live_workers.close()
        (run_dir / "pipeline_status.json").write_text(json.dumps({"status": "cancelled"}), encoding="utf-8")
        try:
            state = await board_state(registry, args.run_tag)
            # Mark only tasks that were being processed at cancellation; finished tasks retain their
            # outcomes.
            for task in state["tasks"]:
                if task["status"] == "in_progress":
                    await call_board_tool(
                        registry,
                        "submit_result",
                        {
                            "task_id": task["task_id"],
                            "worker": task.get("claimed_by", ""),
                            "error": "Pipeline cancelled; completed stage results are preserved.",
                        },
                    )
        except Exception:
            note("Cancellation recorded; board cleanup could not complete. Inspect task state before resuming.")
        raise
    # Unexpected execution errors block the active round and propagate to the outer diagnostic
    # handler.
    except Exception as exc:
        from memstara.pipeline.exploration import close_active_round

        close_active_round(
            run_dir,
            "blocked",
            str(exc)
            if isinstance(exc, PipelineExecutionFailure)
            else f"Execution could not be verified ({type(exc).__name__}). Review run log.",
        )
        raise
    finally:
        await live_workers.close()
        # The trace files are written **inside finally.** Even if it dies partway or is
        # cut short with Ctrl-C, the record of the runs called up to that point has to
        # survive — a run that died is precisely the one worth retracing. It is written
        # before the tool servers are disconnected: what is read here is core's DB and has
        # nothing to do with the tool servers, but reversing the order would break quietly
        # the day somebody changes this to use a tool.
        try:
            # A process that lost ownership skips final trace writes to avoid competing with its
            # successor.
            n = 0 if ownership_lost() else await write_traces(run_dir)
            if n:
                print(
                    f"  {n} files in trace/ · runs.json — what the agents asked the "
                    f"tools and what they got back is in here"
                )
        except Exception as e:  # noqa: BLE001 - a failure to record must not wreck the run
            print(f"!! could not write the trace files: {type(e).__name__}: {e}", file=sys.stderr)

        # Success or failure, the four child processes are always cleaned up.
        # Release the controller's MCP connections as the execution leaves the run loop.
        await registry.disconnect_all()
# endregion
# ================= END OF CONTROLLER | Run the experiment =================


# region Queue recovery | Reclaim stale claims and retire exhausted tasks
async def reclaim_stalled(registry: MCPServerRegistry, run_tag: str, stale_after: int) -> int:
    """Put tasks nobody is working on back into the queue.

    An agent that finished without submitting leaves its task marked in_progress
    forever. Since retries are unlimited, these go back to waiting rather than being
    closed — that is the decision, and this is where it is enforced.

    **Only rows untouched for *stale_after* seconds.** Without that condition this
    reclaims work that is in progress right now, one second after it was claimed. A
    single driver mostly gets away with it, because it only calls this when it has
    nothing else to do — but "nothing waiting for me" and "nothing being worked on"
    are different statements, and the gap between them is where a stage that simply
    takes a long time gets its task yanked away mid-run. It then submits against a
    task somebody else has since claimed — which `submit_result` now refuses by name,
    provided both workers identified themselves when they claimed. That refusal turns
    a silent overwrite into a visible error; it does not make the reclaim above any
    less premature, so *stale_after* still has to be right.

    Returns:
        How many were returned to the queue. Zero means everything still in progress
        is young enough to be presumed alive — the caller should wait, not spin.
    """
    # This is the one place that touches the board directly. It does not go through the
    # window because this is not a worker's job but **the caretaker's** — it is not a
    # button to hand to anybody.
    conn = await asyncpg.connect(dsn())
    try:
        # Inspect the UPDATE condition here to see which stale claims qualify for another attempt.
        n = await conn.fetchval(
            """
            WITH returned AS (
                UPDATE memstara_blackboard
                -- claimed_by is released with claimed_at. Not for the next claimer's
                -- sake — claim_task overwrites the name anyway — but for the window
                -- in between, which is exactly the window somebody looks at when a
                -- run is behaving oddly. A row reading 'ready' while still naming a
                -- holder says two contradictory things at once, and this reclaim is
                -- the only thing that ever produces that state.
                SET status = 'ready', claimed_at = NULL, claimed_by = '',
                    updated_at = now()
                WHERE run_tag = $1 AND status = 'in_progress'
                  AND claimed_at IS NOT NULL
                  -- only what was claimed more than stale_after seconds ago. This line
                  -- is the safeguard.
                  AND claimed_at < now() - make_interval(secs => $2::double precision)
                RETURNING 1
            ) SELECT count(*) FROM returned
            """,
            run_tag,
            float(stale_after),
        )
    finally:
        await conn.close()
    # Return the number of claims actually reset by the SQL update so the scheduler knows whether
    # work reopened.
    return int(n)


async def give_up_on(task_ids: list[int]) -> list[int]:
    """Close tasks that will not succeed, so the board can drain.

    Retries were unlimited, which is defensible for a stage that fails on a hiccup and
    indefensible for one that fails on the same thing every time: the work loop's only
    exit is an empty board, so one such task keeps a run from ever reaching its report.
    Somebody has to decide "this will not work", and before this it was the person
    watching the console — which means an unattended run had no end.

    Failed, not deleted. The row is the only record of what was attempted, and the trial
    it belongs to is returned so the caller can report it as lost rather than let a
    shorter results table pass for a complete one.

    Args:
        task_ids: the board rows to close.

    Returns:
        The trial numbers those rows belonged to.
    """
    # It does not go through the window, for the same reason as reclaim_stalled — this is
    # the caretaker's job, not a button to hand to an agent.
    conn = await asyncpg.connect(dsn())
    try:
        # Changes to memstara_blackboard within this block commit together. An exception leaving
        # the block rolls them back.
        async with conn.transaction():
            from memstara.interpretation_fanout import aggregate

            # Find parent interpretation tasks before updating their branches so the parent summary
            # can be recalculated.
            parents = await conn.fetch(
                "SELECT DISTINCT evaluation->'interpretation_branch'->>'source_task_id' AS id "
                "FROM memstara_blackboard WHERE task_id=ANY($1::bigint[]) "
                "AND evaluation ? 'interpretation_branch'",
                task_ids,
            )
            # Lock affected interpretation parents in a consistent order before marking branches failed and updating their aggregate.
            for parent in sorted(int(p["id"]) for p in parents):
                await conn.execute("SELECT pg_advisory_xact_lock(72331, $1::integer)", parent)
            rows = await conn.fetch(
                """
                UPDATE memstara_blackboard
                   SET status = 'failed',
                       error  = CASE WHEN error = '' THEN 'gave up: too many retries'
                                     ELSE error END,
                       updated_at = now()
                 WHERE task_id = ANY($1::bigint[])
                   AND status IN ('ready', 'in_progress')
             RETURNING trial
                """,
                task_ids,
            )
            # Recompute each affected parent after its branch failures have been recorded in this
            # transaction.
            for parent in parents:
                await aggregate(conn, int(parent["id"]))
    finally:
        await conn.close()
    # Return trial IDs to the scheduler, which uses them to update its missing-trial list.
    return [r["trial"] for r in rows]
# endregion


# region Entry point | Read settings and acquire execution ownership
async def main() -> int:
    from memstara.control.history_gate import execution_guard, execution_files_guard
    from contextlib import ExitStack

    # The control service supplies this path before the full argument parser runs.
    # Read just the run directory here so the history guards cover the full command, including
    # argument validation.
    early = argparse.ArgumentParser(add_help=False)
    early.add_argument("--run-dir")
    execution, _ = early.parse_known_args()
    with execution_guard(), ExitStack() as leases:
        if execution.run_dir:
            leases.enter_context(execution_files_guard(execution.run_dir))
        return await _main()


async def _main() -> int:
    """The door in from the command line. Reads the arguments, checks them, takes the
    lock and calls run()."""
    # Resolve the selected project source before runtime initialization.
    # Shell injection is supported only in explicit environment mode.
    load_env()

    ap = argparse.ArgumentParser()
    # These identifiers associate a command-line execution with the pipeline shown in the UI.
    ap.add_argument("--pipeline-id", default="")
    ap.add_argument("--pipeline-name", default="")
    ap.add_argument("--evaluation", default="{}")
    ap.add_argument("--ml-overrides", default="{}", help="JSON: bounded user settings for selected ML models")
    ap.add_argument(
        "--ablate-okf", action="store_true", help="Disable OKF retrieval and mark the execution as an ablation"
    )
    ap.add_argument("--baseline-columns", default="[]", help="JSON array of fixed baseline predictor columns")
    ap.add_argument("--question", default="")
    # Trial count controls repetitions inside a wave. The combination scheduler below can override
    # it.
    ap.add_argument("--trials", type=int, default=3, help="how many hypotheses to seed per wave")
    ap.add_argument(
        "--continuous", action="store_true", help="repeat rounds until stopped or the question bank runs dry"
    )
    ap.add_argument(
        "--waves",
        type=int,
        default=1,
        help="how many question-then-investigate rounds; wave 2 onward reads "
        "the results of the one before it. This is a ceiling, not a "
        "target — see --stop-after-dry",
    )
    ap.add_argument(
        "--stop-after-dry",
        type=int,
        default=2,
        help="stop early after this many consecutive waves in which the "
        "question step produced no new question, so the wave would only "
        "re-run ones already banked. 0 never stops early (default 2)",
    )
    # Kept under this name although there is no curator agent any more: it is an
    # argument people already type and its meaning has not changed. Renaming it would
    # break every saved command line to make a flag agree with an implementation detail.
    ap.add_argument(
        "--no-curator",
        action="store_true",
        help="skip the question-writing call and use the built-in perspective list instead",
    )
    ap.add_argument("--y-column", default="outcome")
    # The user's chosen skill: one branch of the knowledge bundle, named the way the
    # bundle files it. This flag does not ask the agents to stay inside it — it sets
    # MEMSTARA_OKF_FIELDS, which the okf server reads and enforces on every search and
    # every read (src/memstara/mcp_servers/okf.py). Empty is the whole bundle, which is
    # how every run before this flag existed behaved.
    ap.add_argument(
        "--skill",
        default="",
        help="confine the knowledge bundle to one branch for this run, as front matter "
        'equalities: "terminus_kind=sud" or '
        '"mechanism_family=treatment-toxicity,terminus_kind=sud". Empty (the '
        "default) leaves the whole bundle readable",
    )
    ap.add_argument(
        "--provider", default="", choices=["anthropic", "azure_foundry", "openai", "openrouter", "local", "bedrock"]
    )
    # Model selection can use an explicit connection; stage-specific profiles are resolved after
    # parsing.
    ap.add_argument("--model", default="")
    ap.add_argument("--model-connection-id", default="")
    ap.add_argument(
        "--stage-models",
        default="{}",
        help="Optional JSON qwen/sonnet profiles: Sonnet for Explanation, Qwen for other stages",
    )
    ap.add_argument(
        "--controlled-comparison",
        default="{}",
        help="Optional fixed feature count and paired ML plan for matched comparisons",
    )
    # The run tag identifies this execution's rows in the board database.
    ap.add_argument("--run-tag", default=None, help="names this run on the board")
    ap.add_argument("--report-only", action="store_true", help="write the report from what has finished")
    ap.add_argument(
        "--stale-after",
        type=int,
        default=600,
        help="seconds a task may sit in_progress before it is presumed abandoned (default 600)",
    )
    ap.add_argument(
        "--max-attempts",
        type=int,
        default=5,
        help="give up on a task once it has come back this many extra times, mark it "
        "failed and go on without it. 0 retries forever, which means only a person "
        "watching can end a run whose task can never succeed (default 5)",
    )
    # How many workers of each claiming stage run at once.
    #
    # One flag per stage rather than a single --agents N, because the right number is not
    # the same for all three. A `data` worker spends its time in the model and in a CSV
    # slice; a second one genuinely doubles throughput. An `ml` worker ends in
    # train_and_score, which is a **sync** tool, and FastMCP calls sync tools straight on
    # the server's event loop (mcp/server/fastmcp/utilities/func_metadata.py:93-96) — so
    # two ml workers overlap their reasoning turns and their fits still run one after the
    # other. Rolling the three into one number would hide that.
    #
    # Default 1 everywhere: that is exactly the behaviour before this flag existed, so a
    # command line that does not mention them runs as it always did.
    # Create separate concurrency settings for each stage that claims tasks from the board.
    for stage_flag, what in (("data", "data"), ("ml", "ml"), ("interpret", "interpretation")):
        ap.add_argument(
            f"--{stage_flag}-agents",
            type=int,
            default=1,
            help=f"how many {what} workers claim from the board at once (default 1)",
        )
    ap.add_argument(
        "--hypothesis-agents",
        type=int,
        default=1,
        help="how many hypothesis workers seed the board at once. Each claims its own "
        "question out of the bank, so two never set out from one question (default 1; "
        "the floor plan is laid out for up to 3 and is not capped)",
    )
    # Expose skill selection for all five roles and translate the internal report name for CLI users.
    for stage_flag in ("hypothesis", "data", "ml", "interpreter", "report"):
        public_stage = "explanation" if stage_flag == "report" else stage_flag
        ap.add_argument(
            *(
                ["--playbook-explanation", "--playbook-report"]
                if stage_flag == "report"
                else [f"--playbook-{stage_flag}"]
            ),
            dest="playbook_explanation" if stage_flag == "report" else f"playbook_{stage_flag}",
            default={"interpreter": "shared-shap", "report": "shared-hiv"}.get(stage_flag, ""),
            help=f"a behavioural standard for the {public_stage} stage, named without the "
            f".md — the prompt must carry a {{{{playbook}}}} line to receive it "
            f"(default: the prompt as written)",
        )
    ap.add_argument(
        "--explanation-words",
        type=int,
        default=250,
        help="Target word count for each Explanation narrative (default 250)",
    )
    # The manual split flag selects the backend execution path for the configured manual split.
    ap.add_argument("--manual-split-backend", action="store_true", help="Execute the selected manual split directly")
    ap.add_argument("--combination-plan", default="", help="Frozen Cartesian skill schedule")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--run-dir", default=None)
    ap.add_argument("--hypothesis-mode", choices=("legacy", "matcher_no_feedback"))
    # Knowledge access and data mode are separate choices; a dataset experiment can run without OKF.
    ap.add_argument("--knowledge-mode", choices=("okf", "llm_only"), default="okf")
    ap.add_argument("--data-mode", choices=("dataset", "proposal"), default="dataset")
    ap.add_argument("--research-objective", default="")
    ap.add_argument("--research-input-id", default="", help="Saved user corpus, dataset and prediction target")
    # Retry options refer to positions and settings in the source execution. Resume reopens the same
    # execution.
    ap.add_argument("--start-loop", type=int, default=1, help="First ordinal in a new retry attempt")
    ap.add_argument("--retry-loops", default="", help="Original Loop ordinals selected for a new retry")
    ap.add_argument("--retry-source-run", default="", help="Original failed run retained as evidence")
    ap.add_argument("--retry-seed-schedule", default="", help="Recorded seed schedule from the retry source")
    ap.add_argument("--retry-experiment-policy", default="", help="Original scientific policy for a retry")
    ap.add_argument("--retry-skill-updates", default="", help="Recorded pending hypothesis version changes")
    ap.add_argument("--resume", action="store_true", help="Recover this execution from its durable checkpoint")
    args = ap.parse_args()
    # Starting beyond the first loop requires a source run that defines the preceding positions.
    if args.start_loop < 1 or (args.start_loop > 1 and not args.retry_source_run):
        ap.error("Starting after the first scheduled run requires an explicit retry source")
    # Validate a new combination schedule here; the resume branch below restores the saved settings.
    if args.combination_plan and not args.resume:
        from memstara.combinations import validate_plan

        try:
            schedule = json.loads(args.combination_plan)
            validate_plan(schedule)
            # Each scheduled combination/repetition is one loop with one internal trial.
            args.waves = schedule["total_loops"]
            args.trials = args.hypothesis_agents = args.interpret_agents = 1
            args.continuous = False
            # Resolve every scheduled skill before creating work so an unusable assignment fails
            # during startup.
            for stage, entries in schedule["skills"].items():
                for entry in entries:
                    load_prompt(f"board/{stage}", entry["id"])
        except (ValueError, KeyError, TypeError, OSError) as exc:
            ap.error(str(exc))
    if args.resume:
        from memstara.pipeline.checkpoint import Checkpoint

        if not args.run_dir:
            ap.error("--resume requires --run-dir")
        root = Path(args.run_dir).resolve()
        Checkpoint(root, resume=True)
        # Use the saved arguments as the source of truth for this run directory.
        saved = json.loads((root / "resume_arguments.json").read_text())
        if args.run_tag and args.run_tag != saved.get("run_tag"):
            ap.error("Resume run tag does not match the saved execution")
        # Resume restores the saved execution arguments after checking the requested run tag.
        args = argparse.Namespace(**saved)
        args.resume = True
        args.run_dir = str(root)
    if args.report_only and not getattr(args, "model_connection_id", ""):
        from memstara.pipeline.preparation import frozen_model_source

        # A report rebuild can recover its original model connection without asking the user to
        # select it again.
        original_models = frozen_model_source(args, Path(args.run_dir) if args.run_dir else Path("."))
        args.model_connection_id = (original_models or {}).get("model_connection_id", "")
    if getattr(args, "model_connection_id", ""):
        from memstara.model_connections import execution_environment

        # Resolve the selected model connection before agent provisioning or provider checks.
        selected_env = execution_environment(args.model_connection_id)
        for name in set(os.environ) - set(selected_env):
            os.environ.pop(name, None)
        os.environ.update(selected_env)
    if getattr(args, "research_input_id", ""):
        from memstara.research_inputs import prepare, activate, validate_skills

        try:
            books = chosen_playbooks(args)
            if args.combination_plan:
                books = {
                    stage: [item["id"] for item in entries]
                    for stage, entries in json.loads(args.combination_plan)["skills"].items()
                }
            # On resume reuse the stored research profile when available; otherwise resolve the saved
            # input selection.
            profile = getattr(args, "research_profile", None) if args.resume else None
            args.research_profile = profile or prepare(args.research_input_id)
            # Check the assigned skills against the selected research inputs before activating the profile.
            validate_skills(books, args.research_profile)
            activate(args.research_profile)
            research = args.research_profile["configuration"]
            # The selected research input supplies the prediction target and the knowledge/data modes
            # used by this run.
            args.y_column = research["target"]["column"] or "outcome"
            args.knowledge_mode, args.data_mode = research["knowledge_mode"], research["data_mode"]
            args.research_objective = research["target"]["description"]
        except (ValueError, OSError) as exc:
            ap.error(str(exc))
    args.data_mode = getattr(args, "data_mode", "dataset")
    args.knowledge_mode = getattr(args, "knowledge_mode", "okf")
    args.research_objective = getattr(args, "research_objective", "")
    # LLM-only mode also disables the OKF tools, regardless of how the flag was supplied.
    args.ablate_okf = args.ablate_okf or args.knowledge_mode == "llm_only"
    if not (args.resume or args.retry_source_run or args.report_only):
        from memstara.pipeline.stage_contracts import new_hypothesis_mode

        mode = new_hypothesis_mode("llm_only" if args.ablate_okf else args.knowledge_mode, args.data_mode)
        if args.data_mode == "dataset" and args.hypothesis_mode == "legacy":
            ap.error("The legacy dataset question writer is retired. Use matcher_no_feedback.")
        args.hypothesis_mode = mode
    # When recovering without an explicit mode, derive the default from whether this run uses a
    # dataset.
    elif getattr(args, "hypothesis_mode", None) is None:
        args.hypothesis_mode = "matcher_no_feedback" if args.data_mode == "dataset" else "legacy"
    from memstara.corpus_skills import corpus_profile

    if args.ablate_okf or args.data_mode == "proposal" or corpus_profile() != "general":
        from memstara.research_inputs import validate_skills

        try:
            books = chosen_playbooks(args)
            if args.combination_plan:
                books = {
                    stage: [item["id"] for item in entries]
                    for stage, entries in json.loads(args.combination_plan)["skills"].items()
                }
            validate_skills(
                books,
                getattr(args, "research_profile", None),
                knowledge_mode="llm_only" if args.ablate_okf else args.knowledge_mode,
            )
        except ValueError as exc:
            ap.error(str(exc))
    # Proposal-only runs have a research objective but no dataset columns for the matcher workflow.
    if args.data_mode == "proposal" and getattr(args, "hypothesis_mode", "legacy") == "matcher_no_feedback":
        ap.error("matcher_no_feedback requires a dataset")
    if args.data_mode == "proposal" and not args.research_objective:
        ap.error("Proposal mode requires --research-objective or a saved research objective")
    from memstara.stage_models import for_stage, deployment_profiles

    frozen_profiles = json.loads(args.stage_models) if isinstance(args.stage_models, str) else args.stage_models
    # Fresh executions may use deployment model defaults; recovered runs resolve their saved settings
    # below.
    if not frozen_profiles and not (args.resume or args.report_only):
        frozen_profiles = deployment_profiles()
        args.stage_models = json.dumps(frozen_profiles)
    if frozen_profiles:
        # Use the hypothesis profile for top-level model metadata while retaining the other role-
        # specific profiles.
        metadata_model = for_stage(frozen_profiles, "hypothesis")
        args.provider, args.model = metadata_model["provider"], metadata_model["model"]
    from memstara.evaluation import validate

    try:
        args.evaluation = json.dumps(validate(json.loads(args.evaluation)))
        from memstara.ml_configuration import validate_overrides

        # Validate user model overrides separately from the evaluation settings before saving either
        # configuration.
        overrides = validate_overrides(json.loads(getattr(args, "ml_overrides", "{}")))
        args.ml_overrides = json.dumps(overrides, allow_nan=False)
    except (ValueError, TypeError) as exc:
        ap.error(str(exc))
    # Capacity follows the configured hypotheses; single-role UI stays unchanged.
    # Raise downstream capacity to at least the configured hypothesis-worker count before validating
    # trial counts.
    args.data_agents = max(args.data_agents, args.hypothesis_agents)
    args.ml_agents = max(args.ml_agents, args.hypothesis_agents)
    if args.trials < args.hypothesis_agents:
        ap.error("trials must give every hypothesis at least one evaluation")

    # Rejected here rather than clamped. A run started with --data-agents 0 asked for
    # something specific; quietly turning it into 1 gives back a run that is not the one
    # that was asked for, and quietly turning it into 0 workers hangs on a board that
    # never empties.
    bad = [
        f"--{s}-agents={getattr(args, f'{s}_agents')}"
        for s in ("hypothesis", "data", "ml", "interpret")
        if getattr(args, f"{s}_agents") < 1
    ]
    if bad:
        ap.error("a stage needs at least one worker: " + ", ".join(bad))

    # The skill is read here, before Postgres is touched or a server is started, so a
    # mistyped branch costs a second rather than a provisioned run. It is then written
    # into the environment the tool servers inherit — the same route
    # AGENTIC_OKF_BUNDLE_DIR already takes to the okf child.
    #
    # Written **unconditionally**, so that the flag is the whole answer: with a value
    # left over in a shell or in .env, an unflagged run would otherwise be confined to a
    # branch that nothing on screen and nothing in the run directory mentions.
    if args.skill:
        try:
            parse_field_filter(args.skill)
        except ValueError as e:
            ap.error(f"--skill {args.skill!r}: {e}")
    # The OKF child process receives the validated field selection through its environment.
    os.environ["MEMSTARA_OKF_FIELDS"] = args.skill

    # The playbooks are read here for the same reason, and it buys more: `load_prompt`
    # refuses a playbook whose stage has no `{{playbook}}` line, so a stage that cannot
    # receive a standard says so now rather than provisioning an agent that quietly
    # works to no standard at all. Reading is the check — the result is thrown away and
    # read again at provisioning, which costs a few kilobytes and keeps one loader.
    for stage, stage_books in chosen_playbooks(args).items():
        for book in stage_books:
            try:
                load_prompt(f"board/{stage}", book)
            except (OSError, ValueError) as e:
                ap.error(f"--playbook-{stage} {book!r}: {e}")
        # When more than one skill is supplied, check whether the role supports assigning skills by
        # worker slot.
        if len(stage_books) > 1:
            # Two ways to write more than one name and only one of them is a request.
            # Both are refused here rather than at provisioning, where the first agent
            # would already exist and the extra names would go quietly unused — the same
            # failure `load_prompt` is checked for above, one layer out.
            if stage not in ("hypothesis", "interpreter"):
                ap.error(
                    f"--playbook-{stage} takes one name and was given {len(stage_books)} "
                    f"({', '.join(stage_books)}). Only the hypothesis stage runs a worker per "
                    f"standard; the other four run one agent however many workers claim "
                    f"from the board, so a second name there would never be read."
                )
            count = args.hypothesis_agents if stage == "hypothesis" else args.interpret_agents
            if len(stage_books) != count:
                ap.error(
                    f"--playbook-{stage} has {len(stage_books)} names and its worker count "
                    f"is {count}. Give one name per worker, or one name "
                    f"for all of them — pairing them by position is the whole point, and "
                    f"there is no order in which {len(stage_books)} standards fit "
                    f"{args.hypothesis_agents} workers that someone would not have to guess at."
                )

    # If the prerequisites are missing it ends **without doing anything.** Stopping
    # before the start leaves the board cleaner than dying halfway through.
    #
    # `--report-only` does not use the outcome column. It only reads and tidies what has
    # already finished, so it never opens the dataset. Check the outcome column anyway
    # and the default `outcome` blocks **the very path meant for rescuing an interrupted
    # run** — the means of rescue failing only when rescue is needed.
    if args.resume or args.report_only:
        from memstara.pipeline.preparation import frozen_model_source
        from memstara.stage_models import resolve_run_profiles

        # Reconstruct model profiles from the saved source before checking provider configuration.
        frozen_profiles = resolve_run_profiles(
            args.stage_models,
            recovering=True,
            frozen=frozen_model_source(args, Path(args.run_dir) if args.run_dir else Path(".")),
        )
    # This is the last environment check before acquiring ownership and starting the controller.
    problems = await check_environment(
        provider=args.provider,
        stage_models=frozen_profiles or None,
        y_column="" if args.report_only or args.data_mode == "proposal" else args.y_column,
        use_okf=not args.ablate_okf,
        use_data=args.data_mode == "dataset",
        prepare_matcher=not args.report_only,
        run_dir=Path(args.run_dir) if args.run_dir else None,
    )
    if problems:
        if args.run_dir:
            from memstara.pipeline.failures import record_startup_failure

            # Persist preflight failures for the UI even though the agent loop never started.
            record_startup_failure(Path(args.run_dir), problems)
        print("Environment is not ready:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1

    started = datetime.now()
    # If no run name is given, one is made from the clock. This name is what ties the
    # sheets on the board together.
    # An explicit run tag wins; otherwise generate one for the new execution.
    args.run_tag = args.run_tag or started.strftime("board_%Y%m%dT%H%M%S")
    if args.ablate_okf and not args.run_tag.endswith("_ablate_okf"):
        args.run_tag += "_ablate_okf"
    # A caller may provide a run directory. Otherwise create one under the configured output root.
    run_dir = (
        Path(args.run_dir)
        if args.run_dir
        else new_run_dir(f"board_{args.trials}trials", started.strftime("%Y-%m-%dT%H%M%S"))
    )
    run_dir.mkdir(parents=True, exist_ok=True)

    # CLI and report-only runs are visible to the same controller as UI launches.
    from memstara.control.recovery import identity, save_record

    # Keep an existing service-created control record when a managed execution starts.
    if not (run_dir / "control_record.json").exists():
        save_record(
            {
                "run_tag": args.run_tag,
                "run_dir": str(run_dir.resolve()),
                "skill": args.skill,
                "pid": os.getpid(),
                "started": started.isoformat(timespec="seconds"),
                "process_identity": identity(os.getpid()),
                "report_only": args.report_only,
                "pipeline_id": args.pipeline_id or None,
            }
        )

    # Whatever is printed to the screen is left in console.log as well.
    with tee_console(run_dir / "console.log", append=args.resume):
        try:
            # Refuse to be the second driver on this tag. Held for the whole run and
            # released with the connection, so a killed process leaves nothing behind.
            # Two of them once ran at the same time, taking each other's sheets, and the
            # board ended up scrambled.
            from memstara.pipeline.run_ownership import record_health

            async with run_lock(
                args.run_tag,
                on_lost=lambda reason: record_interruption(run_dir, reason),
                on_health=lambda value: record_health(run_dir, value),
            ):
                if args.resume:
                    (run_dir / "infrastructure_status.json").unlink(missing_ok=True)
                    from memstara.pipeline.checkpoint import atomic_json

                    atomic_json(
                        run_dir / "pipeline_status.json",
                        {"status": "running", "resumed": True, "report_completed": False},
                    )
                    record = json.loads((run_dir / "control_record.json").read_text())
                    # On resume the process can change while the run tag stays the same. Record the new owner.
                    if record.get("pid") != os.getpid():
                        record = {k: v for k, v in record.items() if k not in ("exit_code", "ended")}
                        record.update(pid=os.getpid(), process_identity=identity(os.getpid()))
                        save_record(record)
                    (run_dir / "pause.request").unlink(missing_ok=True)
                # The run lock is held across this await. Step into run() here to follow one complete experiment.
                return await run(args, run_dir)
        except RunOwnershipLost:
            record_interruption(run_dir, "execution_ownership_lost")
            print(
                "Execution interrupted by database connection loss; saved results and checkpoints are retained.",
                file=sys.stderr,
            )
            return 75
        except RunLockCleanupError:
            # Record a lock cleanup problem separately from a scientific stage failure.
            return record_cleanup_warning(run_dir)
        except BoardBusy as e:
            # Somebody is already running under this name.
            from memstara.pipeline.board_reads import record_stop

            record_stop(run_dir, "startup_rejected", code="execution_already_owned", run_tag=args.run_tag)
            print(f"\n{e}", file=sys.stderr)
            return 2
        except Exception as exc:
            from memstara.evaluation import DataQualityError
            import traceback
            from memstara.pipeline.board_reads import exception_details, record_stop
            from datetime import UTC

            # Preserve the failure location without serializing locals, credentials,
            # tool arguments or patient records into diagnostics.
            (run_dir / "failure_frames.json").write_text(
                json.dumps(
                    {
                        "error_type": type(exc).__name__,
                        "at": datetime.now(UTC).isoformat(),
                        "run_tag": args.run_tag,
                        "loop": _CURRENT_LOOP.get(),
                        "last_recorded_call": (
                            {
                                k: _CALLS[-1].get(k)
                                for k in ("run_id", "loop", "stage", "status", "started_at", "ended_at")
                            }
                            if _CALLS
                            else None
                        ),
                        "frames": [
                            {"file": frame.filename, "line": frame.lineno, "function": frame.name}
                            for frame in traceback.extract_tb(exc.__traceback__)
                        ],
                        "exceptions": exception_details(exc),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            message = (
                str(exc)
                if isinstance(exc, (DataQualityError, PipelineExecutionFailure))
                else "Pipeline could not safely continue; inspect failure_frames.json for nested causes "
                "and board_read_events.jsonl for tool attempts and timing."
            )
            from memstara.pipeline.failures import read_failure

            original_failure = read_failure(run_dir) or {}
            message = original_failure.get("message", message)
            incident = record_stop(
                run_dir,
                "failed",
                loop=_CURRENT_LOOP.get(),
                stage=original_failure.get("stage"),
                code=original_failure.get("code", type(exc).__name__),
                error=exc,
                run_tag=args.run_tag,
            )
            (run_dir / "pipeline_status.json").write_text(
                json.dumps(
                    {
                        "status": "failed",
                        "error_type": type(exc).__name__,
                        "message": message,
                        "diagnostics_file": "failure_frames.json",
                        "diagnostics_history": "stop_events.jsonl",
                        "incident_id": incident["event_id"],
                        "controller_loop": _CURRENT_LOOP.get(),
                        **{k: original_failure[k] for k in ("code", "stage", "loop") if k in original_failure},
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            print(f"Pipeline failed ({type(exc).__name__}): {message}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            # The board is a database; whatever was written stays written. Say what to
            # do next rather than leaving a bare traceback.
            from memstara.pipeline.board_reads import record_stop

            record_stop(
                run_dir, "interrupted", loop=_CURRENT_LOOP.get(), code="keyboard_interrupt", run_tag=args.run_tag
            )
            print("\n\ninterrupted. the board is still there.")
            print("  see the state:  python -m memstara.blackboard --show")
            print(f"  report only:    python -m memstara.pipeline.board --report-only --run-tag {args.run_tag}")
            return 130
        finally:
            # Reconcile the run directory with the experiment registry on exit so the service can report its durable outcome.
            if (run_dir / "config.json").exists():
                from memstara.experiment_registry import reconcile

                try:
                    # Synchronize the final on-disk outcome before the service can continue the batch.
                    synced = await reconcile(run_dir)
                    if not synced:
                        # Preserve scientific completion, but stop batch continuation
                        # until durable evidence can be reconciled successfully.
                        raise RuntimeError("Experiment registry is pending; reconcile before the next execution")
                except Exception as exc:
                    from memstara.pipeline.board_reads import record_stop

                    record_stop(
                        run_dir,
                        "reconciliation_failed",
                        loop=_CURRENT_LOOP.get(),
                        code="experiment_registry_reconcile_failed",
                        error=exc,
                        run_tag=args.run_tag,
                    )
                    raise
# endregion


if __name__ == "__main__":
    # asyncio.run drives main() to the end, and its return value (0/1/2/130) becomes the
    # exit code.
    raise SystemExit(asyncio.run(main()))
