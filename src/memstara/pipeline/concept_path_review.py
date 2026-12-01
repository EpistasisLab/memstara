"""Per-concept review of graph paths returned to the hypothesis writer."""
import json

VERSION = "concept_path_review_v1"


def offered_paths(messages):
    """Index successful browse replies visible before the current assistant turn."""
    offered = {}
    browse_calls = set()
    last_turn = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=0)
    for message in messages[:last_turn]:
        if message["role"] == "assistant":
            browse_calls = {c["id"] for c in message.get("tool_calls", [])
                            if c["function"]["name"] == "okf_browse"}
        elif message["role"] == "tool" and message.get("tool_call_id") in browse_calls:
            reply = json.loads(message["content"])
            if reply.get("packet_id") and not reply.get("error"):
                offered[reply["packet_id"]] = {
                    (doc["id"], path["path_id"]) for doc in reply["documents"] if not doc.get("error")
                    for path in doc.get("visible_paths", [])
                }
    return offered


def validate_review(review, used, offered):
    if not isinstance(review, dict) or review.get("declaration") not in ("reviewed", "none_reviewed"):
        raise ValueError("Declare reviewed or none_reviewed for each concept")
    groups = review.get("excluded")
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
    reviewed = review["declaration"] == "reviewed"
    if reviewed != bool(accounted):
        raise ValueError("Declare reviewed only with cited or excluded paths; otherwise declare none_reviewed")
    available = set().union(*offered.values())
    return {"version": VERSION, "declaration": review["declaration"], "excluded": excluded,
            "offered_packets": sorted(offered), "offered_count": len(available),
            "status": review["declaration"] if available else "no_paths_offered",
            "unconfirmed_count": len(available - accounted) if reviewed else 0}
