"""A single dataset-blind tool conversation, checkpointed at each model and tool boundary."""

import json
import logging
from dataclasses import dataclass, field
from functools import partial

import asyncpg

from memstara.combinations import task_books
from memstara.pipeline.blind_matching import handoff, process_pending, score_concept
from memstara.pipeline.final_feature_review import check_input_size, review_candidates
from memstara.pipeline.failures import PipelineExecutionFailure
from memstara.pipeline.run_ownership import RunOwnershipLost
from memstara.pipeline.hypothesis_storage import open_exploration, register_proposals


class ExplorationInterrupted(RuntimeError):
    """This replicate can resume using its saved conversation and matches."""

    def __init__(self, stage, message):
        super().__init__(message)
        self.stage = stage


@dataclass
class ExplorationWave:
    tasks: dict[int, int] = field(default_factory=dict)
    failures: dict[int, dict] = field(default_factory=dict)
    no_task_reasons: dict[int, str] = field(default_factory=dict)
    no_task_details: dict[int, str] = field(default_factory=dict)


async def explore_wave(connect, root, plan, wave, trials, *, previous_failures=None, **options):
    result = ExplorationWave()
    for trial in trials:
        previous = (previous_failures or {}).get(str(trial), {})
        resume_database = previous.get("stage") == "database"
        for attempt in range(1, 4):
            conn = None
            try:
                conn = await connect()
                task = await explore(conn, root, plan, wave, trial, resume_database=resume_database,
                                     no_task_reasons=result.no_task_reasons, no_task_details=result.no_task_details, **options)
                if task is not None:
                    result.tasks[trial] = task
                break
            except ExplorationInterrupted as exc:
                result.failures[trial] = {"stage": exc.stage, "reason": str(exc)}
                break
            except (
                OSError,
                asyncpg.PostgresConnectionError,
                asyncpg.CannotConnectNowError,
                asyncpg.InterfaceError,
            ) as exc:
                if conn is not None and not conn.is_closed() and not isinstance(exc, asyncpg.PostgresConnectionError):
                    raise
                from memstara.pipeline.board_reads import record_stop

                record_stop(
                    root,
                    "exploration_database_disconnected",
                    stage="database",
                    loop=wave + 1,
                    trial=trial,
                    attempt=attempt,
                    error=exc,
                    run_tag=plan["run_tag"],
                )
                if attempt == 3:
                    result.failures[trial] = {"stage": "database", "reason": type(exc).__name__, "attempts": attempt}
            finally:
                if conn is not None and not conn.is_closed():
                    try:
                        await conn.close()
                    except (OSError, asyncpg.PostgresConnectionError) as exc:
                        # asyncpg aborts a failed close. The completed transaction is already durable.
                        logging.getLogger(__name__).warning(
                            "Trial %s: database close failed (%s)", trial, type(exc).__name__
                        )
    return result


def tool(name, description, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


TEXT = {"type": "string"}
STRINGS = {"type": "array", "items": TEXT}
ORIGIN = {
    "type": "object",
    "properties": dict.fromkeys(("concept", "packet_id", "source_id", "evidence_quote"), TEXT),
    "required": ["concept", "packet_id", "source_id", "evidence_quote"],
}
PROPOSAL = {
    "type": "object",
    "properties": {
        "predictor_concepts": STRINGS,
        "rationale": TEXT,
        "source_ids": STRINGS,
        "okf_tags": STRINGS,
        "concept_origins": {"type": "array", "items": ORIGIN},
    },
    "required": ["predictor_concepts", "rationale", "source_ids", "okf_tags", "concept_origins"],
}
LIST_DOMAINS = tool("okf_list_domains", "List available OKF domains.", {})
BROWSE_ARGUMENTS = {"domain": TEXT, "offset": {"type": "integer"}, "text_offset": {"type": "integer"}}


def proposal_contract(plan):
    if plan.get("hypothesis_policy", {}).get("concept_registration_tool") == "register_concepts":
        return "register_concepts", "proposals"
    return "propose_questions", "questions"


def proposal_tool(schema, instructions, name="register_concepts", field="proposals"):
    return tool(name, instructions, {field: {"type": "array", "items": schema, "minItems": 1}}, [field])


PROPOSE = proposal_tool(PROPOSAL, "Register one or more source-grounded concept proposals.")
SUBMIT = tool("submit_to_matcher", "Submit registered concepts for matching. Returns a receipt.",
              {"concept_ids": {"type": "array", "items": {"type": "integer"}, "minItems": 1}}, ["concept_ids"])
TOOLS = [LIST_DOMAINS, tool("okf_browse", "Read and cite OKF source packets.", BROWSE_ARGUMENTS), PROPOSE, SUBMIT]
SEARCHABLE_OKF_TOOLS = [
    LIST_DOMAINS,
    tool("okf_search", "Find OKF documents by clinical topic in titles, descriptions and tags. "
         "Open a hit with okf_browse using its id as source_id before citing it.",
         {"queries": TEXT, "domain": TEXT}, ["queries"]),
    tool("okf_browse", "Read an exact source_id from search or page through a domain. "
         "Use its packet_id and exact source text as proposal evidence.",
         {**BROWSE_ARGUMENTS, "source_id": TEXT}),
    PROPOSE, SUBMIT,
]


def path_citation_tools():
    from copy import deepcopy

    schema = deepcopy(PROPOSAL)
    origin = schema["properties"]["concept_origins"]["items"]
    fields = ["packet_id", "source_id", "path_id", "reason"]
    origin["properties"]["path_citations"] = {
        "type": "array", "items": {"type": "object", "properties": dict.fromkeys(fields, TEXT), "required": fields}
    }
    origin["required"].append("path_citations")
    propose = proposal_tool(schema, "Register concept proposals. Cite each KG path you used from "
                           "visible_paths in okf_browse with its packet_id, source_id, path_id and reason. "
                           "Include all cited source IDs in source_ids. Supply an empty path_citations "
                           "array if you used only the source text.")
    return [propose if t is PROPOSE else t for t in SEARCHABLE_OKF_TOOLS]


PATH_CITATION_TOOLS = path_citation_tools()
FINAL_FEATURE_TOOL = tool(
    "submit_final_features", "Submit the final input columns. When columns is empty, explain why in exclusion_reason.",
    {"columns": STRINGS, "exclusion_reason": TEXT}, ["columns"],
)


GENERAL_KNOWLEDGE_PROPOSAL = {
    "type": "object",
    "properties": {"predictor_concepts": STRINGS, "rationale": TEXT},
    "required": ["predictor_concepts", "rationale"],
    "additionalProperties": False,
}
GENERAL_KNOWLEDGE_TOOLS = [
    proposal_tool(GENERAL_KNOWLEDGE_PROPOSAL, "Register concepts with a general-knowledge rationale."),
    SUBMIT,
]


def exploration_tools(plan):
    policy = plan.get("hypothesis_policy", {})
    if plan.get("no_knowledge_condition"):
        tools = GENERAL_KNOWLEDGE_TOOLS
    elif policy.get("concept_path_citations"):
        tools = PATH_CITATION_TOOLS
    elif policy.get("okf_topic_search"):
        tools = SEARCHABLE_OKF_TOOLS
    else:
        tools = TOOLS
    name, field = proposal_contract(plan)
    if name == "register_concepts":
        return tools
    # Frozen prompts and pending calls from earlier runs use the original schema.
    restored = []
    for entry in tools:
        fn = entry["function"]
        if fn["name"] == "register_concepts":
            schema = fn["parameters"]["properties"]["proposals"]["items"]
            entry = proposal_tool(schema, fn["description"], name, field)
        restored.append(entry)
    return restored


REJECTED_TOOL_ARGUMENTS = "Tool arguments were rejected. Correct them and try again."


async def model_turn(plan, messages, *, tools=None):
    from motoro.schemas.agent import ModelConfig
    from memstara.pipeline.motoro_transport import SingleAttemptLLMService
    from memstara.pipeline.llm import request_scope
    from memstara.stage_models import deployment_profiles, for_stage

    config = ModelConfig(**for_stage(plan.get("stage_models") or deployment_profiles(), "hypothesis"))
    with request_scope(config.model):
        # Keep blank responses in the audit trail, but omit empty assistant turns on provider replay.
        history = [m for m in messages if m["role"] != "assistant" or m.get("tool_calls") or (m.get("content") or "").strip()]
        if tools is not None:
            check_input_size(config.model, history, tools)
        else:
            tools = exploration_tools(plan)
        result = await SingleAttemptLLMService().complete_with_tools(config, history, tools, max_retries=0)
    if result.record.failure_reason:
        correction = "Reissue the tool call using all required arguments in its schema."
        name, field = proposal_contract(plan)
        if name in result.record.failure_reason:
            correction = f"Reissue {name} with a nonempty {field} array and all required proposal fields."
        return {
            "correction": correction,
            "role": "assistant",
            "content": REJECTED_TOOL_ARGUMENTS,
            "invalid_arguments": True,
            "usage_record": result.record.model_dump(mode="json", exclude={"failure_reason"}),
        }
    calls = [
        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
        for c in result.tool_calls
    ]
    return {
        "role": "assistant",
        "content": result.text,
        "usage_record": result.record.model_dump(mode="json"),
        **({"tool_calls": calls} if calls else {}),
    }


async def dispatch(conn, run, plan, wave, name, args, read_okf):
    if name in {"okf_list_domains", "okf_browse", "okf_search"}:
        if plan.get("no_knowledge_condition"):
            return {"error": "OKF tools are unavailable for this replicate"}
        if (name == "okf_search" or "source_id" in args) and not plan.get("hypothesis_policy", {}).get("okf_topic_search"):
            return {"error": "Topic search and direct lookup are unavailable for this frozen exploration"}
        if name == "okf_search" and (not isinstance(args.get("queries"), str) or not args["queries"].strip()):
            return {"error": "Supply a nonempty topic in queries"}
        arguments = {**args, "origin_wave": wave} if name == "okf_browse" else args
        try:
            return await read_okf(name, arguments)
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            # The surrounding transaction retains this pending tool call for resume.
            raise ExplorationInterrupted("okf", f"{name} failed ({type(exc).__name__})") from exc
    registration, field = proposal_contract(plan)
    if name == registration:
        return await register_proposals(conn, plan, wave, str(run["registration_writer"]), args[field])
    if name == "submit_to_matcher":
        ids = args["concept_ids"]
        if not ids or any(type(i) is not int for i in ids):
            return {"error": "Supply registered concept IDs"}
        found = await conn.fetch(
            """UPDATE memstara_hypothesis_concepts SET match_requested=TRUE
            WHERE exploration_id=$1 AND concept_id=ANY($2::bigint[]) RETURNING concept_id""",
            run["exploration_id"],
            ids,
        )
        if {r["concept_id"] for r in found} != set(ids):
            raise ValueError("Unknown concept ID for this replicate")
        return {"accepted": True}
    return {"error": "Unknown exploration tool"}


async def save_state(conn, eid, state):
    await conn.execute(
        "UPDATE memstara_hypothesis_explorations SET resume_state=$2 WHERE exploration_id=$1",
        eid,
        json.dumps(state),
    )


async def process_tool(conn, run, state, plan, wave, read_okf):
    pending = state["pending"]
    messages = state["messages"]
    call = pending[0]
    fn = call["function"]
    async with conn.transaction():
        try:
            async with conn.transaction():
                result = await dispatch(conn, run, plan, wave, fn["name"], json.loads(fn["arguments"]), read_okf)
        except (ValueError, KeyError, TypeError):
            result = {"error": "Invalid arguments or concept reference for this exploration"}
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
        pending.pop(0)
        if fn["name"] == "submit_to_matcher" and result.get("accepted"):
            state["requested_work"] = True
        await save_state(conn, run["exploration_id"], state)


async def process_model_turn(conn, eid, state, turns, plan, ask):
    messages = state["messages"]
    # Older checkpoints can end at this same rejected call. A tool retry needs a user turn.
    if messages[-1] == {"role": "assistant", "content": REJECTED_TOOL_ARGUMENTS}:
        messages.append({"role": "user", "content": "Reissue the tool call using all required arguments in its schema."})
    state["awaiting_turn"] = turns + 1
    turns = await conn.fetchval(
        """UPDATE memstara_hypothesis_explorations SET model_turns=model_turns+1, resume_state=$2
        WHERE exploration_id=$1 RETURNING model_turns""",
        eid,
        json.dumps(state),
    )
    try:
        response = await ask(plan, messages)
    except Exception as exc:
        from memstara.pipeline.failures import retryable_model_error, provider_error_details

        attempts = state.get("model_failures", 0) + 1
        retryable = retryable_model_error(exc) or isinstance(exc, (ConnectionError, TimeoutError))
        retry = attempts < 3 and turns < 15 and retryable
        state["model_failures"] = attempts if retry else 0
        state.pop("awaiting_turn")
        reason = type(exc).__name__
        history = [{"stage": "model", "turn": turns, "reason": reason, **provider_error_details(exc)}]
        await conn.execute(
            """UPDATE memstara_hypothesis_explorations SET technical_error=$2,
            error_history=error_history || $3::jsonb, resume_state=$4 WHERE exploration_id=$1""",
            eid,
            reason,
            json.dumps(history),
            json.dumps(state),
        )
        if retry:
            return turns
        raise ExplorationInterrupted("model", f"Model request interrupted ({reason})") from exc
    state.pop("model_failures", None)
    state.pop("awaiting_turn")
    if usage := response.pop("usage_record", None):
        state.setdefault("model_calls", {})[str(turns)] = usage
    invalid = response.pop("invalid_arguments", False)
    correction = response.pop("correction", None)
    messages.append(response)
    if invalid and correction:
        messages.append({"role": "user", "content": correction})
    state["pending"] = list(response.get("tool_calls", []))
    state["finished"] = not state["pending"] and not invalid
    await save_state(conn, eid, state)
    return turns


async def completion_reason(conn, eid, state, turns, plan):
    """Require a registered concept or an explicit, recorded abstention."""
    if await conn.fetchval(
        "SELECT EXISTS(SELECT FROM memstara_hypothesis_concepts WHERE exploration_id=$1)", eid
    ):
        return "agent_finished" if state.get("finished") else "turn_limit"

    messages = state["messages"]
    last = messages[-1]
    content = (last.get("content") or "").strip()
    prefix = "INSUFFICIENT_EVIDENCE:"
    if last["role"] == "assistant" and content.startswith(prefix) and content[len(prefix):].strip():
        return "insufficient_evidence"
    if turns >= 15:
        return "turn_limit_without_proposal"
    retries = state.get("completion_retries", 0)
    if retries >= 2:
        return "ended_without_proposal"
    name, field = proposal_contract(plan)
    messages.append({
        "role": "user",
        "content": (
            f"No proposal was registered. Use {name} with a nonempty {field} array "
            "using the permitted knowledge for this run. If it cannot support a proposal, reply "
            "INSUFFICIENT_EVIDENCE: followed by what you examined and why it cannot support one."
        ),
    })
    state.update(finished=False, completion_retries=retries + 1)
    await save_state(conn, eid, state)
    return None


async def explore(
    conn,
    root,
    plan,
    wave,
    trial,
    *,
    ask=model_turn,
    select_features=None,
    read_okf=None,
    wait=None,
    review=None,
    score=None,
    resume_database=False,
    no_task_reasons=None,
    no_task_details=None,
):
    from memstara.pipeline.no_knowledge import scope

    plan = scope(plan, wave)
    eid = await open_exploration(conn, plan["run_tag"], root, plan.get("combination_plan"), trial + 1)
    # A dropped database session releases ownership. Concurrent resumes read the winner's durable state.
    await conn.execute("SELECT pg_advisory_lock(-$1::bigint)", eid)
    try:
        run = await conn.fetchrow("SELECT * FROM memstara_hypothesis_explorations WHERE exploration_id=$1", eid)
        if run["data_task_id"]:
            return run["data_task_id"]
        if resume_database:
            # Only a deliberate recovery reopens an exhausted reservation with no acknowledged commit.
            await conn.execute(
                """UPDATE memstara_hypothesis_concepts SET attempts=0
                WHERE exploration_id=$1 AND status='pending' AND attempts>=3""",
                eid,
            )
        turns = run["model_turns"]
        state = json.loads(run["resume_state"])
        books = task_books(plan, trial).get("hypothesis") or [""]
        book = books[trial % len(books)]
        definition = plan["prompts"].get(f"board/blind_exploration:{book}")
        if definition:
            system = definition["system_prompt"]
        elif plan.get("no_knowledge_condition"):
            raise ValueError("Missing frozen No Knowledge exploration prompt")
        else:
            system = plan["prompts"][f"board/question:{book}"]["system_prompt"] + (
                "\nFor this exploration submit each registered concept ID to submit_to_matcher, then "
                "continue reading OKF and registering new concepts. Finish with a text response."
            )
        state.setdefault(
            "messages",
            [
                {
                    "role": "system",
                    "content": system,
                },
                {
                    "role": "user",
                    "content": json.dumps({"target": plan["y_column"], "objective": plan.get("question")}),
                },
            ],
        )

        allowed = {row["column"] for row in plan["feature_context"]["features"]} - {plan["y_column"]}
        if policy := plan.get("feature_selection_policy"):
            allowed.intersection_update(policy["eligible_features"])
        # Earlier snapshots used a fixed 0.70 floor for every concept.
        minimum = plan["hypothesis_policy"].get("minimum_cosine_similarity", 0.70)
        # Historical policies without a cap accepted every eligible predictor.
        limit = plan["hypothesis_policy"].get("max_matches_per_concept")
        scorer = score or partial(score_concept, minimum=minimum, limit=limit)
        recover_errors = bool(run["technical_error"])
        while not run["exploration_finished"]:
            if wait:
                await wait()
            if state.get("requested_work"):
                if not await process_pending(conn, eid, allowed, requested_only=True, resume=recover_errors, score=scorer):
                    raise ExplorationInterrupted("matcher", "Matching interrupted before the next model turn")
                recover_errors = False
                del state["requested_work"]
                await save_state(conn, eid, state)
            pending = state.get("pending", [])
            if pending:
                await process_tool(conn, run, state, plan, wave, read_okf)
                continue
            if state.get("awaiting_turn"):
                state.setdefault("interrupted_turns", []).append(state.pop("awaiting_turn"))
                await save_state(conn, eid, state)
            if state.get("finished") or turns >= 15:
                reason = await completion_reason(conn, eid, state, turns, plan)
                if reason is None:
                    continue
                await conn.execute(
                    """UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                    stop_reason=$2 WHERE exploration_id=$1""",
                    eid,
                    reason,
                )
                break
            turns = await process_model_turn(conn, eid, state, turns, plan, ask)
        if not await process_pending(conn, eid, allowed, resume=recover_errors, score=scorer):
            raise ExplorationInterrupted("matcher", "Matching interrupted before data handoff")
        if review and run["final_feature_review"] is None:
            await review(conn, eid, plan, wave)
        if plan["hypothesis_policy"].get("final_feature_review") and run["final_feature_review"] is None:
            if wait:
                await wait()
            try:
                await review_candidates(conn, eid, plan, book, select_features or model_turn, FINAL_FEATURE_TOOL)
            except ValueError as exc:
                await conn.execute(
                    """UPDATE memstara_hypothesis_explorations SET technical_error=$2,
                       error_history=error_history || $3::jsonb WHERE exploration_id=$1""",
                    eid, str(exc), json.dumps([{"stage": "final_feature_review", "error": str(exc)}]),
                )
                raise ExplorationInterrupted("final_feature_review", str(exc)) from exc
        task = await handoff(conn, eid, plan, trial)
        if task is None and no_task_reasons is not None:
            outcome = await conn.fetchrow(
                "SELECT stop_reason, final_feature_review FROM memstara_hypothesis_explorations WHERE exploration_id=$1", eid
            )
            no_task_reasons[trial] = outcome["stop_reason"]
            if no_task_details is not None and outcome["stop_reason"] == "no_features_selected":
                decision = json.loads(outcome["final_feature_review"])
                count = len(decision["input"]["candidates"])
                reason = decision.get("exclusion_reason") or "No agent explanation was recorded."
                no_task_details[trial] = f"Selected 0 of {count} candidate features. {reason}"
        return task
    finally:
        if not conn.is_closed():
            await conn.execute("SELECT pg_advisory_unlock(-$1::bigint)", eid)
