"""Bounded, non-blocking evidence checks. No model calls or semantic certification."""

import fcntl
import hashlib
import json
import logging
import re
from pathlib import Path

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")

VERSION = "nonblocking_evidence_v1"
KINDS = {"direct", "proxy", "unsupported"}


def enabled(plan):
    return (plan or {}).get("evidence_review_policy") == VERSION


def root(config):
    return Path(config).resolve().parent / "evidence_review"


def save(path, value):
    from memstara.pipeline.checkpoint import atomic_json

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_json(path, value)
    path.chmod(0o600)


def source_path(config, source_id):
    return root(config) / "sources" / (hashlib.sha256(source_id.encode()).hexdigest() + ".json")


def record_reads(config, documents):
    """Index exactly returned excerpts, not current corpus or full past conversations."""
    plan = json.loads(Path(config).read_text())
    if not enabled(plan):
        return
    root(config).mkdir(mode=0o700, exist_ok=True)
    for doc in documents:
        if not isinstance(doc, dict) or doc.get("error") or not isinstance(doc.get("id"), str):
            continue
        text = doc.get("text")
        if not isinstance(text, str):
            continue
        destination = source_path(config, doc["id"])
        destination.parent.mkdir(mode=0o700, exist_ok=True)
        with destination.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                previous = json.loads(destination.read_text())
            except (OSError, ValueError):
                previous = {}
            metadata = doc.get("knowledge_provenance") or {}
            same = previous.get("run_tag") == plan.get("run_tag") and previous.get("knowledge_provenance", {}).get(
                "parsed_source_sha256"
            ) == metadata.get("parsed_source_sha256")
            excerpts = previous.get("excerpts", []) if same else []
            excerpt = text[:500000]
            excerpts = list(dict.fromkeys([*excerpts, excerpt]))[-8:]
            save(
                destination,
                {
                    "run_tag": plan.get("run_tag"),
                    "id": doc["id"],
                    "excerpts": excerpts,
                    "truncated": bool(doc.get("truncated")) or len(text) > 500000,
                    "knowledge_provenance": metadata,
                    "coverage": "up_to_eight_returned_excerpts_of_same_source_revision",
                },
            )


def normalize(text):
    return " ".join(str(text or "").split()).casefold()


def assess(mapping, sources, *, no_knowledge=False, path_uses=None, text=""):
    findings, rows = [], []

    def flag(code, column, reason, status="review_needed"):
        findings.append({"code": code, "column": column, "reason": reason, "status": status})

    for item in mapping or []:
        if not isinstance(item, dict):
            flag("invalid_mapping_record", None, _guidance_text("mapping_is_not_an_object"))
            continue
        col, source = item.get("column"), item.get("source_id")
        kind, quote = item.get("mapping_kind"), item.get("evidence_quote")
        quote_status = "not_applicable" if no_knowledge else "not_verified"
        doc = None if no_knowledge else sources.get(source)
        if kind not in KINDS:
            flag(
                "mapping_kind_missing",
                col,
                _guidance_text("declare_direct_proxy_or_unsupported_this"),
            )
        if kind == "unsupported":
            flag("declared_unsupported", col, _guidance_text("the_agent_declares_this_mapping_unsupported"))
        if no_knowledge:
            if source or quote or item.get("evidence_path_id"):
                flag(
                    "no_knowledge_citation", col, _guidance_text("no_knowledge_must_not_cite_graph"), "confirmed_issue"
                )
            if "general knowledge" not in normalize(item.get("rationale")):
                flag(
                    "general_knowledge_label_missing",
                    col,
                    _guidance_text("explicitly_label_the_biomedical_rationale_as"),
                )
        elif not doc:
            flag(
                "source_excerpt_unavailable",
                col,
                _guidance_text("no_saved_returned_excerpt_for_this"),
                "unable_to_verify",
            )
        elif not isinstance(quote, str) or not quote.strip():
            flag("evidence_quote_missing", col, _guidance_text("provide_a_short_exact_supporting_passage"))
        elif not any(normalize(quote) in normalize(part) for part in doc.get("excerpts", [doc.get("text", "")])):
            flag(
                "quote_not_in_returned_excerpt",
                col,
                _guidance_text("the_declared_quote_does_not_occur"),
                "review_needed",
            )
        else:
            quote_status = "literal_match_only"
        reason = normalize(item.get("rationale"))
        if re.search(
            r"(?:neither|not|no).{0,90}(?:names|named|support|specific code)|inferred.{0,40}(?:diagnos|label)", reason
        ):
            flag(
                "support_statement_review",
                col,
                _guidance_text("rationale_describes_absent_support_or_an"),
            )
        if re.search(r"(?:only|added|included).{0,65}(?:minimum|reach.{0,15}(?:four|4))", reason):
            flag(
                "minimum_count_motivation",
                col,
                _guidance_text("rationale_may_add_a_predictor_to"),
            )
        if "baseline" in normalize(text + " " + str(item.get("concept", ""))) and re.search(
            r"(?:timing|baseline).{0,50}(?:unknown|unverified|not documented|not established)", reason
        ):
            flag(
                "timing_claim_review",
                col,
                _guidance_text("question_concept_says_baseline_but_the"),
            )
        if kind == "proxy":
            flag(
                "proxy_mapping",
                col,
                _guidance_text("declared_approximate_measurement_review_specificity_and"),
            )
        rows.append(
            {
                "column": col,
                "concept": item.get("concept"),
                "source_id": source,
                "declared_mapping_kind": kind,
                "evidence_quote": quote,
                "quote_status": quote_status,
                "semantic_support": "not_assessed",
                "parsed_source_sha256": (doc or {}).get("knowledge_provenance", {}).get("parsed_source_sha256"),
            }
        )
    declared_paths = list(path_uses or []) + [
        {"source_id": m.get("source_id"), "path_id": m["evidence_path_id"]}
        for m in mapping or []
        if isinstance(m, dict) and m.get("evidence_path_id")
    ]
    for use in declared_paths:
        if not isinstance(use, dict):
            continue
        if no_knowledge:
            flag("no_knowledge_path", None, _guidance_text("no_knowledge_must_not_cite_graph_2"), "confirmed_issue")
            continue
        doc = sources.get(use.get("source_id")) or {}
        paths = (doc.get("knowledge_provenance") or {}).get("paths") or []
        if sum(p.get("path_id") == use.get("path_id") for p in paths) != 1:
            flag(
                "path_not_returned",
                None,
                _guidance_text("submitted_path_id_was_not_uniquely"),
                "unable_to_verify" if not doc else "review_needed",
            )
    return {
        "version": VERSION,
        "execution_effect": "none",
        "semantic_support": "not_assessed",
        "mappings": rows,
        "findings": findings,
        "counts": {
            s: sum(f["status"] == s for f in findings) for s in ("confirmed_issue", "review_needed", "unable_to_verify")
        },
    }


def evaluate(plan, config, trial, mapping, text, path_uses=None):
    from memstara.pipeline.no_knowledge import selected

    nk = (
        selected(plan, trial // max(1, plan.get("trials", 1)))
        or (plan.get("knowledge_policy") or {}).get("mode") == "no_okf"
    )
    sources = {}
    # No Knowledge cannot even open the saved graph excerpts.
    if not nk and config:
        for source in {
            m.get("source_id") for m in mapping or [] if isinstance(m, dict) and isinstance(m.get("source_id"), str)
        } | {
            p.get("source_id") for p in path_uses or [] if isinstance(p, dict) and isinstance(p.get("source_id"), str)
        }:
            try:
                doc = json.loads(source_path(config, source).read_text())
                if doc.get("run_tag") == plan.get("run_tag") and doc.get("id") == source:
                    sources[source] = doc
            except (OSError, ValueError):
                pass
    result = assess(mapping, sources, no_knowledge=nk, path_uses=path_uses, text=text)
    from memstara.pipeline.continuation_review import record_and_proceed
    if record_and_proceed(plan):
        from memstara.pipeline.feature_selection import validate
        columns = list(dict.fromkeys(m.get("column") for m in mapping or [] if isinstance(m, dict)))
        try:
            selection = validate(columns, plan, trial)
        except (ValueError, TypeError):
            selection = None  # Structural rejection is owned by create_task, not this advisory preview.
        exception = (selection or {}).get("requirement_exception")
        if exception:
            result["findings"].append({**exception, "column": None})
            result["counts"]["confirmed_issue"] += 1
            result["requirement_exceptions"] = [exception]
        result["execution_effect"] = "continue_with_recorded_findings"
    return result


def preview(plan, config, trial, phase, mapping, text, path_uses=None):
    """At most one preview per phase/trial, including across restarts. Never gates submission."""
    if not enabled(plan):
        return {"status": "disabled_for_this_saved_execution", "execution_effect": "none"}
    if phase not in ("question", "hypothesis") or type(trial) is not int or trial < 0 or not config:
        return {"status": "review_unavailable", "execution_effect": "none"}
    directory = root(config) / "previews"
    root(config).mkdir(mode=0o700, exist_ok=True)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{phase}-{trial}.json"
    with (directory / f"{phase}-{trial}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            return {
                "status": "preview_budget_exhausted",
                "execution_effect": "none",
                "instruction": _guidance_text("no_further_preview_submit_with_unresolved"),
            }
        result = evaluate(plan, config, trial, mapping, text, path_uses)
        save(
            path,
            {
                "run_tag": plan.get("run_tag"),
                "trial": trial,
                "phase": phase,
                "candidate": {"mapping": mapping, "text": text, "path_uses": path_uses},
                "review": result,
            },
        )
        return {
            **result,
            "remaining_previews": 0,
            "instruction": _guidance_text("make_at_most_one_correction_pass"),
        }


def final_review(plan, config, trial, mapping, text, path_uses=None):
    if not enabled(plan):
        return None
    try:
        result = evaluate(plan, config, trial, mapping, text, path_uses)
        result.update(
            run_tag=plan.get("run_tag"),
            trial=trial,
            preview_record=f"evidence_review/previews/hypothesis-{trial}.json"
            if config and (root(config) / "previews" / f"hypothesis-{trial}.json").is_file()
            else None,
        )
        if not result["preview_record"]:
            result["findings"].append(
                {
                    "code": "preflight_not_recorded",
                    "column": None,
                    "reason": "No hypothesis preview was recorded; final checks still ran without blocking submission.",
                    "status": "unable_to_verify",
                }
            )
            result["counts"]["unable_to_verify"] += 1
        return result
    except Exception:
        logging.getLogger(__name__).exception(
            "Evidence review unavailable; submission continues without semantic clearance"
        )
        return {
            "version": VERSION,
            "execution_effect": "none",
            "status": "review_unavailable",
            "semantic_support": "not_assessed",
        }


def instructions(plan, trial, phase):
    if not enabled(plan):
        return ""
    from memstara.pipeline.continuation_review import record_and_proceed

    operational = (" " + _guidance_text("record_and_proceed_if_evidence_or") + " ") if record_and_proceed(plan) else ""
    return operational + (
        " " + _guidance_text("before_submission_call_review_candidate_once").format(phase=phase, trial=trial) + " "
    )
