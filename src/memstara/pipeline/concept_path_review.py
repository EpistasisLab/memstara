"""Per-concept review of graph paths returned to the hypothesis writer."""
import json

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")

PREVIOUS_VERSION = "concept_path_review_v1"
VERSION = "concept_path_review_v2"

GRAPH_EXPLORATION = _guidance_text("search_the_available_okf_sections_for")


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
        elif message["role"] == "tool" and message.get("tool_call_id") in browse_calls:
            reply = json.loads(message["content"])
            if reply.get("packet_id") and not reply.get("error"):
                offered[reply["packet_id"]] = {
                    (doc["id"], path["path_id"]) for doc in reply["documents"] if not doc.get("error")
                    for path in doc.get("visible_paths", [])
                }
    return offered


def validate_review(review, used, offered, *, version):
    if not isinstance(review, dict) or review.get("declaration") not in ("reviewed", "none_reviewed"):
        raise ValueError(_guidance_text("declare_reviewed_or_none_reviewed_for"))
    groups = review.get("excluded")
    if not isinstance(groups, list):
        raise ValueError(_guidance_text("supply_excluded_path_groups_or"))
    accounted = set()
    for citation in used:
        key = (citation["source_id"], citation["path_id"])
        if key not in offered.get(citation["packet_id"], ()):
            raise ValueError(_guidance_text("cited_path_was_not_offered_to"))
        accounted.add(key)
    excluded = []
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError(_guidance_text("supply_a_document_and_path_ids"))
        packet, source = group.get("packet_id"), group.get("source_id")
        ids, reason = group.get("path_ids"), group.get("reason")
        if not all(isinstance(v, str) and v.strip() for v in (packet, source, reason)):
            raise ValueError(_guidance_text("each_exclusion_requires_a_packet_source"))
        if not isinstance(ids, list) or not ids or not all(isinstance(p, str) for p in ids):
            raise ValueError(_guidance_text("each_exclusion_requires_nonempty_path_ids"))
        for path in ids:
            key = (source, path)
            if key not in offered.get(packet, ()):
                raise ValueError(_guidance_text("excluded_path_was_not_offered_in"))
            if key in accounted:
                raise ValueError(_guidance_text("a_path_may_be_used_or"))
            accounted.add(key)
        excluded.append(dict(packet_id=packet, source_id=source, path_ids=ids, reason=reason.strip()))
    reviewed = review["declaration"] == "reviewed"
    if reviewed != bool(accounted):
        raise ValueError(_guidance_text("declare_reviewed_only_with_cited_or"))
    available = set().union(*offered.values())
    if version == VERSION and available and not reviewed:
        raise ValueError(_guidance_text("assess_a_visible_graph_row_for"))
    return {"version": version, "declaration": review["declaration"], "excluded": excluded,
            "offered_packets": sorted(offered), "offered_count": len(available),
            "status": review["declaration"] if available else "no_paths_offered",
            "unconfirmed_count": len(available - accounted) if reviewed else 0}


def prediction_review_gap(messages, origins=()):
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
        return _guidance_text("search_prediction_edges_using_a_relevant")
    if not hits:
        return ""
    visible = set().union(*offered_paths(messages).values()) & hits
    if not visible:
        return _guidance_text("open_a_returned_prediction_row_with")
    for origin in origins:
        decisions = {(r.get("source_id"), r.get("path_id")) for r in origin.get("path_citations", [])}
        for group in origin.get("path_review", {}).get("excluded", []):
            decisions.update((group.get("source_id"), path) for path in group.get("path_ids", []))
        if not decisions & visible:
            return _guidance_text("assess_a_returned_prediction_row_for")
    return ""
