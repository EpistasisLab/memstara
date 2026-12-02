"""Source-local discovery sessions share the matcher, but never a model transcript."""
import json

VERSION = "independent_sources_v1"
POOLED = "pooled_single_draw_v1"
PER_SOURCE = "one_per_source_v1"
SHARED = (POOLED, PER_SOURCE)
SEARCH_AND_OPEN = "search_and_open_each_v1"
TYPED_READ = "source_evidence_units_v1"
READ = {"literature": "okf_read_literature_passage", "existing_graph": "okf_read_graph_path",
        "predicted_edges": "okf_read_predicted_edge"}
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
    state["messages"].extend([{"role": "system", "content": system},
                              {"role": "user", "content": json.dumps(initial, ensure_ascii=False)}])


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
        for target in entry.get("targets", []):
            if target["source_id"] != doc["id"]:
                continue
            located = (target["path_id"] in paths if target["path_id"] else
                       start <= target["offset"] < start + len(doc["text"]))
            if located:
                entry["opened"] = {"source_id": doc["id"], "packet_id": result["packet_id"],
                                   "text_offset": start, "path_id": target["path_id"]}
                break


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
            "okf_tags": [group], "concept_origins": [origin]}
