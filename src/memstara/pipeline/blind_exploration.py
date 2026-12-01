"""A single dataset-blind tool conversation, checkpointed at each model and tool boundary."""

import json
import logging
from dataclasses import dataclass, field
from functools import partial

import asyncpg

from memstara.combinations import task_books
from memstara.pipeline import concept_path_review, source_discovery
from memstara.pipeline.blind_matching import handoff, process_pending, score_concept
from memstara.pipeline.final_feature_review import check_input_size, review_candidates
from memstara.pipeline.failures import PipelineExecutionFailure
from memstara.pipeline.run_ownership import RunOwnershipLost
from memstara.pipeline.hypothesis_storage import open_exploration, register_proposals

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")
_blind_exploration_no_knowledge_text = guidance_document("hypothesis_agent/instructions/blind_exploration_no_knowledge")
_final_feature_review_text = guidance_document("hypothesis_agent/instructions/final_feature_review")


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
LIST_DOMAINS = tool("okf_list_domains", _guidance_text("list_available_okf_domains"), {})
BROWSE_ARGUMENTS = {"domain": TEXT, "offset": {"type": "integer"}, "text_offset": {"type": "integer"}}


def proposal_contract(plan):
    if plan.get("hypothesis_policy", {}).get("concept_registration_tool") == "register_concepts":
        return "register_concepts", "proposals"
    return "propose_questions", "questions"


def proposal_tool(schema, instructions, name="register_concepts", field="proposals"):
    return tool(name, instructions, {field: {"type": "array", "items": schema, "minItems": 1}}, [field])


PROPOSE = proposal_tool(PROPOSAL, _guidance_text("register_one_or_more_source_grounded"))
TOOLS = [
    LIST_DOMAINS,
    tool("okf_browse", _guidance_text("read_and_cite_okf_source_packets"), BROWSE_ARGUMENTS),
    PROPOSE,
]
SEARCHABLE_OKF_TOOLS = [
    LIST_DOMAINS,
    tool(
        "okf_search",
        _guidance_text("find_okf_documents_by_clinical_topic"),
        {"queries": TEXT, "domain": TEXT},
        ["queries"],
    ),
    tool("okf_browse", _guidance_text("read_an_exact_source_id_from"), {**BROWSE_ARGUMENTS, "source_id": TEXT}),
    PROPOSE,
]


def path_citation_tools(*, review=False, require_assessment=False):
    from copy import deepcopy

    schema = deepcopy(PROPOSAL)
    origin = schema["properties"]["concept_origins"]["items"]
    fields = ["packet_id", "source_id", "path_id", "reason"]
    origin["properties"]["path_citations"] = {
        "type": "array", "items": {"type": "object", "properties": dict.fromkeys(fields, TEXT), "required": fields}
    }
    origin["required"].append("path_citations")
    instructions = _guidance_text("register_concept_proposals_cite_each_kg")
    if review:
        group = {"packet_id": TEXT, "source_id": TEXT, "path_ids": STRINGS, "reason": TEXT}
        origin["properties"]["path_review"] = {
            "type": "object", "required": ["declaration", "excluded"],
            "properties": {
                "declaration": {"type": "string", "enum": ["reviewed", "none_reviewed"]},
                "excluded": {"type": "array", "items": {"type": "object", "properties": group, "required": list(group)}},
            },
        }
        origin["required"].append("path_review")
        if require_assessment:
            instructions += " " + _guidance_text("declare_none_reviewed_only_when_no")
        else:
            instructions += " " + _guidance_text("declare_none_reviewed_if_you_did")
        instructions += " " + _guidance_text("otherwise_declare_reviewed_and_record_each")
    propose = proposal_tool(schema, instructions)
    return [propose if t is PROPOSE else t for t in SEARCHABLE_OKF_TOOLS]


PATH_CITATION_TOOLS = path_citation_tools()
PATH_REVIEW_TOOLS = path_citation_tools(review=True)
GRAPH_ASSESSMENT_TOOLS = path_citation_tools(review=True, require_assessment=True)
PREDICTION_EDGE_SEARCH = tool(
    "okf_search_prediction_edges",
    _guidance_text("find_a_phrase_in_source_or"),
    {"query": TEXT, "offset": {"type": "integer"}},
    ["query"],
)
SOURCE_SEARCH_TOOLS = [
    tool(
        "okf_search_literature",
        _guidance_text("search_study_metadata_and_full_text"),
        {"queries": TEXT, "offset": {"type": "integer"}},
        ["queries"],
    ),
    tool(
        "okf_search_addiction_kb",
        _guidance_text("search_existing_addictionkb_metadata_full_text"),
        {"queries": TEXT, "offset": {"type": "integer"}},
        ["queries"],
    ),
    tool(
        "okf_search_link_predictions",
        _guidance_text("search_predicted_edge_endpoints_hits_and"),
        {"query": TEXT, "offset": {"type": "integer"}, "document_offset": {"type": "integer"}},
        ["query"],
    ),
]


def typed_source_tools(policy):
    tools = []
    for group, name in source_discovery.SEARCH.items():
        key = "query" if group == "predicted_edges" else "queries"
        fields = {key: {"type": "array", "items": TEXT, "minItems": 1}, "offset": {"type": "integer"}}
        if group == "predicted_edges":
            fields["document_offset"] = {"type": "integer"}
        tools.append(tool(name, _guidance_text("search_this_collection_separately_for_each"), fields, [key]))
        fields = {"source_id": TEXT, "text_offset": {"type": "integer"}}
        if group != "literature":
            fields["path_id"] = TEXT
        tools.append(
            tool(source_discovery.READ[group], _guidance_text("open_a_search_hit_from_this"), fields, ["source_id"])
        )
    fields = {"packet_id": TEXT, "reason": TEXT}
    if policy.get("candidate_retention") == source_discovery.EXPLORATORY:
        fields["reason_code"] = {"type": "string", "enum": list(source_discovery.UNUSED_REASONS)}
    tools.append(tool("record_unused_row", _guidance_text("explain_why_this_row_has_no"), fields, list(fields)))
    return tools


SOURCE_SEARCH_NAMES = {t["function"]["name"] for t in SOURCE_SEARCH_TOOLS}
FINAL_FEATURE_TOOL = tool(
    "submit_final_features",
    _final_feature_review_text("submit_the_final_input_columns_when"),
    {"columns": STRINGS, "exclusion_reason": TEXT},
    ["columns"],
)


GENERAL_KNOWLEDGE_PROPOSAL = {
    "type": "object",
    "properties": {"predictor_concepts": STRINGS, "rationale": TEXT},
    "required": ["predictor_concepts", "rationale"],
    "additionalProperties": False,
}
GENERAL_KNOWLEDGE_TOOLS = [
    proposal_tool(GENERAL_KNOWLEDGE_PROPOSAL, _blind_exploration_no_knowledge_text("register_concepts_with_a_general_knowledge")),
]


def exploration_tools(plan):
    policy = plan.get("hypothesis_policy", {})
    if plan.get("no_knowledge_condition"):
        tools = GENERAL_KNOWLEDGE_TOOLS
    elif group := plan.get("_discovery_group"):
        browse = next(t for t in SEARCHABLE_OKF_TOOLS if t["function"]["name"] == "okf_browse")
        searches = [t for t in SOURCE_SEARCH_TOOLS if group == "all" or t["function"]["name"] == source_discovery.SEARCH[group]]
        schema = {
            "type": "object",
            "properties": {**dict.fromkeys(("concept", "packet_id", "source_id", "rationale", "evidence_quote"), TEXT),
                           "path_ids": STRINGS, "outcome_evidence_status": {"type": "string",
                           "enum": list(source_discovery.OUTCOME_EVIDENCE)}},
            "required": ["concept", "packet_id", "source_id", "rationale"],
        }
        registration = proposal_tool(schema, _guidance_text("register_a_candidate_using_a_concise"))
        tools = [browse, *searches, registration]
        if policy.get("source_followup") == source_discovery.TYPED_READ:
            tools = typed_source_tools(policy)
            if not plan.get("_registration_gaps"):
                tools.append(registration)
        if group == "all":
            description = (
                _guidance_text("draw_one_unseen_paper_one_existing")
                if policy.get("random_read") == source_discovery.PER_SOURCE
                else _guidance_text("draw_one_unseen_item_uniformly_from")
            )
            draw = tool("okf_read_random", description, {})
            tools = [*tools, draw] if plan.get("_draw_number") else [draw]
            if plan.get("_registration_decision"):
                tools = [registration]
        elif policy.get("random_read") == source_discovery.RANDOM_READ:
            first = not plan.get("_draw_number")
            draw = tool(
                "okf_read_random",
                _guidance_text("draw_unseen_items_from_diverse_topics"),
                {} if first else {"count": {"type": "integer", "minimum": 1, "maximum": 5}},
            )
            tools = [draw] if first else [*tools, draw]
    elif policy.get("concept_path_review") == concept_path_review.VERSION:
        tools = GRAPH_ASSESSMENT_TOOLS
        if policy.get("source_specific_search"):
            tools = [t for t in tools if t["function"]["name"] != "okf_search"] + SOURCE_SEARCH_TOOLS
        elif policy.get("prediction_edge_search"):
            tools = [*tools, PREDICTION_EDGE_SEARCH]
    elif policy.get("concept_path_review"):
        tools = PATH_REVIEW_TOOLS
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


REJECTED_TOOL_ARGUMENTS = _guidance_text("tool_arguments_were_rejected_correct_them")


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
        correction = _guidance_text("reissue_the_tool_call_using_all")
        name, field = proposal_contract(plan)
        if name in result.record.failure_reason:
            correction = _guidance_text("reissue_with_a_nonempty_array_and").format(name=name, field=field)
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
    random_session = (plan.get("_discovery_group") and not plan.get("no_knowledge_condition")
                      and plan["hypothesis_policy"].get("random_read") in (source_discovery.RANDOM_READ, *source_discovery.SHARED))
    if random_session and not plan["_draw_number"] and name != "okf_read_random":
        return {"error": _guidance_text("begin_with_okf_read_random")}
    if name == "okf_read_random":
        if not random_session:
            return {"error": _guidance_text("random_reading_is_unavailable_for_this")}
        if plan["_discovery_group"] == "all" and args:
            return {"error": _guidance_text("use_okf_read_random_with_no")}
        if set(args) - ({"count"} if plan["_draw_number"] else set()):
            return {"error": _guidance_text("the_first_draw_has_no_arguments")}
        try:
            return await read_okf(name, {**args, "collection": plan["_discovery_group"], "origin_wave": wave,
                                  "pipeline": run["pipeline_number"], "replicate": run["replicate"],
                                  "draw_number": plan["_draw_number"], "seen": plan["_read_items"]})
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            raise ExplorationInterrupted("okf", _guidance_text("random_okf_read_failed")) from exc
    typed = (random_session and plan["_discovery_group"] == "all"
             and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ)
    if name == "record_unused_row" and typed:
        packet = args.get("packet_id")
        reason = args.get("reason")
        if packet not in plan["_review_rows"] or not isinstance(reason, str) or not reason.strip():
            return {
                "error": _guidance_text("copy_a_packet_id_from_an"),
                "open_rows": [
                    {"packet_id": key, "source_id": row["source_id"], "path_id": row["path_id"]}
                    for key, row in plan["_review_rows"].items()
                    if not row.get("concept_ids") and not row.get("unused_reason")
                ],
            }
        if plan["_review_rows"][packet].get("concept_ids"):
            return {"error": _guidance_text("this_row_already_has_a_registered")}
        decision = {"packet_id": packet, "unused_reason": reason.strip()}
        if plan["hypothesis_policy"].get("candidate_retention") == source_discovery.EXPLORATORY:
            code = args.get("reason_code")
            if code not in source_discovery.UNUSED_REASONS:
                return {"error": _guidance_text("register_plausible_named_candidates_with_outcome")}
            decision["reason_code"] = code
        return decision
    if name in source_discovery.READ.values():
        if not typed:
            return {"error": _guidance_text("this_execution_does_not_enable_source")}
        try:
            return await read_okf(name, {**args, "origin_wave": wave})
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            raise ExplorationInterrupted(
                "okf", _guidance_text("failed").format(name=name, error_type=type(exc).__name__)
            ) from exc
    if typed and name == "okf_browse":
        return {"error": _guidance_text("use_the_source_specific_reader")}
    if typed and name in SOURCE_SEARCH_NAMES:
        topics = args.get("query" if name == source_discovery.SEARCH["predicted_edges"] else "queries")
        if not isinstance(topics, list) or not topics or any(not isinstance(t, str) or not t.strip() for t in topics):
            return {"error": _guidance_text("supply_one_nonempty_list_with_one")}
    if name in SOURCE_SEARCH_NAMES or name in {"okf_list_domains", "okf_browse", "okf_search", "okf_search_prediction_edges"}:
        if plan.get("no_knowledge_condition"):
            return {"error": _guidance_text("okf_tools_are_unavailable_for_this")}
        group = plan.get("_discovery_group")
        if group:
            allowed = SOURCE_SEARCH_NAMES if group == "all" else {source_discovery.SEARCH[group]}
            if name != "okf_browse" and name not in allowed:
                return {"error": _guidance_text("search_only_the_collection_assigned_to")}
            if name == "okf_browse":
                args = {**args, "collection": group}
        separate = plan.get("hypothesis_policy", {}).get("source_specific_search")
        if name in SOURCE_SEARCH_NAMES and not separate:
            return {"error": _guidance_text("source_specific_searches_are_unavailable_for")}
        if separate and name in {"okf_search", "okf_search_prediction_edges"}:
            return {"error": _guidance_text("use_the_source_specific_search_for")}
        if name == "okf_search_prediction_edges" and not plan.get("hypothesis_policy", {}).get("prediction_edge_search"):
            return {"error": _guidance_text("prediction_edge_search_is_unavailable_for")}
        if (name == "okf_search" or "source_id" in args) and not plan.get("hypothesis_policy", {}).get("okf_topic_search"):
            return {"error": _guidance_text("topic_search_and_direct_lookup_are")}
        if name == "okf_search" and (not isinstance(args.get("queries"), str) or not args["queries"].strip()):
            return {"error": _guidance_text("supply_a_nonempty_topic_in_queries")}
        arguments = {**args, "origin_wave": wave} if name == "okf_browse" else args
        try:
            return await read_okf(name, arguments)
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            # The surrounding transaction retains this pending tool call for resume.
            raise ExplorationInterrupted(
                "okf", _guidance_text("failed").format(name=name, error_type=type(exc).__name__)
            ) from exc
    registration, field = proposal_contract(plan)
    if name == registration:
        if gaps := plan.get("_registration_gaps"):
            return {"error": _guidance_text("finish_source_reading_before_registering_concepts"), "remaining": gaps}
        proposals = args[field]
        if group := plan.get("_discovery_group"):
            proposals = [source_discovery.proposal(entry, group) for entry in proposals]
        return await register_proposals(conn, plan, wave, str(run["registration_writer"]), proposals)
    return {"error": _guidance_text("unknown_exploration_tool")}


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
            result = {"error": _guidance_text("invalid_arguments_or_concept_reference_for")}
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
        if "draw_number" in state and "packet_id" in result and fn["name"] in {"okf_browse", "okf_read_random", *source_discovery.READ.values()}:
            seen = set(state["read_items"])
            for doc in result["documents"]:
                if source_discovery.classify(doc["id"], doc.get("document_type", "")) == "literature":
                    seen.add(doc["id"])
                else:
                    seen.update(doc["id"] + "#" + path["path_id"] for path in doc["visible_paths"])
            state["read_items"] = sorted(seen)
            if fn["name"] == "okf_read_random":
                state["draw_number"] += 1
        if "source_followup" in state:
            source_discovery.record_followup(state["source_followup"], fn["name"], result)
        if (plan["hypothesis_policy"].get("read_each_before_registration") and fn["name"] == "register_concepts"
                and result.get("registered")):
            state["first_registration_complete"] = True
            state.pop("registration_decision", None)
        review_rows = plan.get("_review_rows", {})
        if fn["name"] == "record_unused_row" and "unused_reason" in result:
            row = review_rows[result["packet_id"]]
            row["unused_reason"] = result["unused_reason"]
            if "reason_code" in result:
                row["reason_code"] = result["reason_code"]
        if review_rows and fn["name"] == "register_concepts" and result.get("registered"):
            proposals = json.loads(fn["arguments"])["proposals"]
            for accepted in result["registered"]:
                row = review_rows.get(proposals[accepted["proposal_index"]].get("packet_id"))
                if row is not None:
                    row.pop("unused_reason", None)
                    row.pop("reason_code", None)
                    row["concept_ids"] = sorted(set(row.get("concept_ids", [])) | set(accepted["concept_ids"]))
        pending.pop(0)
        await save_state(conn, run["exploration_id"], state)


async def process_model_turn(conn, eid, state, turns, plan, ask):
    messages = state["messages"]
    # Older checkpoints can end at this same rejected call. A tool retry needs a user turn.
    if messages[-1] == {"role": "assistant", "content": REJECTED_TOOL_ARGUMENTS}:
        messages.append({"role": "user", "content": _guidance_text("reissue_the_tool_call_using_all")})
    state["awaiting_turn"] = turns + 1
    turns = await conn.fetchval(
        """UPDATE memstara_hypothesis_explorations SET model_turns=model_turns+1, resume_state=$2
        WHERE exploration_id=$1 RETURNING model_turns""",
        eid,
        json.dumps(state),
    )
    try:
        response = await ask(plan, messages[state.get("source_start", 0):])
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
    if not plan.get("no_knowledge_condition") and plan.get("hypothesis_policy", {}).get("prediction_edge_review"):
        gap = concept_path_review.prediction_review_gap(messages)
        if gap:
            if turns >= 15:
                return "turn_limit_without_proposal"
            messages.append({"role": "user", "content": gap})
            state["finished"] = False
            await save_state(conn, eid, state)
            return None
    prefix = "INSUFFICIENT_EVIDENCE:"
    if last["role"] == "assistant" and content.startswith(prefix) and content[len(prefix):].strip():
        return "insufficient_evidence"
    if turns >= 15:
        return "turn_limit_without_proposal"
    retries = state.get("completion_retries", 0)
    if retries >= 2:
        return "ended_without_proposal"
    name, field = proposal_contract(plan)
    messages.append(
        {
            "role": "user",
            "content": (_guidance_text("no_proposal_was_registered_use_with").format(name=name, field=field)),
        }
    )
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
        if not definition:
            raise ValueError("Missing frozen concept exploration prompt")
        system = definition["system_prompt"]
        pooled = plan["hypothesis_policy"].get("source_discovery") in source_discovery.SHARED
        independent = (not plan.get("no_knowledge_condition") and
                       plan.get("hypothesis_policy", {}).get("source_discovery") in (source_discovery.VERSION, *source_discovery.SHARED))
        if (not independent and not plan.get("no_knowledge_condition")
                and plan["hypothesis_policy"].get("concept_path_review") == concept_path_review.VERSION):
            system += "\n\n" + concept_path_review.GRAPH_EXPLORATION
            if plan["hypothesis_policy"].get("prediction_edge_search"):
                system += " " + _guidance_text("before_registering_concepts_search_prediction_edges")
            if plan["hypothesis_policy"].get("prediction_edge_review"):
                system += " " + _guidance_text("explore_predictions_early_before_settling_on")
            if plan["hypothesis_policy"].get("source_specific_search"):
                system += " " + _guidance_text("use_okf_search_literature_for_studies")
        if independent and "messages" not in state:
            state.update(messages=[], source_results={})
            if not pooled and plan["hypothesis_policy"].get("random_read") != source_discovery.RANDOM_READ:
                focus = " ".join([book, plan["y_column"], plan.get("question") or ""])
                overview = await read_okf("okf_source_overview", {"focus": focus})
                if not all(k in overview.get("sources", {}) for k in source_discovery.SEARCH):
                    raise ExplorationInterrupted("okf", "Could not load independent discovery sources")
                state["source_overview"] = overview["sources"]
            source_discovery.begin(state, system, plan, "all" if pooled else next(iter(source_discovery.SEARCH)), turns)
            await save_state(conn, eid, state)
        if "messages" not in state:
            initial = {"target": plan["y_column"], "objective": plan.get("question")}
            if (not plan.get("no_knowledge_condition")
                    and plan.get("hypothesis_policy", {}).get("pre_search_overview") == "three_sources_v1"):
                focus = " ".join([book, plan["y_column"], plan.get("question") or ""])
                overview = await read_okf("okf_source_overview", {"focus": focus})
                if not isinstance(overview.get("sources"), dict):
                    raise ExplorationInterrupted("okf", "Could not load the pre-search OKF sources")
                initial["okf_overview"] = overview["sources"]
                system += " " + _guidance_text("before_choosing_your_first_search_terms")
            state["messages"] = [{"role": "system", "content": system},
                                 {"role": "user", "content": json.dumps(initial, ensure_ascii=False)}]
            await save_state(conn, eid, state)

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
            if independent:
                plan = {**plan, "_discovery_group": state["source_group"],
                        "_draw_number": state.get("draw_number", 0), "_read_items": state.get("read_items", [])}
            if independent and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ:
                if plan["hypothesis_policy"].get("read_each_before_registration"):
                    plan["_registration_gaps"] = ([] if state.get("first_registration_complete") else
                                                  source_discovery.search_read_gaps(state["source_followup"]))
                plan["_review_rows"] = {packet: row for entry in state["source_followup"].values()
                                        for packet, row in entry["row_reviews"].items()}
                if (turns == 14 and not state.get("pending") and not state.get("finished")
                        and not state.get("registration_decision") and not state.get("first_registration_complete")
                        and not source_discovery.search_read_gaps(state["source_followup"])):
                    state["registration_decision"] = True
                    state["messages"].append(
                        {"role": "user", "content": _guidance_text("final_turn_register_plausible_concepts_from")}
                    )
                plan["_registration_decision"] = state.get("registration_decision", False)
            pending = state.get("pending", [])
            if pending:
                await process_tool(conn, run, state, plan, wave, read_okf)
                continue
            if state.get("awaiting_turn"):
                state.setdefault("interrupted_turns", []).append(state.pop("awaiting_turn"))
                await save_state(conn, eid, state)
            if independent:
                group = state["source_group"]
                spent = turns - state["source_turn_start"]
                budget = 15 if pooled else 5
                if spent >= budget or state.get("finished"):
                    local = state["messages"][state["source_start"]:]
                    gaps = source_discovery.followup_gaps(state.get("source_followup", {}))
                    required = source_discovery.search_read_gaps(state.get("source_followup", {}))
                    if gaps and (required or (spent < budget - 1 and not state.get("row_reminder_sent"))):
                        if spent >= budget:
                            reason = "source_followup_incomplete"
                            state["source_results"][group] = {"turns": spent, "stop_reason": reason, "missing": gaps}
                            await conn.execute("""UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                                               stop_reason=$2, resume_state=$3 WHERE exploration_id=$1""",
                                               eid, reason, json.dumps(state))
                            break
                        if not required:
                            state["row_reminder_sent"] = True
                        state["messages"].append({"role": "user", "content": ". ".join(gaps) + "."})
                        state["finished"] = False
                        await save_state(conn, eid, state)
                        continue
                    ids = [cid for msg in local if msg["role"] == "tool"
                           for entry in json.loads(msg["content"]).get("registered", [])
                           for cid in entry["concept_ids"]]
                    if not ids and spent < budget and not state.get("discovery_reminded"):
                        local_reason = _guidance_text("register_any_discovered_candidate_now_even")
                        if group == "all" and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ:
                            state["registration_decision"] = True
                            local_reason += " " + _guidance_text("decide_using_the_sources_already_read")
                        state["messages"].append({"role": "user", "content": local_reason})
                        state.update(finished=False, discovery_reminded=True)
                        await save_state(conn, eid, state)
                        continue
                    state["source_results"][group] = {"turns": spent, "concept_ids": list(dict.fromkeys(ids)),
                        "stop_reason": "turn_limit" if spent >= budget else "agent_finished"}
                    if gaps:
                        state["source_results"][group]["unresolved_row_reviews"] = gaps
                    remaining = [] if pooled else [k for k in source_discovery.SEARCH if k not in state["source_results"]]
                    if remaining:
                        state.pop("discovery_reminded", None)
                        source_discovery.begin(state, system, plan, remaining[0], turns)
                        await save_state(conn, eid, state)
                        continue
                    reason = "agent_finished" if any(v["concept_ids"] for v in state["source_results"].values()) else "ended_without_proposal"
                    await conn.execute("""UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                                       stop_reason=$2, resume_state=$3 WHERE exploration_id=$1""",
                                       eid, reason, json.dumps(state))
                    break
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
        followup_result = state.get("source_results", {}).get("all", {})
        if followup_result.get("stop_reason") == "source_followup_incomplete":
            if no_task_reasons is not None:
                no_task_reasons[trial] = "source_followup_incomplete"
            if no_task_details is not None:
                no_task_details[trial] = ". ".join(followup_result["missing"])
            return None
        plan.pop("_discovery_group", None)
        # The controller calls the matcher after exploration so that candidate column
        # names cannot influence which concepts the hypothesis agent proposes next.
        if not await process_pending(conn, eid, allowed, resume=recover_errors, score=scorer):
            raise ExplorationInterrupted("matcher", "Matching interrupted before data handoff")
        if review and run["final_feature_review"] is None:
            await review(conn, eid, plan, wave)
        if plan["hypothesis_policy"].get("final_feature_review") and run["final_feature_review"] is None:
            if wait:
                await wait()
            try:
                # The hypothesis agent now selects features from one deduplicated list
                # of candidate columns across all registered concepts.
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
