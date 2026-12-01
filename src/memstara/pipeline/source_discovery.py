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
INSTRUCTIONS = (
    "This independent discovery session overrides any skill instructions about consulting other "
    "collections, confirming a hypothesis, or filtering candidates by strength of support. Use only "
    "the assigned collection. Search and browse to discover potential predictor concepts, then register "
    "every distinct candidate you identify promptly. The quote establishes where a concept was found. "
    "Register it even if direct evidence for the outcome is absent, indirect, weak, or null. Record "
    "outcome_evidence_status for each concept and explain uncertainty in the rationale. Preserve the "
    "provenance of predicted edges by citing the actual row when used. Do not invent support. You may "
    "finish without candidates if you found none. Do not omit a discovered candidate for lack of evidence. "
    "Five model turns are available. Open a promising example immediately by source_id, then "
    "register before continuing to search. Submit compact entries using the offered tool schema, "
    "one concept per entry. Use a concise concept label and quote the source text exactly."
)


def begin(state, system, plan, group, turns):
    state["source_start"] = len(state["messages"])
    state["source_turn_start"] = turns
    state["source_group"] = group
    state["finished"] = False
    initial = {"target": plan["y_column"], "objective": plan.get("question"),
               "collection": group}
    instructions = INSTRUCTIONS
    if plan["hypothesis_policy"].get("random_read") == RANDOM_READ:
        instructions = instructions.replace("Open a promising example immediately by source_id", "Call okf_read_random first")
        instructions += (" The first draw size is randomized. Use returned text or graph rows immediately. "
                         "Open literature sections by their character offsets. Based on what you find, "
                         "register candidates, follow up with a search, or draw again. On later draws "
                         "choose a smaller count for depth or a larger count for breadth.")
        state["draw_number"] = 0
        state["read_items"] = []
    elif group == "all":
        sampling = ("Each call draws one unseen item independently from each available source."
                    if plan["hypothesis_policy"].get("random_read") == PER_SOURCE
                    else "Each call draws exactly one unseen item from their combined pool.")
        instructions = (
            "Explore literature, existing graph paths, and predicted edges in one conversation. "
            "Call okf_read_random first. " + sampling + " "
            "Follow up in any collection. Register every distinct candidate from opened source text, "
            "even without direct outcome evidence. Copy an exact supporting quote, packet and source ID. Cite rows "
            "that inspired it and record outcome_evidence_status separately. Up to 15 turns are available."
        )
        if plan["hypothesis_policy"].get("source_followup") in (SEARCH_AND_OPEN, TYPED_READ):
            instructions += (
                " After the first draw, choose terms independently for each collection using the objective, "
                "skill and that collection's own clues. Search all three early; you may batch calls. "
                "For each collection with hits, choose a promising hit and use okf_browse at its source_id "
                "and text_offset. For a predicted endpoint hit inspect its actual row. If no hits are found, "
                "you may refine the query or continue. Register plausible concepts from any source; "
                "a search or read does not require proposing or citing a concept."
            )
            state["source_followup"] = {group_name: {} for group_name in SEARCH}
            if plan["hypothesis_policy"].get("source_followup") == TYPED_READ:
                instructions = instructions.replace("use okf_browse at its source_id and text_offset",
                                                    "use its source-specific reader")
                instructions += (
                    " Send each independent topic as one array entry. Select a literature hit by source_id "
                    "and text_offset, a graph path or predicted edge by source_id and path_id from row_results. "
                    "For existing graph document hits, read the returned source and passage offset. For predicted edge hits, inspect the returned row. A row receipt links "
                    "its exact path automatically to each concept registered from it. For each specifically read "
                    "row that yields no concept, call record_unused_row with its packet_id and your reason. "
                    "Batch independent calls early. Do not cite a reviewed but unused row as evidence."
                )
                if plan["hypothesis_policy"].get("candidate_retention") == EXPLORATORY:
                    instructions += (
                        " Inspect each named endpoint, intermediate or measurement for a candidate in scope. "
                        "Register each plausible predictor even when the mechanism is hard to explain, the "
                        "prediction is low-ranked, evidence is null, or no paper confirms it. State what the "
                        "source actually contains and what remains unknown; use not_established for an "
                        "unknown outcome relationship. Do not invent a mechanism or an expected direction. "
                        "Use record_unused_row only when no new eligible predictor can be named. Give "
                        "a concrete eligibility reason; uncertainty alone is not a reason to omit a lead."
                    )
                if plan["hypothesis_policy"].get("concept_label_policy") == AGENT_LABEL:
                    instructions += (
                        " You may name a candidate in your own words. If the label changes the meaning or "
                        "scope of the quoted measurement, explain the difference in the rationale and mark "
                        "the outcome relationship as uncertain where appropriate. The evidence_quote must "
                        "be an exact excerpt from the opened packet."
                    )
                if plan["hypothesis_policy"].get("read_each_before_registration"):
                    instructions += (
                        " Before your first registration, search all three collections and open at least "
                        "one returned hit from each collection with matches. You may batch the three searches "
                        "and then batch independent reads. A zero-hit search completes that collection. "
                        "The initial random draw does not replace these reads. Registration becomes available "
                        "once the required reads are complete; you may then submit any number of concepts "
                        "from any of the sources."
                    )
                for entry in state["source_followup"].values():
                    entry["row_reviews"] = {}
        state.update(draw_number=0, read_items=[])
    else:
        initial["overview"] = state["source_overview"][group]
    state["messages"].extend([{"role": "system", "content": system + "\n\n" + instructions},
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
            gaps.append("Search with " + SEARCH[group])
        elif entry.get("had_matches") and not entry.get("opened"):
            reader = READ[group] if "row_reviews" in entry else "okf_browse"
            message = "Open a returned " + group + " hit at its matching position with " + reader
            if targets := entry.get("targets"):
                target = targets[0]
                args = {"source_id": target["source_id"]}
                if target["path_id"]:
                    args["path_id"] = target["path_id"]
                else:
                    args["text_offset"] = target["offset"]
                message += "; one exact call is " + reader + "(" + json.dumps(args) + ")"
            gaps.append(message)
    return gaps


def followup_gaps(progress):
    gaps = search_read_gaps(progress)
    for entry in progress.values():
        for packet, row in entry.get("row_reviews", {}).items():
            if not row.get("concept_ids") and not row.get("unused_reason"):
                gaps.append(f"Register concepts from packet {packet} or record_unused_row with a reason")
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
