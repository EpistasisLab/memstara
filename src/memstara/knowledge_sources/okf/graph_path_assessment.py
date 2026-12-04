# To trace how this module is used, follow its import in okf_exploration.py and
# experiment_policy.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_graph_path_assessment.py and
# ../../../tests/test_okf_bundle_surface.py.
"""Per-concept accounting of cited and excluded graph paths returned to the hypothesis writer."""
import json

VERSION = "concept_path_review_v2"

GRAPH_EXPLORATION = (
    "Search the available OKF sections for leads relevant to the research perspective. When both "
    "literature and a knowledge graph are available, browse relevant literature and graph sources, "
    "including prediction rows when available, before registering concepts. Consider a measurable "
    "concept suggested by a graph relationship even when the outcome is absent from the row or no "
    "paper has tested the relationship. Explain why the concept is relevant and identify the link "
    "to the study outcome as a hypothesis. Cite the exact row when it inspired the concept, including "
    "when literature also supports it. Keep observed and predicted relations distinct. For each "
    "concept, assess at least one available row if any were returned and record the rows actually "
    "used or excluded. A weak or unrelated row may be excluded with its specific reason. "
    "No source type has a citation quota."
)


# For a worked input to offered_paths(), see test_review_inventory_ends_before_the_proposal_turn
# in ../../../tests/test_graph_path_assessment.py.
def offered_paths(messages):
    """Index successful browse replies visible before the current assistant turn."""
    offered = {}
    browse_calls = set()
    last_turn = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=0)
    for message in messages[:last_turn]:
        if message["role"] == "assistant":
            browse_calls = {c["id"] for c in message.get("tool_calls", [])
                            if c["function"]["name"] in {"okf_browse", "okf_read_random", "okf_read_literature_passage",
                                                      "okf_read_graph_path", "okf_read_predicted_edge"}}
        elif ((message["role"] == "tool" and message.get("tool_call_id") in browse_calls)
              or (message["role"] == "user" and message.get("name") in ("controller_graph_read", "controller_source_read"))):
            reply = json.loads(message["content"])
            if reply.get("packet_id") and not reply.get("error"):
                offered[reply["packet_id"]] = {
                    (doc["id"], path["path_id"]) for doc in reply["documents"] if not doc.get("error")
                    for path in doc.get("visible_paths", [])
                }
    return offered


# For a worked input to validate_path_decision(), see test_invalid_or_contradictory_declaration in
# ../../../tests/test_graph_path_assessment.py.
def validate_path_decision(decision, used, offered, *, version):
    if version != VERSION:
        raise ValueError("Unsupported graph path assessment policy")
    if not isinstance(decision, dict) or decision.get("declaration") not in ("reviewed", "none_reviewed"):
        raise ValueError("Declare reviewed or none_reviewed for each concept")
    groups = decision.get("excluded")
    if not isinstance(groups, list):
        raise ValueError("Supply excluded path groups, or []")
    accounted = set()
    for citation in used:
        key = (citation["source_id"], citation["path_id"])
        if key not in offered.get(citation["packet_id"], ()):
            raise ValueError("Cited path was not offered to this writer before submission")
        accounted.add(key)
    excluded = []
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Supply a document and path IDs for each exclusion")
        packet, source = group.get("packet_id"), group.get("source_id")
        ids, reason = group.get("path_ids"), group.get("reason")
        if not all(isinstance(v, str) and v.strip() for v in (packet, source, reason)):
            raise ValueError("Each exclusion requires a packet, source and reason")
        if not isinstance(ids, list) or not ids or not all(isinstance(p, str) for p in ids):
            raise ValueError("Each exclusion requires nonempty path_ids")
        for path in ids:
            key = (source, path)
            if key not in offered.get(packet, ()):
                raise ValueError("Excluded path was not offered in the specified source packet")
            if key in accounted:
                raise ValueError("A path may be used or excluded only once per concept")
            accounted.add(key)
        excluded.append(dict(packet_id=packet, source_id=source, path_ids=ids, reason=reason.strip()))
    reviewed = decision["declaration"] == "reviewed"
    if reviewed != bool(accounted):
        raise ValueError("Declare reviewed only with cited or excluded paths; otherwise declare none_reviewed")
    available = set().union(*offered.values())
    if available and not reviewed:
        raise ValueError("Assess a visible graph row for this concept. Cite it if used or record its path ID and exclusion reason.")
    return {"version": version, "declaration": decision["declaration"], "excluded": excluded,
            "offered_packets": sorted(offered), "offered_count": len(available),
            "status": decision["declaration"] if available else "no_paths_offered",
            "unconfirmed_count": len(available - accounted) if reviewed else 0}


# For a worked input to missing_prediction_evidence(), see
# test_prediction_review_checks_visible_hits_without_forcing_citation in
# ../../../tests/test_graph_path_assessment.py.
def missing_prediction_evidence(messages, origins=()):
    """Check completed searches and reads visible before this decision."""
    searched = False
    hits = set()
    calls = {}
    last = max((i for i, message in enumerate(messages) if message["role"] == "assistant"), default=0)
    for message in messages[:last]:
        if message["role"] == "assistant":
            calls = {c["id"]: c["function"]["name"] for c in message.get("tool_calls", [])}
        elif message["role"] == "tool" and calls.get(message["tool_call_id"]) in {
                "okf_search_prediction_edges", "okf_search_link_predictions"}:
            reply = json.loads(message["content"])
            if "error" not in reply and isinstance(reply.get("hits"), list):
                if reply.get("total") == 0 or reply["hits"]:
                    searched = True
                hits.update((h["source_id"], h["path_id"]) for h in reply["hits"])
    if not searched:
        return "Search prediction edges using a relevant endpoint phrase before deciding."
    if not hits:
        return ""
    visible = set().union(*offered_paths(messages).values()) & hits
    if not visible:
        return "Open a returned prediction row with okf_browse using its source_id and text_offset before deciding."
    for origin in origins:
        decisions = {(r.get("source_id"), r.get("path_id")) for r in origin.get("path_citations", [])}
        for group in origin.get("path_review", {}).get("excluded", []):
            decisions.update((group.get("source_id"), path) for path in group.get("path_ids", []))
        if not decisions & visible:
            return ("Assess a returned prediction row for this concept. Cite it if it inspired or "
                    "supports the concept, or give its specific exclusion reason in path_review.")
    return ""
