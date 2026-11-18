"""Bounded, non-blocking evidence checks. No model calls or semantic certification."""

import fcntl
import hashlib
import json
import logging
import re
from pathlib import Path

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
            flag("invalid_mapping_record", None, "Mapping is not an object.")
            continue
        col, source = item.get("column"), item.get("source_id")
        kind, quote = item.get("mapping_kind"), item.get("evidence_quote")
        quote_status = "not_applicable" if no_knowledge else "not_verified"
        doc = None if no_knowledge else sources.get(source)
        if kind not in KINDS:
            flag(
                "mapping_kind_missing",
                col,
                "Declare direct, proxy or unsupported; this is an agent assessment, not verification.",
            )
        if kind == "unsupported":
            flag("declared_unsupported", col, "The agent declares this mapping unsupported.")
        if no_knowledge:
            if source or quote or item.get("evidence_path_id"):
                flag("no_knowledge_citation", col, "No Knowledge must not cite graph evidence.", "confirmed_issue")
            if "general knowledge" not in normalize(item.get("rationale")):
                flag(
                    "general_knowledge_label_missing",
                    col,
                    "Explicitly label the biomedical rationale as general knowledge.",
                )
        elif not doc:
            flag(
                "source_excerpt_unavailable",
                col,
                "No saved returned excerpt for this source in this execution.",
                "unable_to_verify",
            )
        elif not isinstance(quote, str) or not quote.strip():
            flag("evidence_quote_missing", col, "Provide a short exact supporting passage from the retrieved excerpt.")
        elif not any(normalize(quote) in normalize(part) for part in doc.get("excerpts", [doc.get("text", "")])):
            flag(
                "quote_not_in_returned_excerpt",
                col,
                "The declared quote does not occur in the saved returned excerpt; another section may need to be read.",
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
                "Rationale describes absent support or an inferred extension; "
                "compare the actual quote with the selected concept.",
            )
        if re.search(r"(?:only|added|included).{0,65}(?:minimum|reach.{0,15}(?:four|4))", reason):
            flag(
                "minimum_count_motivation",
                col,
                "Rationale may add a predictor to meet the count rather than its evidence.",
            )
        if "baseline" in normalize(text + " " + str(item.get("concept", ""))) and re.search(
            r"(?:timing|baseline).{0,50}(?:unknown|unverified|not documented|not established)", reason
        ):
            flag(
                "timing_claim_review",
                col,
                "Question/concept says baseline but the rationale does not establish measurement timing.",
            )
        if kind == "proxy":
            flag(
                "proxy_mapping",
                col,
                "Declared approximate measurement; review specificity and limitations "
                "rather than treating it as an exact match.",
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
            flag("no_knowledge_path", None, "No Knowledge must not cite graph paths.", "confirmed_issue")
            continue
        doc = sources.get(use.get("source_id")) or {}
        paths = (doc.get("knowledge_provenance") or {}).get("paths") or []
        if sum(p.get("path_id") == use.get("path_id") for p in paths) != 1:
            flag(
                "path_not_returned",
                None,
                "Submitted path ID was not uniquely found in the saved returned inventory. "
                "Do not replace it with an invented description.",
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
                "instruction": "No further preview. Submit with unresolved limitations; do not loop.",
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
            "instruction": "Make at most one correction pass, then submit. Keep unresolved findings explicit. "
            "Never change a controller-assigned question or fixed target.",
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
    operational = (
        " RECORD-AND-PROCEED: If evidence or semantic equivalence remains unverified, "
        "state the unresolved issue and your actual selection reason in the rationale; "
        "use mapping_kind=proxy or unsupported as appropriate. Use an empty source_id "
        "when no retrieved source supports the predictor; do not invent a citation. "
        "Submit a computationally valid candidate with those limitations instead of "
        "refusing or regenerating solely to remove evidence-review findings or count exceptions. "
        "This does not establish compliance with the skill: the deviation remains visible. "
        "Do not retrieve forbidden sources in No Knowledge or manufacture supporting evidence. "
        if record_and_proceed(plan) else ""
    )
    return operational + (
        f" Before submission, call review_candidate once with phase={phase!r}, trial={trial}, "
        "your draft mapping, text and any path_uses. This is a local structural check, "
        "not outside knowledge or semantic validation. "
        "For each mapping declare mapping_kind=direct, proxy or unsupported. "
        "For OKF mappings provide a short exact evidence_quote from the retrieved text; "
        "for No Knowledge leave evidence_quote and evidence_path_id empty and label general knowledge. "
        "Make at most one correction pass, then submit with unresolved limitations explicitly recorded. "
        "Do not invent path IDs, change the fixed target or alter an assigned question. "
        "The review never authorizes source-boundary exceptions. "
    )
