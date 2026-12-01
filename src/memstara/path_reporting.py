"""Source-relative path disclosure; advisory only, never a selection policy.

Evidence is agent-declared use checked against archived annotations, not proof of
internal reasoning or clinical validity. Historical handoffs remain unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy

VERSION = "path_provenance_v1"
KEY = "path_reporting_policy"
INSTRUCTIONS = (
    "PATH PROVENANCE DISCLOSURE: Use the supplied path_provenance record, not filenames "
    "or your own inference, to describe origins. When disclosure_required is true, "
    "identify the supplied predicted/mixed source and path IDs and affected features "
    "where attribution is resolved. State that the hypothesis is derived in part from "
    "link-predicted OKF relationships and requires independent validation. Novelty is "
    "relative to the recorded KG, not proof of literature-wide originality or causality. "
    "Keep mapping similarity, prediction confidence and ML performance distinct. "
    "Unknown or unresolved attribution must remain explicit. For not_applicable do not "
    "introduce graph content. Preserve your required sections and original analysis."
)


def obj(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def enabled(plan):
    return obj(plan).get(KEY) == VERSION


def freeze(state, previous):
    if previous is None:
        state[KEY] = VERSION
    elif KEY in previous:
        state[KEY] = previous[KEY]
    else:
        state.pop(KEY, None)


def no_knowledge(plan, trial):
    from memstara.pipeline.no_knowledge import selected
    return obj(plan.get("knowledge_policy")).get("mode") == "no_okf" or selected(plan, trial)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build(provenance, mappings, columns, claims, *, no_okf=False):
    """Join explicit links only; never attach every cited path to every feature."""
    result = {"version": VERSION, "status": "not_applicable" if no_okf else "recorded",
              "attribution": "agent_declared_use_source_validated", "scientific_validity": "not_assessed",
              "paths": [], "features": [], "diagnostics": [], "disclosure_required": False}
    if no_okf:
        result["evidence_sha256"] = digest(result)
        return result
    p = obj(provenance)
    # score_paths revalidates claims against the persisted per-execution source
    # annotations; do not trust client-declared status or supplied novelty scores.
    from memstara.novelty import score_paths
    scored = score_paths(p.get("sources", []), claims)
    # The original rationales remain in novelty.paths and feature_mapping; avoid
    # repeating unbounded agent prose in every downstream prompt.
    result["paths"] = [{k: v for k, v in row.items() if k != "rationale"} for row in scored["paths"]]
    result["diagnostics"] = list(scored["diagnostics"])
    result["coverage"] = scored["coverage"]
    result["coverage_scope"] = "Declared paths only, not the entire graph or every possible feature link"
    if any(len(obj(s.get("provenance")).get("paths", [])) >= 200 for s in p.get("sources", [])):
        result["diagnostics"].append("recorded_source_path_catalog_at_limit")
    aliases = {}
    for source in p.get("sources", []):
        if source.get("id"):
            for name in (source.get("id"), source.get("declared_ref")):
                if name:
                    aliases.setdefault(name, set()).add(source["id"])
    def canonical(name):
        hits = aliases.get(name, set())
        return next(iter(hits)) if len(hits) == 1 else None
    paths = {(r.get("source_id"), r.get("path_id")): r for r in result["paths"]}
    maps = [m for m in (mappings or []) if isinstance(m, dict)]
    uses = [c for c in (claims or []) if isinstance(c, dict)]
    for column in dict.fromkeys(columns):
        links = []
        for m in maps:
            if m.get("column") != column:
                continue
            # A mapping's explicit path ID, or a path-use declaration naming this
            # exact column and concept. Source co-occurrence is not attribution.
            ids = [m["evidence_path_id"]] if m.get("evidence_path_id") else []
            ids += [u.get("path_id") for u in uses if u.get("column") == column
                    and u.get("concept") == m.get("concept")
                    and canonical(u.get("source_id")) == canonical(m.get("source_id"))]
            for pid in dict.fromkeys(ids):
                path = paths.get((canonical(m.get("source_id")), pid))
                valid = bool(path and path.get("status") in ("observed", "predicted", "mixed")
                             and path.get("parsed_source_sha256") and not path.get("diagnostic"))
                links.append({"concept": m.get("concept"), "retrieval_id": m.get("retrieval_id"),
                              "source_id": canonical(m.get("source_id")) or m.get("source_id"),
                              "path_id": pid, "status": path["status"] if valid else "unknown",
                              "validation": "source_validated_declared_use" if valid else "unresolved",
                              "rationale_record": "evaluation.feature_mapping"})
        result["features"].append({"column": column, "links": links,
                                   "status": "attributed" if links and all(l["validation"] != "unresolved" for l in links)
                                   else "unresolved"})
    result["disclosure_required"] = any(r.get("status") in ("predicted", "mixed")
                                        and r.get("parsed_source_sha256") and not r.get("diagnostic")
                                        for r in result["paths"])
    if any(f["status"] == "unresolved" for f in result["features"]):
        result["diagnostics"].append("unresolved_feature_attribution")
    if result["diagnostics"] or any(r.get("status") == "unknown" for r in result["paths"]):
        result["status"] = "partial_or_unknown"
    result["evidence_sha256"] = digest(result)
    return result


def task_provenance(refs, config_path, *, run_tag, trial, question_id, path_uses=None,
                    snapshot=None, mappings=None, columns=None):
    from memstara.knowledge_provenance import hypothesis_provenance
    result = hypothesis_provenance(refs, config_path, run_tag=run_tag, trial=trial,
                                   question_id=question_id, path_uses=path_uses)
    if enabled(snapshot):
        result["path_reporting"] = build(result, mappings, columns or [], path_uses,
                                          no_okf=no_knowledge(snapshot, trial))
    return result


def handoff(plan, task):
    if not enabled(plan):
        return None
    trial = task["trial"]
    if task.get("run_tag") != plan.get("run_tag"):
        raise ValueError("Path provenance task belongs to another execution")
    evaluation = obj(task.get("evaluation"))
    provenance = obj(evaluation.get("knowledge_provenance"))
    if no_knowledge(plan, trial):
        evidence = build({}, [], [], [], no_okf=True)
    else:
        if provenance and (provenance.get("run_tag") != task.get("run_tag") or provenance.get("trial") != trial
                           or provenance.get("question_id") != task.get("question_id")):
            raise ValueError("Path provenance source identity mismatch")
        evidence = deepcopy(provenance.get("path_reporting"))
        if evidence is None:
            evidence = {"version": VERSION, "status": "unavailable", "paths": [], "features": [],
                        "disclosure_required": False, "diagnostics": ["no_recorded_path_reporting"]}
            evidence["evidence_sha256"] = digest(evidence)
        elif evidence.get("version") != VERSION or evidence.get("evidence_sha256") != digest(
                {k: v for k, v in evidence.items() if k != "evidence_sha256"}):
            raise ValueError("Path provenance evidence integrity mismatch")
    if plan.get("hypothesis_policy", {}).get("concept_path_citations") and not no_knowledge(plan, trial):
        origins = {}
        for mapping in evaluation.get("feature_mapping", []):
            origin = obj(mapping.get("concept_origin"))
            if "path_citations" in origin:
                origins[mapping["concept_id"]] = origin
        if origins:
            evidence["concept_origins"] = list(origins.values())
            predicted = any(path["status"] in {"predicted", "mixed"} for origin in origins.values()
                            for path in origin["path_citations"])
            evidence["disclosure_required"] |= predicted
            if evidence["status"] == "unavailable":
                evidence["status"] = "concept_origins_recorded"
            evidence["evidence_sha256"] = digest({k: v for k, v in evidence.items() if k != "evidence_sha256"})
    instructions = INSTRUCTIONS
    if any("path_review" in origin for origin in evidence.get("concept_origins", [])):
        instructions += (" For each relevant concept distinguish no paths offered, explicitly none reviewed, "
                         "used paths, documented exclusions and unconfirmed review. Explain exclusions only "
                         "from the recorded reasons. Excluded paths are not evidence of use or novelty.")
    return {"version": VERSION, "run_tag": task["run_tag"], "trial": trial,
            "source_task_id": obj(evaluation.get("interpretation_branch")).get("source_task_id", task["task_id"]),
            "question_id": task.get("question_id"), "evidence": evidence, "instructions": instructions}


def audit(handoff_record, text):
    """Conservative lexical/reference check, not a semantic correctness verdict."""
    evidence = obj(obj(handoff_record).get("evidence"))
    status = evidence.get("status")
    findings = []
    required = evidence.get("disclosure_required", False)
    references = [{"source_id": p.get("source_id"), "path_id": p.get("path_id")}
                  for p in evidence.get("paths", []) if p.get("status") in ("predicted", "mixed")
                  and p.get("parsed_source_sha256") and not p.get("diagnostic")]
    references.extend(path for origin in evidence.get("concept_origins", [])
                      for path in origin["path_citations"] if path["status"] in {"predicted", "mixed"})
    if required:
        if re.search(r"(?:no|not|without)\s+(?:any\s+)?(?:link[- ]?)?predicted\s+(?:paths?|relationships?)|"
                     r"(?:no|not)\s+(?:independent\s+)?validation\s+(?:is\s+)?(?:required|needed)", text, re.I):
            findings.append("possible_contradictory_disclosure_requires_review")
        if not re.search(r"predict(?:ed|ion|ive)", text, re.I):
            findings.append("prediction_origin_disclosure_not_detected")
        if not re.search(r"validat|unverified|not.{0,20}established", text, re.I):
            findings.append("validation_limitation_not_detected")
        if any(str(p["source_id"]) not in text or not re.search(
                r"(?<!\w)" + re.escape(str(p["path_id"])) + r"(?!\w)", text) for p in references):
            findings.append("required_path_references_not_detected")
    return {"version": VERSION, "evidence_sha256": evidence.get("evidence_sha256"),
            "disclosure_required": required, "status": "not_applicable" if status == "not_applicable"
            else "unavailable" if status == "unavailable" else "review_required" if findings
            else "lexical_check_passed" if required else "not_required",
            "findings": findings, "semantic_correctness": "not_assessed", "blocking": False}
