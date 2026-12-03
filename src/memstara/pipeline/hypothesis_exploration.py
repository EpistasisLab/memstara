# To trace how this module is used, follow its import in board.py and
# ../../../scripts/test_live_okf_origins.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_source_extraction.py and
# ../../../tests/test_okf_bundle_surface.py.
"""Run hypothesis exploration for each replicate. Discover concepts without dataset columns,
then match the registered concepts and review the candidate feature names."""

import json
import logging
from dataclasses import dataclass, field
from functools import partial

import asyncpg

from memstara.combinations import task_books
from memstara.pipeline import concept_path_review, empty_selection, source_discovery
from memstara.pipeline.blind_matching import handoff, process_pending, score_concept
from memstara.pipeline.final_feature_review import check_input_size, review_candidates
from memstara.pipeline.failures import PipelineExecutionFailure
from memstara.pipeline.run_ownership import RunOwnershipLost
from memstara.pipeline.hypothesis_storage import open_exploration, register_proposals


# How to follow one replicate
# board.py calls explore_wave(), which opens a database connection and calls explore().
# Start at explore() for the sequence; the helpers above it implement individual steps.
#
# During discovery, process_model_turn() asks the model what to do next via Motoro.
# A response can request several tools. process_tool() executes one pending call
# at a time and saves its result before the next model turn. dispatch() routes OKF
# reads to the server and concept registration to Memstara's database code.
#
# After discovery, explore() checks the recorded outcome before starting matching.
# It passes the exploration ID to process_pending(), which looks up the registered
# concepts. Final feature selection precedes the handoff
# to a blackboard data task. An interruption can resume from the saved state.
class ExplorationInterrupted(RuntimeError):
    """This replicate can resume using its saved conversation and matches."""

    def __init__(self, stage, message):
        super().__init__(message)
        self.stage = stage


# The board receives a per-trial outcome: a data task ID, an interruption,
# or the reason a completed exploration produced no data task.
@dataclass
class ExplorationWave:
    tasks: dict[int, int] = field(default_factory=dict)
    failures: dict[int, dict] = field(default_factory=dict)
    no_task_reasons: dict[int, str] = field(default_factory=dict)
    no_task_details: dict[int, str] = field(default_factory=dict)


# For a worked input to explore_wave(), see test_no_proposal_requires_resolution in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
async def explore_wave(connect, root, plan, wave, trials, *, previous_failures=None, **options):
    # A connection failure can be retried with a fresh session. A model or tool
    # interruption is recorded against its trial so the wave can report it.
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


# Build the function signature sent to the model. The implementation that
# handles a request with this name lives in dispatch() or the final review.
def tool(name, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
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
LIST_DOMAINS = tool("okf_list_domains", {})
BROWSE_ARGUMENTS = {"domain": TEXT, "offset": {"type": "integer"}, "text_offset": {"type": "integer"}}


# Use the registration name and argument key expected by the saved experiment.
def proposal_contract(plan):
    if plan.get("hypothesis_policy", {}).get("concept_registration_tool") == "register_concepts":
        return "register_concepts", "proposals"
    return "propose_questions", "questions"


# A single registration request can contain several proposals.
def proposal_tool(schema, name="register_concepts", field="proposals"):
    return tool(name, {field: {"type": "array", "items": schema, "minItems": 1}}, [field])


PROPOSE = proposal_tool(PROPOSAL)
TOOLS = [LIST_DOMAINS, tool("okf_browse", BROWSE_ARGUMENTS), PROPOSE]
SEARCHABLE_OKF_TOOLS = [
    LIST_DOMAINS,
    tool("okf_search",
         {"queries": TEXT, "domain": TEXT}, ["queries"]),
    tool("okf_browse",
         {**BROWSE_ARGUMENTS, "source_id": TEXT}),
    PROPOSE,
]


# Copy the base schema so experiments that require graph citations or recorded
# exclusions can use stricter arguments without changing other runs.
def path_citation_tools(*, review=False):
    from copy import deepcopy

    schema = deepcopy(PROPOSAL)
    origin = schema["properties"]["concept_origins"]["items"]
    fields = ["packet_id", "source_id", "path_id", "reason"]
    origin["properties"]["path_citations"] = {
        "type": "array", "items": {"type": "object", "properties": dict.fromkeys(fields, TEXT), "required": fields}
    }
    origin["required"].append("path_citations")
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
    propose = proposal_tool(schema)
    return [propose if t is PROPOSE else t for t in SEARCHABLE_OKF_TOOLS]


PATH_CITATION_TOOLS = path_citation_tools()
PATH_REVIEW_TOOLS = path_citation_tools(review=True)
GRAPH_ASSESSMENT_TOOLS = PATH_REVIEW_TOOLS
PREDICTION_EDGE_SEARCH = tool(
    "okf_search_prediction_edges",
    {"query": TEXT, "offset": {"type": "integer"}}, ["query"],
)
SOURCE_SEARCH_TOOLS = [
    tool("okf_search_literature",
         {"queries": TEXT, "offset": {"type": "integer"}}, ["queries"]),
    tool("okf_search_addiction_kb",
         {"queries": TEXT, "offset": {"type": "integer"}}, ["queries"]),
    tool("okf_search_link_predictions",
         {"query": TEXT, "offset": {"type": "integer"}, "document_offset": {"type": "integer"}}, ["query"]),
]


# Build separate search and read signatures for papers, graph paths and
# predicted edges. A read identifies the evidence a proposal can cite.
def typed_source_tools(policy):
    tools = []
    for group, name in source_discovery.SEARCH.items():
        key = "query" if group == "predicted_edges" else "queries"
        fields = {key: {"type": "array", "items": TEXT, "minItems": 1}, "offset": {"type": "integer"}}
        if group == "predicted_edges":
            fields["document_offset"] = {"type": "integer"}
        tools.append(tool(name, fields, [key]))
        fields = {"source_id": TEXT, "text_offset": {"type": "integer"}}
        if group != "literature":
            fields["path_id"] = TEXT
        tools.append(tool(source_discovery.READ[group], fields, ["source_id"]))
    if policy.get("prediction_leads") == source_discovery.PREDICTION_LEADS:
        tools.append(tool(source_discovery.DISCOVER_LEADS, {"focus": TEXT, "offset": {"type": "integer", "minimum": 0}}))
    fields = {"packet_id": TEXT, "reason": TEXT}
    if policy.get("candidate_retention") == source_discovery.EXPLORATORY:
        fields["reason_code"] = {"type": "string", "enum": list(source_discovery.UNUSED_REASONS)}
    tools.append(tool("record_unused_row",
                      fields, list(fields)))
    return tools


SOURCE_SEARCH_NAMES = {t["function"]["name"] for t in SOURCE_SEARCH_TOOLS}
# The final selection call receives this tool after concept matching.
FINAL_FEATURE_TOOL = tool(
    "submit_final_features",
    {"columns": STRINGS, "exclusion_reason": TEXT,
     "excluded_candidate_groups": {"type": "array", "items": {
         "type": "object", "properties": {"columns": STRINGS, "reason": TEXT,
             "category": {"type": "string", "enum": list(empty_selection.CATEGORIES)}},
         "required": ["columns", "reason", "category"]}}}, ["columns"],
)


GENERAL_KNOWLEDGE_PROPOSAL = {
    "type": "object",
    "properties": {"predictor_concepts": STRINGS, "rationale": TEXT},
    "required": ["predictor_concepts", "rationale"],
    "additionalProperties": False,
}
GENERAL_KNOWLEDGE_TOOLS = [
    proposal_tool(GENERAL_KNOWLEDGE_PROPOSAL),
]


# Choose which outstanding graph or prediction row needs a decision this turn.
def active_row_review(plan):
    if plan.get("hypothesis_policy", {}).get("source_candidate_extraction") and plan.get("_registration_gaps"):
        # Complete required searches/reads before restricting actions to a single row.
        return {}, None, None
    lead = plan.get("_lead_review", {})
    if lead.get("status") in ("choose_row", "opened"):
        return lead, "okf_read_predicted_edge", "prediction_lead"
    return plan.get("_graph_review", {}), "okf_read_graph_path", "existing_graph"


# Build the menu for this turn from the frozen policy and discovery progress.
# For example, a first draw, an outstanding read, and a decision about an
# opened row can each expose a different set of functions.
# For a worked input to exploration_tools(), see test_discovery_without_outcome_evidence in
# ../../../tests/integration/test_okf_provenance_matrix.py.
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
        registration = proposal_tool(schema)
        tools = [browse, *searches, registration]
        if policy.get("source_followup") == source_discovery.TYPED_READ:
            tools = typed_source_tools(policy)
            if not plan.get("_registration_gaps"):
                tools.append(registration)
        # In a shared session, the opening draw and any pending row decision narrow
        # the menu before the model can choose its next action.
        if group == "all":
            draw = tool("okf_read_random", {})
            tools = [*tools, draw] if plan.get("_draw_number") else [draw]
            if plan.get("_registration_decision"):
                tools = [registration]
            if (policy.get("source_candidate_extraction") and plan.get("_draw_number")
                    and plan.get("_registration_gaps")):
                names = {gap["pending_tool"] for gap in plan["_registration_gaps"]}
                return [t for t in typed_source_tools(policy) if t["function"]["name"] in names]
            review, reader, _ = active_row_review(plan)
            if review.get("status") == "choose_row":
                return [tool(reader, {key: {"type": "string", "enum": sorted({
                    row[key] for row in review["rows"]})} for key in ("source_id", "path_id")},
                    ["source_id", "path_id"])]
            if (policy.get("existing_graph_review") == source_discovery.GRAPH_COMPARISON
                    and review.get("status") == "opened" and plan.get("_registration_gaps")):
                pending_names = {gap["pending_tool"] for gap in plan["_registration_gaps"]}
                return [t for t in tools if t["function"]["name"] in pending_names]
            if review.get("status") == "opened" and not plan.get("_registration_gaps"):
                registration["function"]["parameters"]["properties"][proposal_contract(plan)[1]]["items"] = {
                    **schema, "properties": {**schema["properties"],
                        "packet_id": {"type": "string", "enum": [review["packet_id"]]},
                        "source_id": {"type": "string", "enum": [review["source_id"]]}}}
                receipt = plan.get("_review_rows", {}).get(review["packet_id"], {})
                if receipt.get("evidence_quote"):
                    item = registration["function"]["parameters"]["properties"][proposal_contract(plan)[1]]["items"]
                    item["properties"]["evidence_quote"] = {"type": "string", "enum": [receipt["evidence_quote"]]}
                    item["properties"]["path_ids"] = {"type": "array", "items": {"type": "string",
                        "enum": [receipt["path_id"]]}, "minItems": 1, "maxItems": 1}
                    item["required"] = [*schema["required"], "evidence_quote", "path_ids"]
                unused = next(t for t in typed_source_tools(policy) if t["function"]["name"] == "record_unused_row")
                unused["function"]["parameters"]["properties"]["packet_id"] = {"type": "string", "enum": [review["packet_id"]]}
                return [registration, unused]
        elif policy.get("random_read") == source_discovery.RANDOM_READ:
            first = not plan.get("_draw_number")
            draw = tool("okf_read_random",
                        {} if first else {"count": {"type": "integer", "minimum": 1, "maximum": 5}})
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
            entry = proposal_tool(schema, name, field)
        restored.append(entry)
    return restored


REJECTED_TOOL_ARGUMENTS = "invalid_tool_arguments"


# Make one model request through Motoro and return its text and requested
# calls. Tool execution happens after the response has been checkpointed.
async def model_turn(plan, messages, *, tools=None):
    from motoro.schemas.agent import ModelConfig
    from memstara.pipeline.motoro_transport import SingleAttemptLLMService
    from memstara.pipeline.llm import request_scope, tool_contracts, tool_observations
    from memstara.stage_models import deployment_profiles, for_stage

    config = ModelConfig(**for_stage(plan.get("stage_models") or deployment_profiles(), "hypothesis"))
    with request_scope(config.model):
        # Keep blank responses in the audit trail, but omit empty assistant turns on provider replay.
        history = [m for m in messages if m["role"] != "assistant" or m.get("tool_calls") or (m.get("content") or "").strip()]
        history = tool_observations(history)
        if tools is None:
            tools = tool_contracts(exploration_tools(plan))
        else:
            tools = tool_contracts(tools)
            check_input_size(config.model, history, tools)
        result = await SingleAttemptLLMService().complete_with_tools(config, history, tools, max_retries=0)
    if result.record.failure_reason:
        correction = json.dumps({"status": "invalid_tool_arguments"})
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


# Route one requested action. Check its arguments against the current phase
# and evidence packet before reading OKF or accepting a local registration.
# For a worked input to dispatch(), see test_hypothesis_topic_search_to_citable_read in
# ../../../tests/test_okf_bundle_surface.py.
async def dispatch(conn, run, plan, wave, name, args, read_okf):
    random_session = (plan.get("_discovery_group") and not plan.get("no_knowledge_condition")
                      and plan["hypothesis_policy"].get("random_read") in (source_discovery.RANDOM_READ, *source_discovery.SHARED))
    if random_session and not plan["_draw_number"] and name != "okf_read_random":
        return {"error": "initial_draw_pending"}
    leads_enabled = (random_session and plan["_discovery_group"] == "all"
                     and plan["hypothesis_policy"].get("prediction_leads") == source_discovery.PREDICTION_LEADS)
    review, reader, review_kind = active_row_review(plan)
    if review.get("status") == "choose_row":
        if name != reader or not any(
                all(args.get(k) == row[k] for k in ("source_id", "path_id")) for row in review["rows"]):
            return {"error": f"{review_kind}_read_pending", "rows": review["rows"]}
    if review.get("status") == "opened" and not plan.get("_registration_gaps"):
        if name == "register_concepts":
            packets = [entry.get("packet_id") for entry in args.get("proposals", []) if isinstance(entry, dict)]
        elif name == "record_unused_row":
            packets = [args.get("packet_id")]
        else:
            packets = []
        if set(packets) != {review["packet_id"]}:
            return {"error": f"{review_kind}_decision_pending", "packet_id": review["packet_id"]}
    if name == source_discovery.DISCOVER_LEADS:
        if not leads_enabled:
            return {"error": "prediction_leads_unavailable"}
        try:
            return await read_okf(name, {**args, "origin_wave": wave})
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            raise ExplorationInterrupted("okf", "Prediction lead discovery failed") from exc
    if name == "okf_read_random":
        if not random_session:
            return {"error": "random_read_unavailable"}
        if plan["_discovery_group"] == "all" and args:
            return {"error": "unexpected_draw_arguments"}
        if set(args) - ({"count"} if plan["_draw_number"] else set()):
            return {"error": "invalid_draw_arguments"}
        try:
            draw = await read_okf(name, {**args, "collection": plan["_discovery_group"], "origin_wave": wave,
                                  "pipeline": run["pipeline_number"], "replicate": run["replicate"],
                                  "draw_number": plan["_draw_number"], "seen": plan["_read_items"]})
            if leads_enabled and not plan["_draw_number"] and "packet_id" in draw:
                # Discovery suggestions are not citations. Opening a suggested row
                # through the typed reader creates the normal verifiable receipt.
                draw = {**draw, "prediction_leads": await read_okf(source_discovery.DISCOVER_LEADS,
                                                                    {"origin_wave": wave})}
            return draw
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            raise ExplorationInterrupted("okf", "Random OKF read failed") from exc
    typed = (random_session and plan["_discovery_group"] == "all"
             and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ)
    if name == "record_unused_row" and typed:
        packet = args.get("packet_id")
        reason = args.get("reason")
        if packet not in plan["_review_rows"] or not isinstance(reason, str) or not reason.strip():
            return {"error": "invalid_packet_or_reason",
                    "open_rows": [{"packet_id": key, "source_id": row["source_id"], "path_id": row["path_id"]}
                                  for key, row in plan["_review_rows"].items()
                                  if not row.get("concept_ids") and not row.get("unused_reason")]}
        if plan["_review_rows"][packet].get("concept_ids"):
            return {"error": "row_already_registered"}
        decision = {"packet_id": packet, "unused_reason": reason.strip()}
        if plan["hypothesis_policy"].get("candidate_retention") == source_discovery.EXPLORATORY:
            code = args.get("reason_code")
            if code not in source_discovery.UNUSED_REASONS:
                return {"error": "invalid_unused_reason_code"}
            decision["reason_code"] = code
        return decision
    if name in source_discovery.READ.values():
        if not typed:
            return {"error": "typed_reader_unavailable"}
        try:
            result = await read_okf(name, {**args, "origin_wave": wave})
            if review_kind == "existing_graph" and review.get("status") == "choose_row" and "error" not in result:
                returned = {(doc["id"], path["path_id"]) for doc in result.get("documents", [])
                            for path in doc.get("visible_paths", [])}
                if not result.get("packet_id") or returned != {(args["source_id"], args["path_id"])}:
                    return {"error": "graph_row_receipt_mismatch"}
            return result
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            raise ExplorationInterrupted("okf", f"{name} failed ({type(exc).__name__})") from exc
    if typed and name == "okf_browse":
        return {"error": "typed_reader_required"}
    if typed and name in SOURCE_SEARCH_NAMES:
        topics = args.get("query" if name == source_discovery.SEARCH["predicted_edges"] else "queries")
        if not isinstance(topics, list) or not topics or any(not isinstance(t, str) or not t.strip() for t in topics):
            return {"error": "invalid_search_topics"}
    if name in SOURCE_SEARCH_NAMES or name in {"okf_list_domains", "okf_browse", "okf_search", "okf_search_prediction_edges"}:
        if plan.get("no_knowledge_condition"):
            return {"error": "okf_unavailable"}
        group = plan.get("_discovery_group")
        if group:
            allowed = SOURCE_SEARCH_NAMES if group == "all" else {source_discovery.SEARCH[group]}
            if name != "okf_browse" and name not in allowed:
                return {"error": "collection_mismatch"}
            if name == "okf_browse":
                args = {**args, "collection": group}
        separate = plan.get("hypothesis_policy", {}).get("source_specific_search")
        if name in SOURCE_SEARCH_NAMES and not separate:
            return {"error": "source_search_unavailable"}
        if separate and name in {"okf_search", "okf_search_prediction_edges"}:
            return {"error": "source_search_required"}
        if name == "okf_search_prediction_edges" and not plan.get("hypothesis_policy", {}).get("prediction_edge_search"):
            return {"error": "prediction_search_unavailable"}
        if (name == "okf_search" or "source_id" in args) and not plan.get("hypothesis_policy", {}).get("okf_topic_search"):
            return {"error": "topic_search_unavailable"}
        if name == "okf_search" and (not isinstance(args.get("queries"), str) or not args["queries"].strip()):
            return {"error": "empty_query"}
        arguments = {**args, "origin_wave": wave} if name == "okf_browse" else args
        if (typed and name == "okf_search_addiction_kb" and
                plan["hypothesis_policy"].get("existing_graph_review") == source_discovery.GRAPH_COMPARISON):
            arguments = {**arguments, "diversify": True}
        try:
            return await read_okf(name, arguments)
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            # The surrounding transaction retains this pending tool call for resume.
            raise ExplorationInterrupted("okf", f"{name} failed ({type(exc).__name__})") from exc
    # register_concepts is a model-facing name. register_proposals validates
    # the submitted evidence and writes accepted concepts under this exploration.
    registration, field = proposal_contract(plan)
    if name == registration:
        if gaps := plan.get("_registration_gaps"):
            return {"error": "source_reading_incomplete", "remaining": gaps}
        proposals = args[field]
        if group := plan.get("_discovery_group"):
            proposals = [source_discovery.proposal(entry, group) for entry in proposals]
        return await register_proposals(conn, plan, wave, str(run["registration_writer"]), proposals)
    return {"error": "unknown_tool"}


# Persist the conversation, pending calls and source progress together for resume.
async def save_state(conn, eid, state):
    await conn.execute(
        "UPDATE memstara_hypothesis_explorations SET resume_state=$2 WHERE exploration_id=$1",
        eid,
        json.dumps(state),
    )


# Consume the first queued call. The call ID links the returned observation
# to the model's request, including when several calls came from one turn.
# For a worked input to process_tool(), see
# test_pending_decision_packet_is_delivered_without_marking_a_new_read in
# ../../../tests/test_independent_experiment_policy.py.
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
            result = {"error": "invalid_arguments_or_concept"}
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
        # Error receipts can reference an earlier packet without returning documents.
        read_succeeded = "error" not in result and bool(result.get("packet_id")) and isinstance(result.get("documents"), list)
        if "draw_number" in state and read_succeeded and fn["name"] in {"okf_browse", "okf_read_random", *source_discovery.READ.values()}:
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
        if plan["hypothesis_policy"].get("prediction_lead_review") == "selected_row_v1":
            review = state.setdefault("prediction_lead_review", {})
            if not review and "prediction_leads" in result:
                page = result["prediction_leads"]
                rows = [{"source_id": src, "path_id": path} for src, path in dict.fromkeys(
                    (r["source_id"], r["path_id"]) for c in page.get("candidates", []) for r in c["rows"])]
                if "error" in page:
                    raise ExplorationInterrupted("okf", "Prediction lead discovery did not return a page")
                review.update(status="choose_row" if rows else "no_candidates", rows=rows)
            elif review.get("status") == "choose_row" and fn["name"] == "okf_read_predicted_edge" and read_succeeded:
                packet = result["packet_id"]
                row = state["source_followup"]["predicted_edges"]["row_reviews"].get(packet)
                if row and any(all(row[k] == candidate[k] for k in ("source_id", "path_id"))
                               for candidate in review["rows"]):
                    review.update(status="opened", packet_id=packet, source_id=row["source_id"], path_id=row["path_id"])
            elif review.get("status") == "opened":
                row = review_rows.get(review["packet_id"], {})
                if row.get("concept_ids"):
                    review.update(status="registered", concept_ids=row["concept_ids"])
                elif row.get("unused_reason"):
                    review.update(status="unused", reason=row["unused_reason"])
        # Remove the call and save progress in the same transaction as its local
        # database effects. A later turn can now use the recorded observation.
        pending.pop(0)
        await save_state(conn, run["exploration_id"], state)


# For a worked input to recover_source_followup(), see
# test_search_gaps_are_offered_before_prediction_choice in
# ../../../tests/test_source_extraction.py.
async def recover_source_followup(conn, run, state, plan, wave, topic, read_okf):
    """When a turn stalls, perform one outstanding search or open its returned location."""
    for gap in plan["_registration_gaps"]:
        name = gap["pending_tool"]
        attempts = state.setdefault("controller_source_followup", {})
        if name in attempts:
            continue
        if name == source_discovery.SEARCH[gap["collection"]]:
            key = "query" if gap["collection"] == "predicted_edges" else "queries"
            args = {key: [topic]}
        elif gap.get("arguments"):
            args = gap["arguments"]
        else:
            continue
        result = await dispatch(conn, run, plan, wave, name, args, read_okf)
        attempts[name] = {"arguments": args, "error": result.get("error"), "packet_id": result.get("packet_id")}
        source_discovery.record_followup(state["source_followup"], name, result)
        if name in source_discovery.READ.values():
            seen = set(state.get("read_items", []))
            for doc in result.get("documents", []):
                paths = doc.get("visible_paths", [])
                if paths:
                    seen.update(doc["id"] + "#" + path["path_id"] for path in paths)
                else:
                    seen.add(doc["id"])
            state["read_items"] = sorted(seen)
            state["messages"].append({"role": "user", "name": "controller_source_read", "content": json.dumps(result)})
        else:
            entry = state["source_followup"][gap["collection"]]
            summary = {"tool": name, "arguments": args, "targets": entry.get("targets", [])[:5],
                       "error": result.get("error")}
            state["messages"].append({"role": "user", "name": "controller_source_search", "content": json.dumps(summary)})
        await save_state(conn, run["exploration_id"], state)
        return True
    return False


# For a worked input to recover_graph_alternative(), see
# test_graph_alternative_recovery_after_exp40_response in
# ../../../tests/test_independent_experiment_policy.py.
async def recover_graph_alternative(conn, eid, state, plan, turns, wave, read_okf):
    """Give the model one choice, then open a real, traceable alternative if needed."""
    review, reader, kind = active_row_review(plan)
    if kind != "existing_graph" or not review.get("first_packet_id"):
        return False
    entry = state["source_followup"]["existing_graph"]
    if review.get("alternative_packet_id"):
        packet = review["alternative_packet_id"]
        entry["row_reviews"][packet].setdefault("selected_by", "model")
        return False
    if review["status"] != "choose_row":
        return False
    offered = entry.setdefault("alternative_choice_after_turn", turns)
    if turns <= offered and turns < 15:
        return False
    row = review["rows"][0]
    args = {key: row[key] for key in ("source_id", "path_id")}
    result = await dispatch(conn, {}, plan, wave, reader, args, read_okf)
    if "error" in result:
        raise ExplorationInterrupted("okf", f"Alternative graph read failed: {result['error']}")
    source_discovery.record_followup(state["source_followup"], reader, result)
    packet = result["packet_id"]
    entry["row_reviews"][packet]["selected_by"] = "controller"
    state["read_items"] = sorted(set(state["read_items"]) | {row["source_id"] + "#" + row["path_id"]})
    state["messages"].append({"role": "user", "name": "controller_graph_read", "content": json.dumps(result)})
    state["finished"] = False
    await save_state(conn, eid, state)
    return True


# Reserve the turn before contacting the model so an interrupted request
# can be identified on resume. Queue the response here; dispatch it later.
# For a worked input to process_model_turn(), see
# test_separate_graph_decision_preserves_exploration_turn_count in
# ../../../tests/test_independent_experiment_policy.py.
async def process_model_turn(conn, eid, state, turns, plan, ask, *, graph_decision=False):
    messages = state["messages"]
    # Older checkpoints can end at this same rejected call. A tool retry needs a user turn.
    if messages[-1] == {"role": "assistant", "content": REJECTED_TOOL_ARGUMENTS}:
        messages.append({"role": "user", "content": json.dumps({"status": "invalid_tool_arguments"})})
    if graph_decision:
        # This bounded decision is audited separately from the 15 exploration turns.
        state["graph_decision_attempts"] = state.get("graph_decision_attempts", 0) + 1
        state["awaiting_turn"] = "graph_decision"
        await save_state(conn, eid, state)
    else:
        state["awaiting_turn"] = turns + 1
        turns = await conn.fetchval(
            """UPDATE memstara_hypothesis_explorations SET model_turns=model_turns+1, resume_state=$2
            WHERE exploration_id=$1 RETURNING model_turns""",
            eid,
            json.dumps(state),
        )
    try:
        history_messages = messages[state.get("source_start", 0):]
        if graph_decision and plan.get("_review_rows") and plan["hypothesis_policy"].get("source_candidate_extraction"):
            review, _, _ = active_row_review(plan)
            packet = review["packet_id"]
            decision = {"objective": plan.get("question"), "target": plan["y_column"], "packet_id": packet,
                        "evidence": plan["_review_rows"][packet]}
            history_messages = [history_messages[0], {"role": "user", "content": json.dumps(decision)}]
        response = await ask(plan, history_messages)
    except Exception as exc:
        from memstara.pipeline.failures import retryable_model_error, provider_error_details

        attempts = state.get("model_failures", 0) + 1
        retryable = retryable_model_error(exc) or isinstance(exc, (ConnectionError, TimeoutError))
        retry = attempts < 3 and turns < 15 and retryable
        state["model_failures"] = attempts if retry else 0
        state.pop("awaiting_turn")
        reason = type(exc).__name__
        history = [{"stage": "graph_decision" if graph_decision else "model", "turn": turns,
                    "reason": reason, **provider_error_details(exc)}]
        if graph_decision and plan["hypothesis_policy"].get("source_candidate_extraction") and history[0].get("http_status") == 400:
            state.update(graph_decision_requested=True, graph_decision_error=history[0])
            await conn.execute("""UPDATE memstara_hypothesis_explorations SET error_history=error_history || $2::jsonb,
                                  resume_state=$3 WHERE exploration_id=$1""", eid, json.dumps(history), json.dumps(state))
            return turns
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
    if graph_decision:
        state["graph_decision_requested"] = True
    state.pop("model_failures", None)
    state.pop("awaiting_turn")
    if usage := response.pop("usage_record", None):
        if graph_decision:
            state["graph_decision_usage"] = usage
        else:
            state.setdefault("model_calls", {})[str(turns)] = usage
    invalid = response.pop("invalid_arguments", False)
    correction = response.pop("correction", None)
    messages.append(response)
    if invalid and correction:
        messages.append({"role": "user", "content": correction})
    # No valid calls left is a signal to check completion. explore() still
    # checks the required source work before it may start the matcher.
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
            messages.append({"role": "user", "content": json.dumps({"prediction_review_complete": False})})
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
    messages.append({"role": "user", "content": json.dumps({"registered": 0, "turns_remaining": 15 - turns})})
    state.update(finished=False, completion_retries=retries + 1)
    await save_state(conn, eid, state)
    return None


# When tracing stored results from explore(), check memstara_hypothesis_concepts,
# memstara_hypothesis_explorations.
# For a worked input to explore(), see test_native_model_tool_boundary in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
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
    score=None,
    resume_database=False,
    no_task_reasons=None,
    no_task_details=None,
):
    # One replicate owns one exploration ID. Use it to reconnect the transcript,
    # registered concepts, matches and eventual data task across retries.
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
        # snapshot.freeze() stores the discovery instruction and assigned skill together
        # under board/hypothesis_exploration:<skill>. Resume uses the saved conversation.
        books = task_books(plan, trial).get("hypothesis") or [""]
        book = books[trial % len(books)]
        definition = plan["prompts"].get(f"board/hypothesis_exploration:{book}")
        if not definition:
            raise ValueError("Missing frozen concept exploration prompt")
        system = definition["system_prompt"]
        pooled = plan["hypothesis_policy"].get("source_discovery") in source_discovery.SHARED
        independent = (not plan.get("no_knowledge_condition") and
                       plan.get("hypothesis_policy", {}).get("source_discovery") in (source_discovery.VERSION, *source_discovery.SHARED))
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
            state["messages"] = [{"role": "system", "content": system},
                                 {"role": "user", "content": json.dumps(initial, ensure_ascii=False)}]
            await save_state(conn, eid, state)

        # Prepare the eligible column set for the controller's later matcher call.
        # These column names are kept out of the discovery conversation.
        allowed = {row["column"] for row in plan["feature_context"]["features"]} - {plan["y_column"]}
        if policy := plan.get("feature_selection_policy"):
            allowed.intersection_update(policy["eligible_features"])
        # Earlier snapshots used a fixed 0.70 floor for every concept.
        minimum = plan["hypothesis_policy"].get("minimum_cosine_similarity", 0.70)
        # Historical policies without a cap accepted every eligible predictor.
        limit = plan["hypothesis_policy"].get("max_matches_per_concept")
        scorer = score or partial(score_concept, minimum=minimum, limit=limit)
        recover_errors = bool(run["technical_error"])
        # Discovery loop: update the tool menu, drain pending calls, resolve any
        # outstanding source work, then either finish or ask for another model turn.
        # An already-finished exploration skips this loop on resume.
        while not run["exploration_finished"]:
            if wait:
                await wait()
            if independent:
                plan = {**plan, "_discovery_group": state["source_group"],
                        "_draw_number": state.get("draw_number", 0), "_read_items": state.get("read_items", [])}
            if independent and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ:
                plan["_lead_review"] = state.get("prediction_lead_review", {})
                graph = state["source_followup"].get("existing_graph", {})
                if "read_order" in graph:
                    plan["_graph_review"] = source_discovery.graph_comparison(graph)
                    state["existing_graph_review"] = plan["_graph_review"]
                if plan["hypothesis_policy"].get("read_each_before_registration"):
                    plan["_registration_gaps"] = ([] if state.get("first_registration_complete") else
                                                  source_discovery.search_read_gaps(state["source_followup"]))
                plan["_review_rows"] = {packet: row for entry in state["source_followup"].values()
                                        for packet, row in entry["row_reviews"].items()}
                if (turns == 14 and not state.get("pending") and not state.get("finished")
                        and not state.get("registration_decision") and not state.get("first_registration_complete")
                        and not source_discovery.search_read_gaps(state["source_followup"])):
                    state["registration_decision"] = True
                    state["messages"].append({"role": "user", "content": json.dumps({"turns_remaining": 1, "registered": 0})})
                plan["_registration_decision"] = state.get("registration_decision", False)
            # Run queued tools before asking the model again so their results appear
            # in its next input. One tool call here need not equal one model turn.
            pending = state.get("pending", [])
            if pending:
                await process_tool(conn, run, state, plan, wave, read_okf)
                continue
            if state.get("awaiting_turn"):
                state.setdefault("interrupted_turns", []).append(state.pop("awaiting_turn"))
                await save_state(conn, eid, state)
            if (plan["hypothesis_policy"].get("source_candidate_extraction") and plan.get("_registration_gaps")
                    and plan.get("_draw_number") and (state.get("finished") or turns >= 15)):
                skills = (plan.get("combination_plan") or {}).get("skills", {}).get("hypothesis", [])
                topic = next((s["title"] for s in skills if s["id"] == book), book or plan["y_column"])
                if await recover_source_followup(conn, run, state, plan, wave, topic, read_okf):
                    continue
            if plan["hypothesis_policy"].get("recover_graph_alternative") and plan.get("_graph_review"):
                if await recover_graph_alternative(conn, eid, state, plan, turns, wave, read_okf):
                    continue
                row_review, _, kind = active_row_review(plan)
                if (turns >= 15 and kind == "existing_graph" and row_review.get("alternative_packet_id")
                        and row_review["status"] == "opened" and not plan.get("_registration_gaps")
                        and not state.get("graph_decision_requested")):
                    await process_model_turn(conn, eid, state, turns, plan, ask, graph_decision=True)
                    continue
            if independent:
                group = state["source_group"]
                spent = turns - state["source_turn_start"]
                # A shared session spends its budget across sources. Separate sessions
                # track the turns spent since the current source was opened.
                budget = 15 if pooled else 5
                if spent >= budget or state.get("finished"):
                    local = state["messages"][state["source_start"]:]
                    gaps = source_discovery.followup_gaps(state.get("source_followup", {}))
                    required = source_discovery.search_read_gaps(state.get("source_followup", {}))
                    lead = state.get("prediction_lead_review", {})
                    if lead.get("status") in ("choose_row", "opened"):
                        pending_lead = {"prediction_lead_review": lead["status"]}
                        gaps.append(pending_lead)
                        required.append(pending_lead)
                    graph = state.get("existing_graph_review", {})
                    if graph.get("status") in ("opened", "choose_row"):
                        if spent < budget:
                            pending_graph = {"existing_graph_review": graph["status"]}
                            gaps.append(pending_graph)
                            required.append(pending_graph)
                        else:
                            state["existing_graph_review"] = {**graph, "pending_status": graph["status"],
                                                              "status": "review_incomplete"}
                    # Where configured, ask for candidates from each source's verified reads
                    # before closing discovery. Include accepted IDs in this session's outcome.
                    extra_ids = []
                    remind = gaps and (required or (spent < budget - 1 and not state.get("row_reminder_sent")))
                    if plan["hypothesis_policy"].get("source_candidate_extraction") and (spent >= budget or not remind):
                        from memstara.pipeline import source_extraction

                        try:
                            extra_ids = await source_extraction.collect(conn, run, state, plan, wave, ask,
                                                                       save_state, tool, wait)
                        except (PipelineExecutionFailure, RunOwnershipLost):
                            raise
                        except Exception as exc:
                            raise ExplorationInterrupted("model", f"Source candidate extraction failed: {exc}") from exc
                        # A pending row decision may not discard candidates from verified sources.
                        if spent >= budget and (extra_ids or state.get("first_registration_complete")):
                            remind = False
                    if remind:
                        if spent >= budget:
                            reason = "source_followup_incomplete"
                            state["source_results"][group] = {"turns": spent, "stop_reason": reason, "missing": gaps}
                            await conn.execute("""UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                                               stop_reason=$2, resume_state=$3 WHERE exploration_id=$1""",
                                               eid, reason, json.dumps(state))
                            break
                        if not required:
                            state["row_reminder_sent"] = True
                        state["messages"].append({"role": "user", "content": json.dumps({"pending": gaps})})
                        state["finished"] = False
                        await save_state(conn, eid, state)
                        continue
                    ids = [cid for msg in local if msg["role"] == "tool"
                           for entry in json.loads(msg["content"]).get("registered", [])
                           for cid in entry["concept_ids"]]
                    ids.extend(extra_ids)
                    failed_sources = [k for k, rec in state.get("source_candidate_extraction", {}).items()
                                      if rec.get("status") == "invalid_submission"]
                    if not ids and failed_sources:
                        reason = "source_submission_incomplete"
                        state["source_results"][group] = {"turns": spent, "concept_ids": [], "stop_reason": reason,
                                                         "missing": failed_sources}
                        await conn.execute("""UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                                           stop_reason=$2, resume_state=$3 WHERE exploration_id=$1""",
                                           eid, reason, json.dumps(state))
                        break
                    if not ids and spent < budget and not state.get("discovery_reminded"):
                        if group == "all" and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ:
                            state["registration_decision"] = True
                        state["messages"].append({"role": "user", "content": json.dumps({"registered": 0})})
                        state.update(finished=False, discovery_reminded=True)
                        await save_state(conn, eid, state)
                        continue
                    state["source_results"][group] = {"turns": spent, "concept_ids": list(dict.fromkeys(ids)),
                        "stop_reason": "turn_limit" if spent >= budget else "agent_finished"}
                    if gaps:
                        state["source_results"][group]["unresolved_row_reviews"] = gaps
                    # A separate-source plan can have another source to explore. Only finish
                    # the overall discovery phase when no such session remains.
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
            # Hypothesis agent: request its next action in the discovery conversation.
            turns = await process_model_turn(conn, eid, state, turns, plan, ask)
        # A finished exploration can still be incomplete. These two outcomes return
        # without creating matches or handing a task to the data agent.
        followup_result = state.get("source_results", {}).get("all", {})
        if followup_result.get("stop_reason") in ("source_followup_incomplete", "source_submission_incomplete"):
            if no_task_reasons is not None:
                no_task_reasons[trial] = followup_result["stop_reason"]
            if no_task_details is not None:
                no_task_details[trial] = ". ".join(json.dumps(gap) for gap in followup_result["missing"])
            return None
        plan.pop("_discovery_group", None)
        # The controller calls the matcher after exploration so that candidate column
        # names cannot influence which concepts the hypothesis agent proposes next.
        # Memstara controller: match registered concepts after the discovery loop exits.
        if not await process_pending(conn, eid, allowed, resume=recover_errors, score=scorer):
            raise ExplorationInterrupted("matcher", "Matching interrupted before data handoff")
        if plan["hypothesis_policy"].get("final_feature_review") and run["final_feature_review"] is None:
            if wait:
                await wait()
            try:
                # The hypothesis agent now selects features from one deduplicated list
                # of candidate columns across all registered concepts.
                # Hypothesis agent: make the final predictor selection in a separate model call.
                await review_candidates(conn, eid, plan, book, select_features or model_turn, FINAL_FEATURE_TOOL)
            except ValueError as exc:
                await conn.execute(
                    """UPDATE memstara_hypothesis_explorations SET technical_error=$2,
                       error_history=error_history || $3::jsonb WHERE exploration_id=$1""",
                    eid, str(exc), json.dumps([{"stage": "final_feature_review", "error": str(exc)}]),
                )
                raise ExplorationInterrupted("final_feature_review", str(exc)) from exc
        # Create or recover the data task using the final columns. If the selection
        # is empty, retain the reason and available audit details for this trial.
        task = await handoff(conn, eid, plan, trial)
        if task is None:
            outcome = await conn.fetchrow(
                "SELECT stop_reason, final_feature_review FROM memstara_hypothesis_explorations WHERE exploration_id=$1", eid
            )
            if no_task_reasons is not None:
                no_task_reasons[trial] = outcome["stop_reason"]
            if outcome["stop_reason"] == "no_features_selected":
                decision = json.loads(outcome["final_feature_review"])
                trace = decision.get("empty_selection_audit")
                if trace is not None:
                    from pathlib import Path
                    from memstara.pipeline.checkpoint import atomic_json

                    atomic_json(Path(root) / f"empty_feature_selection_loop_{wave + 1}_trial_{trial + 1}.json",
                                {"run_tag": plan["run_tag"], "exploration_id": eid, "columns": [],
                                 "exclusion_reason": decision.get("exclusion_reason"), **trace})
                count = len(decision["input"]["candidates"])
                reason = decision.get("exclusion_reason") or "No agent explanation was recorded."
                if no_task_details is not None:
                    no_task_details[trial] = f"Selected 0 of {count} candidate features. {reason}"
        return task
    finally:
        if not conn.is_closed():
            await conn.execute("SELECT pg_advisory_unlock(-$1::bigint)", eid)
