"""Discovery tools, reading policies and recovery for an OKF evidence bundle."""

import json

from memstara.pipeline import graph_path_assessment, source_discovery
from memstara.pipeline.exploration_session import (
    DiscoverySession, ExplorationInterrupted, STRINGS, TEXT, proposal_contract, proposal_tool,
    request_turn, save_state, tool,
)
from memstara.pipeline.failures import PipelineExecutionFailure
from memstara.pipeline.hypothesis_storage import register_proposals
from memstara.pipeline.run_ownership import RunOwnershipLost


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
def path_citation_tools(*, include_exclusions=False):
    from copy import deepcopy

    schema = deepcopy(PROPOSAL)
    origin = schema["properties"]["concept_origins"]["items"]
    fields = ["packet_id", "source_id", "path_id", "reason"]
    origin["properties"]["path_citations"] = {
        "type": "array", "items": {"type": "object", "properties": dict.fromkeys(fields, TEXT), "required": fields}
    }
    origin["required"].append("path_citations")
    if include_exclusions:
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
PATH_ACCOUNTING_TOOLS = path_citation_tools(include_exclusions=True)
GRAPH_ASSESSMENT_TOOLS = PATH_ACCOUNTING_TOOLS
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

# Choose which outstanding graph or prediction row needs a decision this turn.
def pending_row_decision(plan):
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
    if group := plan.get("_discovery_group"):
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
            decision, reader, _ = pending_row_decision(plan)
            if decision.get("status") == "choose_row":
                return [tool(reader, {key: {"type": "string", "enum": sorted({
                    row[key] for row in decision["rows"]})} for key in ("source_id", "path_id")},
                    ["source_id", "path_id"])]
            if (policy.get("existing_graph_review") == source_discovery.GRAPH_COMPARISON
                    and decision.get("status") == "opened" and plan.get("_registration_gaps")):
                pending_names = {gap["pending_tool"] for gap in plan["_registration_gaps"]}
                return [t for t in tools if t["function"]["name"] in pending_names]
            if decision.get("status") == "opened" and not plan.get("_registration_gaps"):
                registration["function"]["parameters"]["properties"][proposal_contract(plan)[1]]["items"] = {
                    **schema, "properties": {**schema["properties"],
                        "packet_id": {"type": "string", "enum": [decision["packet_id"]]},
                        "source_id": {"type": "string", "enum": [decision["source_id"]]}}}
                receipt = plan.get("_review_rows", {}).get(decision["packet_id"], {})
                if receipt.get("evidence_quote"):
                    item = registration["function"]["parameters"]["properties"][proposal_contract(plan)[1]]["items"]
                    item["properties"]["evidence_quote"] = {"type": "string", "enum": [receipt["evidence_quote"]]}
                    item["properties"]["path_ids"] = {"type": "array", "items": {"type": "string",
                        "enum": [receipt["path_id"]]}, "minItems": 1, "maxItems": 1}
                    item["required"] = [*schema["required"], "evidence_quote", "path_ids"]
                unused = next(t for t in typed_source_tools(policy) if t["function"]["name"] == "record_unused_row")
                unused["function"]["parameters"]["properties"]["packet_id"] = {"type": "string", "enum": [decision["packet_id"]]}
                return [registration, unused]
        elif policy.get("random_read") == source_discovery.RANDOM_READ:
            first = not plan.get("_draw_number")
            draw = tool("okf_read_random",
                        {} if first else {"count": {"type": "integer", "minimum": 1, "maximum": 5}})
            tools = [draw] if first else [*tools, draw]
    elif policy.get("concept_path_review") == graph_path_assessment.VERSION:
        tools = GRAPH_ASSESSMENT_TOOLS
        if policy.get("source_specific_search"):
            tools = [t for t in tools if t["function"]["name"] != "okf_search"] + SOURCE_SEARCH_TOOLS
        elif policy.get("prediction_edge_search"):
            tools = [*tools, PREDICTION_EDGE_SEARCH]
    elif policy.get("concept_path_review"):
        tools = PATH_ACCOUNTING_TOOLS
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
    decision, reader, decision_kind = pending_row_decision(plan)
    if decision.get("status") == "choose_row":
        if name != reader or not any(
                all(args.get(k) == row[k] for k in ("source_id", "path_id")) for row in decision["rows"]):
            return {"error": f"{decision_kind}_read_pending", "rows": decision["rows"]}
    if decision.get("status") == "opened" and not plan.get("_registration_gaps"):
        if name == "register_concepts":
            packets = [entry.get("packet_id") for entry in args.get("proposals", []) if isinstance(entry, dict)]
        elif name == "record_unused_row":
            packets = [args.get("packet_id")]
        else:
            packets = []
        if set(packets) != {decision["packet_id"]}:
            return {"error": f"{decision_kind}_decision_pending", "packet_id": decision["packet_id"]}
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
            if decision_kind == "existing_graph" and decision.get("status") == "choose_row" and "error" not in result:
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



def record_observation(state, plan, fn, result):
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
        decision = state.setdefault("prediction_lead_review", {})
        if not decision and "prediction_leads" in result:
            page = result["prediction_leads"]
            rows = [{"source_id": src, "path_id": path} for src, path in dict.fromkeys(
                (r["source_id"], r["path_id"]) for c in page.get("candidates", []) for r in c["rows"])]
            if "error" in page:
                raise ExplorationInterrupted("okf", "Prediction lead discovery did not return a page")
            decision.update(status="choose_row" if rows else "no_candidates", rows=rows)
        elif decision.get("status") == "choose_row" and fn["name"] == "okf_read_predicted_edge" and read_succeeded:
            packet = result["packet_id"]
            row = state["source_followup"]["predicted_edges"]["row_reviews"].get(packet)
            if row and any(all(row[k] == candidate[k] for k in ("source_id", "path_id"))
                           for candidate in decision["rows"]):
                decision.update(status="opened", packet_id=packet, source_id=row["source_id"], path_id=row["path_id"])
        elif decision.get("status") == "opened":
            row = review_rows.get(decision["packet_id"], {})
            if row.get("concept_ids"):
                decision.update(status="registered", concept_ids=row["concept_ids"])
            elif row.get("unused_reason"):
                decision.update(status="unused", reason=row["unused_reason"])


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
    decision, reader, kind = pending_row_decision(plan)
    if kind != "existing_graph" or not decision.get("first_packet_id"):
        return False
    entry = state["source_followup"]["existing_graph"]
    if decision.get("alternative_packet_id"):
        packet = decision["alternative_packet_id"]
        entry["row_reviews"][packet].setdefault("selected_by", "model")
        return False
    if decision["status"] != "choose_row":
        return False
    offered = entry.setdefault("alternative_choice_after_turn", turns)
    if turns <= offered and turns < 15:
        return False
    row = decision["rows"][0]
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



async def request_graph_path_decision(conn, eid, state, turns, plan, ask):
    """Record the bounded graph decision separately from the discovery turn budget."""
    history = None
    extract = plan.get("hypothesis_policy", {}).get("source_candidate_extraction")
    if plan.get("_review_rows") and extract:
        decision, _, _ = pending_row_decision(plan)
        packet = decision["packet_id"]
        payload = {"objective": plan.get("question"), "target": plan["y_column"],
                   "packet_id": packet, "evidence": plan["_review_rows"][packet]}
        history = [state["messages"][state.get("source_start", 0)], {"role": "user", "content": json.dumps(payload)}]
    return await request_turn(conn, eid, state, turns, plan, ask, decision="graph_decision",
                              history_override=history, tolerate_bad_request=extract)


class OkfSession(DiscoverySession):
    """Use the reading policy frozen for this bundle and replicate."""

    tools = staticmethod(exploration_tools)
    observe = staticmethod(record_observation)

    def __init__(self, conn, run, plan, wave, book, system, ask, wait, *, read):
        super().__init__(conn, run, plan, wave, book, system, ask, wait)
        self.read = read
        policy = self.plan["hypothesis_policy"]
        self.pooled = policy.get("source_discovery") in source_discovery.SHARED
        self.independent = self.pooled or policy.get("source_discovery") == source_discovery.VERSION

    async def dispatch(self, conn, run, plan, wave, name, args):
        return await dispatch(conn, run, plan, wave, name, args, self.read)

    async def initialize(self):
        if "messages" in self.state:
            return
        state, plan = self.state, self.plan
        focus = " ".join([self.book, plan["y_column"], plan.get("question") or ""])
        if self.independent:
            state.update(messages=[], source_results={})
            if not self.pooled and plan["hypothesis_policy"].get("random_read") != source_discovery.RANDOM_READ:
                overview = await self.read("okf_source_overview", {"focus": focus})
                if not all(k in overview.get("sources", {}) for k in source_discovery.SEARCH):
                    raise ExplorationInterrupted("okf", "Could not load independent discovery sources")
                state["source_overview"] = overview["sources"]
            group = "all" if self.pooled else next(iter(source_discovery.SEARCH))
            source_discovery.begin(state, self.system, plan, group, self.run["model_turns"])
            await save_state(self.conn, self.eid, state)
        elif plan["hypothesis_policy"].get("pre_search_overview") == "three_sources_v1":
            overview = await self.read("okf_source_overview", {"focus": focus})
            if not isinstance(overview.get("sources"), dict):
                raise ExplorationInterrupted("okf", "Could not load the pre-search OKF sources")
            await self.start_conversation({"target": plan["y_column"], "objective": plan.get("question"),
                                           "okf_overview": overview["sources"]})
        else:
            await super().initialize()

    def turn_plan(self, turns):
        state, plan = self.state, self.plan
        if self.independent:
            plan = {**plan, "_discovery_group": state["source_group"],
                    "_draw_number": state.get("draw_number", 0), "_read_items": state.get("read_items", [])}
        if self.independent and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ:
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
        return plan

    async def advance(self, plan, turns):
        conn, eid, state = self.conn, self.eid, self.state
        run, wave, book = self.run, self.wave, self.book
        if (plan["hypothesis_policy"].get("source_candidate_extraction") and plan.get("_registration_gaps")
                and plan.get("_draw_number") and (state.get("finished") or turns >= 15)):
            skills = (plan.get("combination_plan") or {}).get("skills", {}).get("hypothesis", [])
            topic = next((s["title"] for s in skills if s["id"] == book), book or plan["y_column"])
            if await recover_source_followup(conn, run, state, plan, wave, topic, self.read):
                return "continue"
        if plan["hypothesis_policy"].get("recover_graph_alternative") and plan.get("_graph_review"):
            if await recover_graph_alternative(conn, eid, state, plan, turns, wave, self.read):
                return "continue"
            row_decision, _, kind = pending_row_decision(plan)
            if (turns >= 15 and kind == "existing_graph" and row_decision.get("alternative_packet_id")
                    and row_decision["status"] == "opened" and not plan.get("_registration_gaps")
                    and not state.get("graph_decision_requested")):
                await request_graph_path_decision(conn, eid, state, turns, plan, self.ask)
                return "continue"
        if not self.independent:
            return
        group = state["source_group"]
        spent = turns - state["source_turn_start"]
        budget = 15 if self.pooled else 5
        if spent < budget and not state.get("finished"):
            return

        # Close the current source session, or resume it when more evidence is required.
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
                extra_ids = await source_extraction.collect(conn, run, state, plan, wave, self.ask,
                                                           save_state, tool, self.wait)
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
                return "finished"
            if not required:
                state["row_reminder_sent"] = True
            state["messages"].append({"role": "user", "content": json.dumps({"pending": gaps})})
            state["finished"] = False
            await save_state(conn, eid, state)
            return "continue"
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
            return "finished"
        if not ids and spent < budget and not state.get("discovery_reminded"):
            if group == "all" and plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ:
                state["registration_decision"] = True
            state["messages"].append({"role": "user", "content": json.dumps({"registered": 0})})
            state.update(finished=False, discovery_reminded=True)
            await save_state(conn, eid, state)
            return "continue"
        state["source_results"][group] = {"turns": spent, "concept_ids": list(dict.fromkeys(ids)),
            "stop_reason": "turn_limit" if spent >= budget else "agent_finished"}
        if gaps:
            state["source_results"][group]["unresolved_row_reviews"] = gaps
        # A separate-source plan can have another source to explore. Only finish
        # the overall discovery phase when no such session remains.
        remaining = [] if self.pooled else [k for k in source_discovery.SEARCH if k not in state["source_results"]]
        if remaining:
            state.pop("discovery_reminded", None)
            source_discovery.begin(state, self.system, plan, remaining[0], turns)
            await save_state(conn, eid, state)
            return "continue"
        reason = "agent_finished" if any(v["concept_ids"] for v in state["source_results"].values()) else "ended_without_proposal"
        await conn.execute("""UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                           stop_reason=$2, resume_state=$3 WHERE exploration_id=$1""",
                           eid, reason, json.dumps(state))
        return "finished"

    async def check_empty_session(self, plan, turns):
        state = self.state
        if plan["hypothesis_policy"].get("prediction_edge_review") and graph_path_assessment.missing_prediction_evidence(state["messages"]):
            if turns >= 15:
                return "turn_limit_without_proposal"
            state["messages"].append({"role": "user", "content": json.dumps({"prediction_review_complete": False})})
            state["finished"] = False
            await save_state(self.conn, self.eid, state)
            return "continue"

    def incomplete_result(self):
        result = self.state.get("source_results", {}).get("all", {})
        if result.get("stop_reason") in ("source_followup_incomplete", "source_submission_incomplete"):
            return result["stop_reason"], ". ".join(json.dumps(gap) for gap in result["missing"])


async def read_tool(name, arguments, *, registry):
    """Forward this replicate's read to the OKF MCP server through Motoro."""
    from motoro.services.mcp_service import call_server_tool, get_server_by_name

    server = await get_server_by_name("okf")
    if server is None:
        raise RuntimeError("OKF server is unavailable")
    raw = await call_server_tool(server.id, name, arguments, registry=registry)
    if isinstance(raw, tuple):
        if len(raw) != 2 or raw[0] is not False:
            raise RuntimeError("OKF tool failed or returned an invalid response envelope")
        raw = raw[1]
    if not isinstance(raw, str) or not raw.strip():
        raise RuntimeError("OKF tool returned no response text")
    return json.loads(raw)
