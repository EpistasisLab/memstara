"""Verify archived OKF packets and their graph path claims for a feature audit."""
import hashlib
import json
import re


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def provenance(root, tag, contract, concept, no_knowledge):
    origins = [o for o in contract.get("concept_origins", []) if isinstance(o, dict) and o.get("concept") == concept]
    if no_knowledge:
        return (
            "Review required - No Knowledge includes an OKF source claim"
            if origins
            else "Not applicable - No Knowledge (no OKF source claim)"
        ), {}, ""
    if len(origins) != 1:
        return "Unverified - no unique concept-origin record", {}, ""
    origin = origins[0]
    packet_id = origin.get("packet_id", "")
    # Never allow a model-provided packet ID to read outside the evidence folder.
    if not isinstance(packet_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", packet_id):
        return "Unverified - invalid source packet ID", origin, ""
    folder = (root / "question_source_packets").resolve()
    path = (folder / (packet_id + ".json")).resolve()
    if not path.is_relative_to(folder):
        return "Unverified - source packet outside evidence directory", origin, ""
    try:
        packet = read(path)
        docs = [d for d in packet.get("documents", []) if d.get("id") == origin.get("source_id") and not d.get("error")]
        text = docs[0].get("text", "") if len(docs) == 1 else ""
        quote = origin.get("evidence_quote")
        verified = bool(
            text
            and quote
            and concept
            and quote in text
            and (concept.casefold() in quote.casefold() or origin.get("concept_label_basis") == "agent_interpretation")
            and hashlib.sha256(text.encode()).hexdigest() == origin.get("source_text_sha256")
            and packet.get("run_tag") == tag
            and contract.get("origin_wave") is not None
            and packet.get("origin_wave") == contract["origin_wave"]
        )
    except (OSError, ValueError, TypeError, AttributeError):
        verified = False
    return (
        "Verified - cited excerpt, source hash, run and wave match"
        if verified
        else "Unverified - stored text, quote, hash, run or wave mismatch"
    ), origin, text if verified else ""


def concept_source_category(status, origin):
    if status.startswith("Not applicable - No Knowledge"):
        return "No Knowledge"
    if not status.startswith("Verified -"):
        return "Unknown"
    category = origin.get("source_category")
    if not category:
        folder, separator, _ = origin["source_id"].partition("/")
        category = folder if separator and folder else "Other"
    if category == "hiv-suppression":
        return "Literature (HIV viral suppression)"
    return category


# For a worked input to proposal_path_candidates(), see
# test_proposal_candidates_are_not_declared_paths in ../../../tests/test_feature_audit.py.
def proposal_path_candidates(origin, text):
    """Recover quote locations in archived relationship tables, never infer declared use."""
    if not text:
        return "unknown", "Concept source unverified", [], "No verified proposal excerpt available."
    if "path_citations" in origin:
        links = origin["path_citations"]
        if not links:
            return "not_applicable", "Source text only", [], "The agent cited text without declaring a KG path."
        kinds = ", ".join(sorted({link["status"] for link in links}))
        return kinds, "source_validated_declared_use", links, "The agent cited these rows when proposing the concept."
    links = []
    header = []
    predicted_section = False
    for line in text.splitlines():
        if line.startswith("#"):
            predicted_section = line.lstrip("# ").casefold().startswith("predicted edges")
        if not line.startswith("|"):
            header = []
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if not cells[0].isdigit():
            if cells[0] in {"#", "id", "overall rank"}:
                header = [cell.casefold() for cell in cells]
            elif not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                header = []
            continue
        if len(header) != len(cells) or origin["evidence_quote"] not in line:
            continue
        edge = {"source", "target"} <= set(header)
        if not (edge or "bridge" in header or "path" in header or "evidence" in header):
            continue
        fields = dict(zip(header, cells))
        kind = fields.get("evidence", "").lower()
        if kind not in {"observed", "predicted", "mixed"}:
            kind = "predicted" if edge and predicted_section else "unknown"
        links.append({"source_id": origin["source_id"], "path_id": cells[0], "status": kind,
                      "validation": "candidate_only", "packet_id": origin["packet_id"],
                      "source_text_sha256": origin["source_text_sha256"], "row": fields})
    if not links:
        return "unknown", "No identifiable path row in excerpt", [], "Concept verified; specific path use was not recorded."
    kinds = ", ".join(sorted({link["status"] for link in links}))
    validation = "Single candidate in excerpt" if len(links) == 1 else "Multiple candidates in excerpt"
    return f"Candidate: {kinds}", validation, links, "Archived quote locations only; agent use of these paths is unconfirmed."


def path_attribution(evaluation, tag, trial, concept, column, no_knowledge):
    """Export recorded per-feature links only; never infer use from shared sources."""
    from memstara.path_reporting import VERSION as PATH_VERSION, digest, obj

    if no_knowledge:
        return "not_applicable", "Not applicable", [], "No Knowledge; no OKF path information used"
    provenance_record = obj(evaluation.get("knowledge_provenance"))
    record = obj(provenance_record.get("path_reporting"))
    if not record:
        return "unknown", "unresolved", [], "No saved path provenance; no retrospective inference from the current OKF"
    if (provenance_record.get("run_tag") != tag or provenance_record.get("trial") != trial
            or record.get("version") != PATH_VERSION
            or record.get("evidence_sha256") != digest({k: v for k, v in record.items() if k != "evidence_sha256"})):
        return "unknown", "unresolved", [], "Path record execution identity, version or integrity check failed"
    if not isinstance(record.get("paths"), list) or not isinstance(record.get("features"), list):
        return "unknown", "unresolved", [], "Malformed path record"
    links = []
    for feature in record["features"]:
        if not isinstance(feature, dict) or feature.get("column") != column:
            continue
        feature_links = feature.get("links", [])
        if not isinstance(feature_links, list):
            return "unknown", "unresolved", [], "Malformed feature-path links"
        for link in feature_links:
            if not isinstance(link, dict) or link.get("concept") != concept:
                continue
            paths = [p for p in record["paths"] if isinstance(p, dict)
                     and p.get("source_id") == link.get("source_id") and p.get("path_id") == link.get("path_id")]
            path = paths[0] if len(paths) == 1 else {}
            valid = (link.get("validation") == "source_validated_declared_use"
                     and link.get("status") in {"observed", "predicted", "mixed"}
                     and path.get("status") == link.get("status")
                     and bool(path.get("parsed_source_sha256")) and not path.get("diagnostic"))
            item = {"source_id": link.get("source_id"), "path_id": link.get("path_id"),
                    "status": link["status"] if valid else "unknown",
                    "validation": "source_validated_declared_use" if valid else "unresolved"}
            if item not in links:
                links.append(item)
    if not links:
        return "unknown", "unresolved", [], "No explicit path attribution for this concept and feature"
    statuses = [s for s in ("observed", "predicted", "mixed", "unknown") if any(x["status"] == s for x in links)]
    verified = all(x["validation"] == "source_validated_declared_use" for x in links)
    return ("; ".join(statuses), "source_validated_declared_use" if verified else "unresolved", links,
            "Recorded agent-declared use checked against saved sources; not clinical or literature-novelty validation")


def audit_mapping(root, tag, origin_contract, concept, no_knowledge, evaluation, trial, column):
    status, origin, verified_text = provenance(root, tag, origin_contract, concept, no_knowledge)
    cited_sources = [{k: v for k, v in origin.items() if k != "additional_sources"}] if origin else []
    source_categories = [concept_source_category(status, origin)]
    for extra in origin.get("additional_sources", []):
        extra_status, _, _ = provenance(root, tag, {**origin_contract, "concept_origins": [extra]}, concept, no_knowledge)
        cited_sources.append(extra)
        source_categories.append(concept_source_category(extra_status, extra))
        if not extra_status.startswith("Verified -"):
            status = extra_status
    path_status, path_validation, path_links, path_note = path_attribution(
        evaluation, tag, trial, concept, column, no_knowledge
    )
    feature_path_verified = path_validation == "source_validated_declared_use"
    path_scope = "Feature selection"
    if evaluation.get("exploration_id") and not no_knowledge:
        path_scope = "Hypothesis concept proposal"
        path_origin = origin
        if origin.get("additional_sources"):
            path_origin = {**origin, "path_citations": [p for s in cited_sources for p in s.get("path_citations", [])]}
            if not status.startswith("Verified -"):
                verified_text = ""
        path_status, path_validation, path_links, path_note = proposal_path_candidates(path_origin, verified_text)
    elif no_knowledge:
        path_scope = "No Knowledge"
    return (status, origin, cited_sources, source_categories, path_status, path_validation,
            path_links, path_note, feature_path_verified, path_scope)
