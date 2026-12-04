# To trace how this module is used, follow its import in ../control/retry.py and
# okf_exploration.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_source_extraction.py.
"""Extract predictor concepts from verified reading receipts before feature matching."""
import json

from memstara.knowledge_sources.okf import source_discovery

VERSION = "multi_source_candidates_v2"
TOOL = "submit_all_predictor_concepts"


def evidence_by_source(messages):
    """Only expose text from successful reads. Source IDs and citations are server-owned."""
    groups = {name: {} for name in source_discovery.SEARCH}
    readers = {"okf_read_random", *source_discovery.READ.values()}
    calls = {c["id"] for m in messages for c in m.get("tool_calls", []) if c["function"]["name"] in readers}
    for msg in messages:
        if not ((msg["role"] == "tool" and msg.get("tool_call_id") in calls)
                or (msg["role"] == "user" and msg.get("name") in ("controller_graph_read", "controller_source_read"))):
            continue
        result = json.loads(msg["content"])
        if "error" in result or not result.get("packet_id"):
            continue
        for doc in result.get("documents", []):
            group = source_discovery.classify(doc["id"], doc.get("document_type", ""))
            paths = doc.get("visible_paths", [])
            if group not in groups or len(paths) > 1 or not doc.get("text", "").strip():
                continue
            path_ids = [p["path_id"] for p in paths]
            text = doc["text"]
            for start in range(0, len(text), 2000):
                quote = text[start:start + 2000]
                if quote.strip():
                    key = (doc["id"], tuple(path_ids), doc.get("text_offset", 0) + start, quote)
                    groups[group].setdefault(key, dict(packet_id=result["packet_id"], source_id=doc["id"],
                                                       path_ids=path_ids, evidence_quote=quote))
    return {group: list(items.values()) for group, items in groups.items()}


# Resolve each source reference against the passages and rows supplied to the model.
# The saved quotations and document IDs come from those read receipts.
def extract_arguments(response, receipts, *, multi_source=False):
    calls = response.get("tool_calls", [])
    if len(calls) != 1 or calls[0]["function"]["name"] != TOOL:
        raise ValueError("missing_source_submission")
    args = json.loads(calls[0]["function"]["arguments"])
    candidates = args["all_candidates"]
    reason = args.get("no_candidate_reason", "")
    if not isinstance(candidates, list) or not isinstance(reason, str) or (not candidates and not reason.strip()):
        raise ValueError("invalid_source_submission")
    receipt_indices = {row["source_ref"]: i for i, row in enumerate(receipts)} if multi_source else {}
    proposals = []
    for c in candidates:
        if multi_source:
            refs = c["sources"]
            if not isinstance(refs, list) or not refs or not all(isinstance(ref, str) and ref in receipt_indices for ref in refs):
                raise ValueError("invalid_candidate_sources")
            indices = [receipt_indices[ref] for ref in refs]
        else:
            indices = [c["evidence_index"]]
        if (not isinstance(indices, list) or not indices or
                any(type(i) is not int or not 0 <= i < len(receipts) for i in indices)):
            raise ValueError("invalid_evidence_index")
        if not all(isinstance(c[k], str) and c[k].strip() for k in ("concept", "rationale")):
            raise ValueError("invalid_candidate")
        cited = [source_discovery.proposal({**receipts[i], "concept": c["concept"],
                                            "rationale": c["rationale"]}, "all")
                 for i in sorted(set(indices))]
        proposal = cited[0]
        if len(cited) > 1:
            proposal["concept_origins"][0]["additional_sources"] = [p["concept_origins"][0] for p in cited[1:]]
            proposal["source_ids"] = list(dict.fromkeys(p["source_ids"][0] for p in cited))
        proposals.append(proposal)
    return proposals, reason


# For a worked input to collect(), see test_collect_every_source_and_replay_without_reregistering
# in ../../../tests/test_source_extraction.py.
def collect(conn, run, state, plan, wave, ask, save, make_tool, wait):
    """Project reader receipts into the shared concept-registration workflow."""
    from memstara.pipeline.candidate_extraction import collect_from_receipts

    groups = evidence_by_source(state["messages"][state["source_start"]:])
    pooled = plan.get("hypothesis_policy", {}).get("source_candidate_extraction") == VERSION
    return collect_from_receipts(conn, run, state, plan, wave, ask, save, make_tool, wait,
                                 groups=groups, multi_source=pooled, tool_name=TOOL,
                                 extract_arguments=extract_arguments)
