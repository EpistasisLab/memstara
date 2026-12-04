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
from memstara.audits.skill_alignment import assessment

VERSION = "automatic_feature_audit_v11"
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
    "Concept source check",
    "Path provenance types",
    "Path attribution validation",
    "Path source IDs",
    "Path IDs",
    "Path evidence JSON",
    "Path review notes",
    *MATCH_HEADERS, "Path scope", "Concept source category", "Cited concept sources JSON",
]
# Column order follows the Experiment 17 detailed mapping report.
DETAIL_HEADERS = [
    "Pipeline", "Replicate", "Loop", "Hypothesis condition", "Result status", "Result ID", "Run tag",
    "Models", "Requested concept", "Actual feature", "Actual model input check", "Frozen column description",
    "Definition level", "Agent mapping verdict", "Independent measurement verdict", "Independent verdict rationale",
    "Condition review", "Question source verification", "Question source ID", "Question source quote",
    "Source text SHA256", "Packet ID", "Mapping source ID", "Mapping quote", "Mapping quote check",
    "Mapping path ID",
    "Agent mapping rationale", "Full hypothesis rationale", "Review pair ID", "Common limitations", *MATCH_HEADERS, "Concept source category", "Cited concept sources JSON",
]


def detail_context(root, config, tag):
    outcome_path = root / "iteration_outcomes.json"
    outcomes = read(outcome_path) if outcome_path.exists() else {}
    features = {f["column"]: f for f in (config.get("feature_context") or {}).get("features", [])
                if isinstance(f, dict) and f.get("column")}
    excerpts = {}
    for path in (root / "evidence_review" / "sources").glob("*.json"):
        source = read(path)
        if source.get("run_tag") == tag and source.get("id"):
            excerpts.setdefault(source["id"], []).extend(
                " ".join(text.split()).casefold() for text in source.get("excerpts", []) if isinstance(text, str)
            )
    return outcomes, features, excerpts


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
        values = [
            d["Pipeline"], d["Replicate"], d["loop"], d["Hypothesis skill"], d["outcome"], d["Result ID"],
            d["run_tag"], d["models"], *pair, "Verified" if d["actual_input_verified"] else "Unverified",
            d["column_meaning"] or "Not recorded", "Frozen column description" if d["column_meaning"] else "Not recorded",
            d["declared_mapping_kind"], d["Review verdict"], d["Review rationale"], d["Hypothesis skill assessment"],
            d["Concept source check"], origin.get("source_id"), origin.get("evidence_quote"),
            origin.get("source_text_sha256"), origin.get("packet_id"), d["mapping_source_id"], d["mapping_quote"],
            d["mapping_quote_check"], d["mapping_path_id"], d["declared_rationale"],
            d["hypothesis_rationale"], pair_ids[pair],
            "Automatic review. Patient-level timing, coding, clinical validity and causality are unverified.",
        ]
        values.extend(d[key] for key in MATCH_HEADERS)
        values.extend([d["Concept source category"], d["Cited concept sources JSON"]])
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
    label = normalize(col)
    if not c or not col:
        return "Insufficient evidence", "No recorded concept or feature."
    if c == label:
        return "Compatible at label level", "The concept and column label match; this is label-level correspondence, not clinical validation."
    return (
        "Insufficient evidence",
        "Automatic rules cannot establish measurement equivalence. Review the recorded agent assessment and source evidence.",
    )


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


def match_evidence(evaluation, config, mapping, meaning):
    """Use the saved score for this query and column, never recompute a historical score."""
    if evaluation.get("exploration_id") and mapping.get("concept") and mapping.get("column"):
        policy = evaluation.get("hypothesis_policy") or config.get("hypothesis_policy") or {}
        method = "Semantic matcher"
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
        outcomes, features, excerpts = contexts[tag]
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
        from memstara.knowledge_sources.exploration_sources import provider_for
        reader = provider_for(config)
        no_knowledge = not reader.external
        condition = (
            "No Knowledge"
            if no_knowledge
            else skill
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
            audit_mapping = getattr(reader, "audit_mapping", None)
            if audit_mapping:
                (status, origin, cited_sources, source_categories, path_status, path_validation,
                 path_links, path_note, _feature_path_verified, path_scope) = audit_mapping(
                    root, tag, origin_contract, concept, no_knowledge, evaluation, trial, column)
            else:
                cited_sources = mapping.get("source_citations")
                if cited_sources is None:
                    cited_sources = list(reader.feature_evidence(mapping.get("concept_origin") or {}, mapping))
                origin = cited_sources[0] if cited_sources else {}
                status = "Recorded - source citation" if cited_sources else "Unverified - no recorded source"
                source_categories = [reader.display_name]
                path_status, path_validation, path_links = "not_applicable", "Not applicable", []
                path_note, path_scope = "The reader supplies record citations.", "Not applicable"
            feature = features.get(column, {})
            match = match_evidence(evaluation, config, mapping, feature.get("meaning"))
            prompts = config.get("prompts") or {}
            definition = prompts.get(f"board/hypothesis_exploration:{skill}") or prompts.get(f"board/hypothesis:{skill}") or {}
            condition_note = assessment(
                skill, concept, column, no_knowledge=no_knowledge,
                fitted=input_ok and column in fitted,
                source_verified=status.startswith("Verified -"),
                source_claim=bool(origin_contract.get("concept_origins") or contract.get("source_ids")
                                  or mapping.get("source_id") or mapping.get("evidence_quote")
                                  or mapping.get("evidence_path_id")),
                measurement=verdict, skill_prompt=definition.get("system_prompt", ""),
                target=config.get("y_column") or contract.get("target") or result.get("y_column"),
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
                    "column_meaning": feature.get("meaning"),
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
            "Source quotations do not establish measurement equivalence or causality. "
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
