# To trace how this module is used, follow its import in board.py and proposal.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_feature_audit.py and
# ../../../tests/test_okf_bundle_surface.py.
"""Post-run, deterministic measurement/provenance audit; never modifies results.

This is a conservative automatic review, not the manual clinical adjudication used
in earlier one-off reports. Unknown semantics remain explicitly unverified.
"""

from memstara.pipeline.experiment_policy import final_selection_record

import asyncio
import csv
import hashlib
import io
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
import re
import tempfile
from contextlib import asynccontextmanager

from memstara.pipeline.checkpoint import atomic_json
from memstara.pipeline.skill_alignment import assessment

VERSION = "automatic_feature_audit_v9"
MATCH_HEADERS = ["Selection evidence", "Matcher query text", "Matched feature text", "Cosine similarity", "Minimum cosine similarity"]
HEADERS = [
    "Pipeline",
    "Replicate",
    "Result ID",
    "Hypothesis skill",
    "Requested concept",
    "Actual feature",
    "Review verdict",
    "Review rationale",
    "Hypothesis skill assessment",
    "Concept OKF source check",
    "Path provenance types",
    "Path attribution validation",
    "Path source IDs",
    "Path IDs",
    "Path evidence JSON",
    "Path review notes",
    *MATCH_HEADERS, "Path scope", "Concept OKF source category", "Cited concept sources JSON",
]
# Column order follows the Experiment 17 detailed mapping report.
DETAIL_HEADERS = [
    "Pipeline", "Replicate", "Loop", "Hypothesis condition", "Result status", "Result ID", "Run tag",
    "Models", "Requested concept", "Actual feature", "Actual model input check", "Frozen column description",
    "Definition level", "Agent mapping verdict", "Independent measurement verdict", "Independent verdict rationale",
    "Condition review", "Question source verification", "Question source ID", "Question source quote",
    "Source text SHA256", "Packet ID", "Mapping source ID", "Mapping quote", "Mapping quote check",
    "Mapping path ID", "Drug class to individual drug evidence rows", "Direct drug name and specific path source check",
    "Agent mapping rationale", "Full hypothesis rationale", "Review pair ID", "Common limitations", *MATCH_HEADERS, "Concept OKF source category", "Cited concept sources JSON",
]


def detail_context(root, config, tag):
    outcome_path = root / "iteration_outcomes.json"
    outcomes = read(outcome_path) if outcome_path.exists() else {}
    meanings = {f["column"]: f.get("meaning") for f in (config.get("feature_context") or {}).get("features", [])
                if isinstance(f, dict) and f.get("column")}
    excerpts = {}
    for path in (root / "evidence_review" / "sources").glob("*.json"):
        source = read(path)
        if source.get("run_tag") == tag and source.get("id"):
            excerpts.setdefault(source["id"], []).extend(
                " ".join(text.split()).casefold() for text in source.get("excerpts", []) if isinstance(text, str)
            )
    return outcomes, meanings, excerpts


# Use the detailed export to examine individual associations before aggregating counts across
# concepts or runs.
# For a worked input to detailed_csv_rows(), see test_assesses_actual_skill_concept_and_feature in
# ../../../tests/test_feature_audit.py.
def detailed_csv_rows(details):
    pairs = sorted({(d["Requested concept"], d["Actual feature"]) for d in details})
    pair_ids = {pair: index for index, pair in enumerate(pairs, start=1)}
    for d in details:
        origin = d["origin"]
        pair = (d["Requested concept"], d["Actual feature"])
        drug_review = "Not reviewed" if pair[1].startswith("MED__") and d["Hypothesis skill"] != "No Knowledge" else "Not applicable"
        values = [
            d["Pipeline"], d["Replicate"], d["loop"], d["Hypothesis skill"], d["outcome"], d["Result ID"],
            d["run_tag"], d["models"], *pair, "Verified" if d["actual_input_verified"] else "Unverified",
            d["column_meaning"] or "Not recorded", "Frozen column description" if d["column_meaning"] else "Not recorded",
            d["declared_mapping_kind"], d["Review verdict"], d["Review rationale"], d["Hypothesis skill assessment"],
            d["Concept OKF source check"], origin.get("source_id"), origin.get("evidence_quote"),
            origin.get("source_text_sha256"), origin.get("packet_id"), d["mapping_source_id"], d["mapping_quote"],
            d["mapping_quote_check"], d["mapping_path_id"], drug_review, drug_review, d["declared_rationale"],
            d["hypothesis_rationale"], pair_ids[pair],
            "Automatic review. Patient-level timing, coding, clinical validity and causality are unverified.",
        ]
        values.extend(d[key] for key in MATCH_HEADERS)
        values.extend([d["Concept OKF source category"], d["Cited concept sources JSON"]])
        yield dict(zip(DETAIL_HEADERS, values, strict=True))


logger = logging.getLogger(__name__)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def normalize(value):
    return " ".join(re.findall(r"[\w]+", str(value).casefold()))


# For a worked input to measurement(), see
# test_declared_direct_does_not_turn_unknown_semantics_into_pass in
# ../../../tests/test_feature_audit.py.
def measurement(concept, column):
    """Only explicit label facts justify a decision; no embedding-score verdict."""
    c, col = normalize(concept), str(column)
    label = normalize(col.split("__")[-1])
    if not c or not col:
        return "Insufficient evidence", "No recorded concept or feature."
    if re.search(r"\b(hiv rna|hiv viral load)\b", c) and "hcv" in label:
        return "Incompatible", "HIV viral load and an HCV test measure different targets."
    if re.search(r"\b(duration|time since|time on|time elapsed)\b", c) and col.startswith("MED__"):
        return "Incompatible", "A medication-name column does not establish treatment start or elapsed duration."
    if "adherence" in c and col.startswith("MED__"):
        return "Incompatible", "Medication names or medication-related alerts do not establish adherence behavior."
    if any(
        term in c
        for term in ("baseline", "pre treatment", "pre art", "before art", "at art", "at initiation", "prior ")
    ):
        return "Insufficient evidence", "Column names cannot verify the requested baseline, pretreatment, initiation or historical timing."
    if c == label:
        return "Compatible at label level", "The concept and column label match; this is label-level correspondence, not clinical validation."
    return (
        "Insufficient evidence",
        "Automatic rules cannot establish measurement equivalence. Review the recorded agent assessment and source evidence.",
    )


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


def lineage(root):
    """Follow explicit parents only; never merge unrelated experiments by name."""
    roots, seen = [], set()
    current = root.resolve()
    while True:
        config = read(current / "config.json")
        tag = config["run_tag"]
        if tag in seen:
            raise ValueError("Retry lineage cycle")
        seen.add(tag)
        roots.append((current, config))
        link = current / "retry_lineage.json"
        source = read(link).get("source_run_tag") if link.exists() else None
        if not source:
            break
        matches = []
        for path in root.parent.glob("*/config.json"):
            try:
                if read(path).get("run_tag") == source:
                    matches.append(path.parent)
            except (OSError, ValueError):
                continue
        if len(matches) != 1:
            raise ValueError("Retry source is missing or ambiguous")
        current = matches[0]
    return list(reversed(roots))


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


def match_evidence(evaluation, config, mapping, meaning):
    """Use the saved score for this query and column, never recompute a historical score."""
    if evaluation.get("exploration_id") and mapping.get("concept") and mapping.get("column"):
        policy = evaluation.get("hypothesis_policy") or config.get("hypothesis_policy") or {}
        method = "Semantic matcher" if not evaluation.get("matched_feature_draw") else "Semantic matcher; sampled subset"
        if final_selection_record(evaluation):
            method = "Semantic matcher; hypothesis agent final selection"
        return [method, mapping["concept"], meaning, mapping.get("similarity_score"), policy.get("minimum_cosine_similarity")]
    receipts = (evaluation.get("selection_search") or {}).get("mappings") or []
    keys = ("concept", "column", "matcher_query", "retrieval_id")
    matches = [r for r in receipts if all(mapping.get(k) and mapping[k] == r.get(k) for k in keys)]
    if len(matches) == 1:
        receipt = matches[0]
        comparison = receipt.get("similarity_comparison") or {}
        return ["Matcher retrieval", receipt["matcher_query"], comparison.get("feature_representation") or meaning,
                receipt.get("similarity_score"), None]
    return ["No saved matcher comparison", None, None, None, None]


# The export joins concept origins and column matches with final selection. A matched column can
# appear under more than one concept.
# For a worked input to audit_rows(), see test_packet_traversal_rejected in
# ../../../tests/test_feature_audit.py.
def audit_rows(results, sources):
    rows, details = [], []
    contexts = {}
    for result in results:
        tag = result["run_tag"]
        root, config = sources[tag]
        if tag not in contexts:
            contexts[tag] = detail_context(root, config, tag)
        outcomes, meanings, excerpts = contexts[tag]
        evaluation = result.get("evaluation") or {}
        if isinstance(evaluation, str):
            evaluation = json.loads(evaluation)
        contract = evaluation.get("question_contract") or {}
        trial = int(result["trial"])
        # Prefer the recorded loop identity when trials-per-wave > 1.
        wave = contract.get("origin_wave", evaluation.get("origin_wave", trial))
        plan = config.get("combination_plan")
        if plan:
            from memstara.combinations import loop_flavors

            flavor = loop_flavors(plan, wave + 1)
            pipeline, replicate = flavor["combination"], flavor["repetition"]
            skill = next(a["id"] for a in flavor["agents"] if a["stage"] == "hypothesis")
        else:
            pipeline, replicate = 1, evaluation.get("replicate", wave + 1)
            assigned = (evaluation.get("skills") or config.get("books") or {}).get("hypothesis") or []
            # Standalone hypothesis exploration rotates the frozen skill list by trial.
            if evaluation.get("exploration_id") and assigned:
                skill = assigned[trial % len(assigned)]
            else:
                skill = ",".join(assigned) or "Not recorded"
        no_knowledge = skill == "hiv-no-knowledge" or bool(config.get("no_knowledge_condition"))
        condition = (
            "No Knowledge"
            if no_knowledge
            else {
                "addiction-psychiatric": "Psychiatric disorders",
                "addiction-substance-use": "Substance use disorders",
                "hiv-medication-treatment-pathways": "HIV medication and treatment pathways",
                "hiv-okf-whole-graph": "Whole knowledge graph",
            }.get(skill, skill)
        )
        fitted = evaluation.get("features") or []
        models = evaluation.get("model_results") or {}
        inputs = [
            rep.get("ml_input") for m in models.values() for rep in (m.get("evaluation") or {}).get("replicates", [])
        ]
        input_ok = (
            bool(fitted and models and inputs)
            and all(
                set(m.get("features") or []) == set(fitted) and bool((m.get("evaluation") or {}).get("replicates"))
                for m in models.values()
            )
            and all(isinstance(item, dict) and set(item.get("raw_columns") or []) == set(fitted) for item in inputs)
        )
        mappings = list(evaluation.get("feature_mapping") or [])
        # Retain unmapped actual inputs and results without mappings instead of hiding them.
        mapped = {m.get("column") for m in mappings}
        mappings += [{"column": col, "concept": ""} for col in fitted if col not in mapped]
        if not mappings:
            mappings = [{"concept": "", "column": ""}]
        for mapping in mappings:
            concept, column = str(mapping.get("concept") or ""), str(mapping.get("column") or "")
            verdict, reason = measurement(concept, column)
            if not concept or not column:
                verdict, reason = "Insufficient evidence", "Concept-feature mapping or actual model-input evidence is missing."
            if not input_ok or column not in fitted:
                verdict, reason = (
                    "Insufficient evidence",
                    "The mapped column could not be verified against all model-input records. " + reason,
                )
            if column and column == contract.get("target", result.get("y_column")):
                verdict, reason = "Incompatible", "The prediction target is included among input features."
            origin_contract = contract
            if evaluation.get("exploration_id") and mapping.get("concept_origin"):
                origin_contract = {"origin_wave": wave, "concept_origins": [mapping["concept_origin"]]}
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
            match = match_evidence(evaluation, config, mapping, meanings.get(column))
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
            prompts = config.get("prompts") or {}
            definition = prompts.get(f"board/hypothesis_exploration:{skill}") or prompts.get(f"board/hypothesis:{skill}") or {}
            condition_note = assessment(
                "hiv-no-knowledge" if no_knowledge else skill, concept, column,
                meaning=meanings.get(column), fitted=input_ok and column in fitted,
                source_verified=status.startswith("Verified -"),
                source_claim=bool(origin_contract.get("concept_origins") or contract.get("source_ids")
                                  or mapping.get("source_id") or mapping.get("evidence_quote")
                                  or mapping.get("evidence_path_id")),
                validated_path=feature_path_verified,
                measurement=verdict, skill_prompt=definition.get("system_prompt", ""),
                target=config.get("y_column") or contract.get("target") or result.get("y_column"),
                quote=origin.get("evidence_quote") or "",
            )
            values = [
                pipeline,
                replicate,
                result["result_id"],
                condition,
                concept,
                column,
                verdict,
                reason,
                condition_note,
                status,
                path_status,
                path_validation,
                json.dumps([link["source_id"] for link in path_links], ensure_ascii=False),
                json.dumps([link["path_id"] for link in path_links], ensure_ascii=False),
                json.dumps(path_links, ensure_ascii=False),
                path_note,
                *match,
                path_scope,
                ", ".join(dict.fromkeys(source_categories)),
                json.dumps(cited_sources, ensure_ascii=False),
            ]
            rows.append(dict(zip(HEADERS, values, strict=True)))
            source_id = mapping.get("source_id")
            quote = mapping.get("evidence_quote") or ""
            normalized_quote = " ".join(quote.split()).casefold()
            quote_check = "Unverified against saved excerpts"
            if normalized_quote and any(normalized_quote in text for text in excerpts.get(source_id, [])):
                quote_check = "Matched saved excerpt"
            elif no_knowledge and not source_id and not quote:
                quote_check = "Not applicable - No Knowledge"
            details.append(
                {
                    **rows[-1],
                    "run_tag": tag,
                    "trial": trial,
                    "models": ", ".join(models),
                    "outcome": (outcomes.get(str(wave + 1)) or {}).get("outcome") or "Not recorded",
                    "column_meaning": meanings.get(column),
                    "mapping_source_id": source_id,
                    "mapping_quote": quote,
                    "mapping_quote_check": quote_check,
                    "mapping_path_id": mapping.get("evidence_path_id"),
                    "hypothesis_rationale": contract.get("rationale"),
                    "loop": wave + 1,
                    "actual_input_verified": input_ok and column in fitted,
                    "declared_mapping_kind": mapping.get("mapping_kind"),
                    "declared_rationale": mapping.get("rationale"),
                    "origin": origin,
                    "path_links": path_links,
                    "source_run_directory": str(root),
                    "review_version": VERSION,
                }
            )
    return rows, details


# For a worked input to write_csv(), see test_spreadsheet_formula_text_is_escaped in
# ../../../tests/test_feature_audit.py.
def write_csv(path, rows, headers=HEADERS):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=headers)
    writer.writeheader()
    for row in rows:
        # Spreadsheet programs must not execute model-generated text as a formula.
        writer.writerow(
            {
                key: "'" + value
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                else value
                for key, value in row.items()
            }
        )
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".audit-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(buffer.getvalue().encode("utf-8-sig"))
            os.fchmod(stream.fileno(), 0o644)
        os.replace(temporary, path)
        from memstara.artifact_changes import changed

        changed(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


async def fetch_results(tags):
    import asyncpg
    from memstara.blackboard import dsn

    connection = await asyncpg.connect(dsn(), timeout=10, command_timeout=30)
    try:
        return [
            dict(row)
            for row in await connection.fetch(
                "SELECT result_id, run_tag, trial, y_column, evaluation FROM memstara_results "
                "WHERE run_tag=ANY($1::text[]) ORDER BY result_id",
                tags,
            )
        ]
    finally:
        await connection.close()


async def _generate(root, *, destination=None, sources=None, identity=None):
    """Return explicit status even on disk failure; never rerun analysis."""
    root = Path(root)
    destination = destination or root / "feature_audit"
    status = {"version": VERSION, "status": "building", "updated_at": datetime.now(UTC).isoformat(),
              **(identity or {})}
    try:
        destination.mkdir(parents=True, exist_ok=True)
        atomic_json(destination / "status.json", status)
        if sources is None:
            sources = {config["run_tag"]: (path, config) for path, config in lineage(root)}
        proposal = all(config.get("data_mode") == "proposal" for _, config in sources.values())
        results = [] if proposal else await fetch_results(list(sources))
        rows, details = await asyncio.to_thread(audit_rows, results, sources)
        csv_path = destination / "historical_mappings_core_EN.csv"
        write_csv(csv_path, rows)
        detail_path = destination / "mapping_details_EN.csv"
        write_csv(detail_path, detailed_csv_rows(details), DETAIL_HEADERS)
        atomic_json(destination / "mapping_details.json", details)
        status.update(
            status="completed",
            result_count=len(results),
            mapping_rows=len(rows),
            run_tags=list(sources),
            csv=csv_path.name,
            detailed_csv=detail_path.name,
            detailed_csv_sha256=hashlib.sha256(detail_path.read_bytes()).hexdigest(),
            empirical_data_available=not proposal,
            csv_sha256=hashlib.sha256(csv_path.read_bytes()).hexdigest(),
            review_scope="Conservative automatic label and saved-input review; unknown semantics remain unverified. "
            "OKF quote provenance does not establish measurement equivalence or causality. "
            "All historical result rows are retained, including earlier attempts.",
        )
    except Exception as error:
        status.update(
            status="failed",
            error_type=type(error).__name__,
            message="Audit unavailable. Saved analysis results are unchanged; retry audit generation.",
        )
        logger.exception("Automatic feature audit failed for %s", root.name)
    try:
        atomic_json(destination / "status.json", status)
    except OSError as error:
        status.update(status="failed", error_type=type(error).__name__, message="Audit status could not be saved.")
        logger.exception("Automatic feature audit status write failed for %s", root.name)
    return status


@asynccontextmanager
async def experiment_lock(destination):
    """Serialize collection and publication across concurrent execution processes."""
    import fcntl

    destination.mkdir(parents=True, exist_ok=True)
    with (destination / ".audit.lock").open("a") as stream:
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                await asyncio.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def experiment_sources(root, experiment_id):
    """Collect executions by immutable experiment ID, including explicit parents."""
    sources = {}
    for path in sorted(root.parent.glob("*/config.json")):
        config = read(path)
        if config.get("pipeline_id") != experiment_id:
            continue
        for parent, frozen in lineage(path.parent):
            if frozen.get("pipeline_id") not in (None, "", experiment_id):
                raise ValueError("Retry lineage crosses experiment identities")
            tag = frozen["run_tag"]
            if tag in sources and sources[tag][0].resolve() != parent.resolve():
                raise ValueError("Duplicate execution identity in experiment audit")
            sources[tag] = (parent, frozen)
    if not sources:
        raise ValueError("No recorded executions for experiment")
    return sources


# For a worked input to generate_experiment(), see test_cross_experiment_lineage_is_rejected in
# ../../../tests/test_feature_audit.py.
async def generate_experiment(root):
    """Maintain one representative CSV per experiment without rewriting run records."""
    root = Path(root).resolve()
    experiment_id = read(root / "config.json").get("pipeline_id")
    if not experiment_id:
        return {"status": "not_applicable", "reason": "No recorded experiment ID"}
    if not isinstance(experiment_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", experiment_id):
        raise ValueError("Invalid experiment ID")
    destination = root.parent.parent / "experiment_feature_audits" / experiment_id
    identity = {"experiment_id": experiment_id, "scope": "all_recorded_executions_of_experiment",
                "directory": str(destination)}
    async with experiment_lock(destination):
        try:
            workspace = root.parent / "pipeline_workspace.json"
            if workspace.exists():
                matches = [item for item in read(workspace) if item.get("id") == experiment_id]
                if len(matches) == 1:
                    identity.update(experiment_number=matches[0].get("number"),
                                    experiment_name=matches[0].get("name"))
            sources = experiment_sources(root, experiment_id)
            return await _generate(root, destination=destination, sources=sources, identity=identity)
        except Exception as error:
            status = {"version": VERSION, **identity, "status": "failed",
                      "updated_at": datetime.now(UTC).isoformat(), "error_type": type(error).__name__,
                      "message": "Experiment audit unavailable; previous artifacts and analysis results are preserved."}
            atomic_json(destination / "status.json", status)
            logger.exception("Experiment feature audit failed for %s", experiment_id)
            return status


async def generate(root):
    """Export execution evidence and refresh its experiment's representative CSV."""
    status = await _generate(root)
    if status["status"] != "completed":
        return status
    try:
        status["experiment_audit"] = await generate_experiment(root)
    except Exception as error:
        status["experiment_audit"] = {"status": "failed", "error_type": type(error).__name__}
        logger.exception("Experiment audit could not be published for %s", root)
    try:
        atomic_json(Path(root) / "feature_audit/status.json", status)
    except OSError:
        logger.exception("Experiment audit pointer could not be saved for %s", root)
    return status
