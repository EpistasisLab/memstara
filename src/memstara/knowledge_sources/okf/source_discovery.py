# To trace how this module is used, follow its import in ../control/retry.py and
# okf_exploration.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_source_extraction.py and
# ../../../tests/test_okf_bundle_surface.py.
"""Reading policies and session state for literature, graph paths and predictions in OKF."""
import json

VERSION = "independent_sources_v1"
POOLED = "pooled_single_draw_v1"
PER_SOURCE = "one_per_source_v1"
SHARED = (POOLED, PER_SOURCE)
SEARCH_AND_OPEN = "search_and_open_each_v1"
TYPED_READ = "source_evidence_units_v1"
READ = {"literature": "okf_read_literature_passage", "existing_graph": "okf_read_graph_path",
        "predicted_edges": "okf_read_predicted_edge"}
GRAPH_COMPARISON = "compare_alternative_v1"
PREDICTION_LEADS = "prediction_endpoint_roles_v1"
DISCOVER_LEADS = "okf_discover_prediction_leads"
AGENT_LABEL = "agent_label_verified_quote_v1"
EXPLORATORY = "retain_uncertain_v1"
UNUSED_REASONS = ("outside_research_scope", "no_identifiable_predictor", "already_registered", "target_or_post_outcome")
RANDOM_READ = "stratified_random_v1"
SEARCH = {
    "literature": "okf_search_literature",
    "existing_graph": "okf_search_addiction_kb",
    "predicted_edges": "okf_search_link_predictions",
}
OUTCOME_EVIDENCE = ("directly_reported", "indirect", "inconclusive_or_null", "not_established")


def freeze_reading_policy(state):
    """Enable only the source-specific discovery options supported by this OKF bundle."""
    from memstara.knowledge_sources.okf.corpus import okf_source_path
    from memstara.knowledge_sources.okf.graph_path_assessment import VERSION as review_version

    policy = state["hypothesis_policy"]
    policy.update(okf_topic_search=True, concept_path_citations=True,
                  concept_path_review=review_version, prediction_edge_search=True)
    paths = [okf_source_path(name) for name in state.get("knowledge_hashes", {})]
    if any(name.startswith("addiction-kb/predictions/edges/") and not name.endswith("/index.md") for name in paths):
        policy.update(prediction_leads=PREDICTION_LEADS, prediction_lead_review="selected_row_v1",
                      prediction_edge_review="search_and_review_v1")
    if any(name.startswith("addiction-kb/") and not name.startswith("addiction-kb/predictions/") for name in paths):
        from memstara.knowledge_sources.okf.source_extraction import VERSION as extraction_version

        policy.update(existing_graph_review=GRAPH_COMPARISON, recover_graph_alternative=True,
                      source_candidate_extraction=extraction_version)
    if any(name.startswith(("hiv-suppression/", "addiction-kb/")) for name in paths):
        policy.update(source_specific_search=True, random_read=PER_SOURCE, source_discovery=PER_SOURCE,
                      source_followup=TYPED_READ, candidate_retention=EXPLORATORY,
                      concept_label_policy=AGENT_LABEL, read_each_before_registration=True)


# For a worked input to begin(), see
# test_source_start_keeps_original_system_and_has_only_study_data in
# ../../../tests/test_original_agent_guidance.py.
def begin(state, system, plan, group, turns):
    state["source_start"] = len(state["messages"])
    state["source_turn_start"] = turns
    state["source_group"] = group
    state["finished"] = False
    initial = {"target": plan["y_column"], "objective": plan.get("question"),
               "collection": group}
    policy = plan["hypothesis_policy"]
    if policy.get("random_read") == RANDOM_READ or group == "all":
        state.update(draw_number=0, read_items=[])
    else:
        initial["overview"] = state["source_overview"][group]
    if group == "all" and policy.get("source_followup") in (SEARCH_AND_OPEN, TYPED_READ):
        typed = policy["source_followup"] == TYPED_READ
        state["source_followup"] = {name: ({"row_reviews": {}} if typed else {}) for name in SEARCH}
        if policy.get("existing_graph_review") == GRAPH_COMPARISON:
            state["source_followup"]["existing_graph"]["read_order"] = []
    state["messages"].extend([{"role": "system", "content": system},
                              {"role": "user", "content": json.dumps(initial, ensure_ascii=False)}])


# For a worked input to record_followup(), see
# test_graph_document_and_row_results_both_remain_openable in
# ../../../tests/test_graph_path_assessment.py.
def record_followup(progress, name, result):
    """Track source-specific search hits and subsequent successful reads across checkpoints."""
    if "error" in result:
        return
    for group, search in SEARCH.items():
        if name != search:
            continue
        entry = progress[group]
        queries = result.get("document_results", result.get("results", []))
        row_groups = result.get("row_results", [])
        rows = result.get("hits", []) + [hit for q in row_groups for hit in q["hits"]]
        documents = [hit for query in queries for hit in query["hits"]]
        # Existing-graph search returns both document and row hits. A read at
        # either returned position counts, with its original evidence type.
        hits = rows + documents if group == "existing_graph" else (rows or documents)
        entry["searched"] = True
        entry["had_matches"] = bool(entry.get("had_matches") or result.get("total") or any(q["total"] for q in row_groups)
                                    or any(query["matched"] for query in queries))
        targets = entry.setdefault("targets", [])
        for hit in hits:
            target = {"source_id": hit.get("source_id") or hit["id"],
                      "offset": hit.get("text_offset", 0), "path_id": hit.get("path_id")}
            if "read_order" in entry and target["path_id"]:
                target.update(schema_id=hit.get("schema_id"), bridge=hit.get("row", {}).get("bridge"))
            if target not in targets:
                targets.append(target)
        return
    if name not in ("okf_browse", *READ.values()) or not result.get("packet_id"):
        return
    for doc in result["documents"]:
        group = classify(doc["id"], doc.get("document_type", ""))
        entry = progress.get(group, {})
        start = doc["text_offset"]
        paths = {path["path_id"] for path in doc.get("visible_paths", [])}
        if paths and "row_reviews" in entry and name in READ.values():
            path_id, = paths
            entry["row_reviews"][result["packet_id"]] = {"source_id": doc["id"], "path_id": path_id}
            if "read_order" in progress.get("existing_graph", {}):
                entry["row_reviews"][result["packet_id"]]["evidence_quote"] = doc["text"]
            if "read_order" in entry:
                entry["read_order"].append(result["packet_id"])
                receipt = entry["row_reviews"][result["packet_id"]]
                receipt["bridge"] = doc["visible_paths"][0].get("row", {}).get("bridge")
                if doc.get("schema_id"):
                    receipt["schema_id"] = doc["schema_id"]
        for target in entry.get("targets", []):
            if target["source_id"] != doc["id"]:
                continue
            located = (target["path_id"] in paths if target["path_id"] else
                       start <= target["offset"] < start + len(doc["text"]))
            if located:
                entry["opened"] = {"source_id": doc["id"], "packet_id": result["packet_id"],
                                   "text_offset": start, "path_id": target["path_id"]}
                break


# For a worked input to graph_comparison(), see
# test_graph_alternative_recovery_after_exp40_response in
# ../../../tests/test_independent_experiment_policy.py.
def graph_comparison(entry):
    """Derive the comparison from persisted search hits, read receipts and decisions."""
    by_key = {(t["source_id"], t["path_id"]): t for t in entry.get("targets", []) if t.get("path_id")}
    reads = {}
    for packet in entry["read_order"]:
        row = entry["row_reviews"][packet]
        key = (row["source_id"], row["path_id"])
        # A repeated read must not hide an earlier decision on the same path.
        if key not in reads or row.get("concept_ids") or row.get("unused_reason"):
            reads[key] = {**by_key.get(key, {}), **row, "packet_id": packet}
    if not reads:
        if by_key:
            return {"status": "choose_row", "rows": list(by_key.values())}
        return {"status": "no_row_returned" if entry.get("searched") else "awaiting_search"}

    first_key, first = next(iter(reads.items()))
    result = {"first_packet_id": first["packet_id"]}
    current = first
    if first.get("unused_reason") and not first.get("concept_ids"):
        alternatives = []
        for key, target in {**by_key, **reads}.items():
            if key == first_key:
                continue
            for field in ("schema_id", "bridge"):
                if first.get(field) and target.get(field) and first[field] != target[field]:
                    alternatives.append({**target, "differs_by": field})
                    break
        alternatives.sort(key=lambda row: row["differs_by"] != "schema_id")
        if not alternatives:
            return {**result, "status": "no_alternative_returned"}
        current = next((r for r in alternatives if r.get("packet_id")), None)
        if current is None:
            return {**result, "status": "choose_row", "rows": alternatives}
        result["alternative_packet_id"] = current["packet_id"]
        result["differs_by"] = current["differs_by"]
    status = "opened"
    if current.get("concept_ids"):
        status = "registered"
    elif current.get("unused_reason"):
        status = "unused"
    return {**result, "status": status, "packet_id": current["packet_id"],
            "source_id": current["source_id"], "path_id": current["path_id"]}


# A search hit identifies a possible source. A successful read provides the evidence used to
# decide whether that source supports a concept.
def search_read_gaps(progress):
    gaps = []
    for group, entry in progress.items():
        if not entry.get("searched"):
            gaps.append({"collection": group, "pending_tool": SEARCH[group]})
        elif entry.get("had_matches") and not entry.get("opened"):
            reader = READ[group] if "row_reviews" in entry else "okf_browse"
            message = {"collection": group, "pending_tool": reader}
            if targets := entry.get("targets"):
                target = targets[0]
                args = {"source_id": target["source_id"]}
                if target["path_id"]:
                    args["path_id"] = target["path_id"]
                else:
                    args["text_offset"] = target["offset"]
                message["arguments"] = args
            gaps.append(message)
    return gaps


def followup_gaps(progress):
    gaps = search_read_gaps(progress)
    for entry in progress.values():
        for packet, row in entry.get("row_reviews", {}).items():
            if not row.get("concept_ids") and not row.get("unused_reason"):
                gaps.append({"packet_id": packet, "status": "unreviewed"})
    return gaps


def classify(source, kind):
    if source.startswith("addiction-kb/predictions/"):
        return "predicted_edges"
    if source.startswith("addiction-kb/"):
        return "existing_graph"
    if kind.casefold() == "literature evidence":
        return "literature"
    return None


def proposal(entry, group):
    """Translate one source-local candidate into the persistent registration contract."""
    if not isinstance(entry, dict):
        return entry
    concept, source, packet = (entry.get(k) for k in ("concept", "source_id", "packet_id"))
    rationale = entry.get("rationale")
    paths = entry.get("path_ids", [])
    origin = {"concept": concept, "packet_id": packet, "source_id": source,
              "evidence_quote": entry.get("evidence_quote", concept),
              "outcome_evidence_status": entry.get("outcome_evidence_status", "not_established"),
              "path_citations": [{"source_id": source, "packet_id": packet, "path_id": path,
                                  "reason": rationale} for path in paths] if isinstance(paths, list) else None}
    return {"predictor_concepts": [concept], "source_ids": [source], "rationale": rationale,
            "source_tags": [group], "concept_origins": [origin]}
