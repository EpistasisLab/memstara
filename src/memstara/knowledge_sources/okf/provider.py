"""Open Knowledge Format discovery, registration and source identity."""
import hashlib
import json
import os
import re
from functools import partial
from pathlib import Path

from .corpus import okf_source_path
from . import path_reporting as path_reports
from .source_audit import audit_mapping
from . import okf_concept_origin, source_discovery

# These module attributes implement the reader interface for the common pipeline.
__all__ = ["path_reports", "audit_mapping"]

discovery_instruction = "board/exploration_instruction"
external = True
requires_proposal_tags = True
server = "okf"
server_module = "memstara.mcp_servers.okf"
base_tools = frozenset({"okf_list_domains", "okf_search", "okf_read"})
report_tools = frozenset({"okf_search", "okf_read"})
read_tools = base_tools | {"okf_browse"}
bundle_env = "AGENTIC_OKF_BUNDLE_DIR"
tool_environment = ("MEMSTARA_OKF_FIELDS",)
freeze_reading_policy = source_discovery.freeze_reading_policy
frozen_origin_policy = okf_concept_origin.frozen_policy


def discovery_session(*args, read_source=None, registry=None):
    from .okf_exploration import OkfSession, read_tool

    reader = read_source if read_source is not None else partial(read_tool, registry=registry)
    return OkfSession(*args, read=reader)


def question_tools(plan):
    return okf_concept_origin.TOOLS if okf_concept_origin.enabled(plan) else base_tools | {"propose_questions"}


def evidence_mode(plan):
    return {}


def origin_fields(item, concepts, plan):
    if not okf_concept_origin.enabled(plan):
        return {}
    return {
        "origin_wave": item.get("origin_wave"),
        "concept_origins": okf_concept_origin.validate({**item, "predictor_concepts": concepts}, plan),
        "question_concept_origin_policy": okf_concept_origin.VERSION,
    }


# These are graph edge types, not measurable clinical phenomena. Do not reject
# arbitrary uppercase acronyms: CD4 and MCV are legitimate clinical concepts.
RELATION_TYPES = {
    "ISA",
    "SYMPTOMMANIFESTATIONOFDISEASE",
    "TREATS",
    "CAUSES",
    "ASSOCIATEDWITH",
    "INTERACTSWITH",
    "CONTRAINDICATEDWITH",
}


def validate_label(concept):
    if re.sub(r"[^A-Z0-9]", "", concept.upper().split("(")[0]) in RELATION_TYPES:
        raise ValueError(
            "A graph relation is not a predictor concept. Read the document's "
            "Instances section and use concrete clinical entities or measurements."
        )


def source_ids(item, plan):
    sources = item.get("source_ids")
    if plan.get("recovery_policy") or sources is not None:
        from memstara.pipeline.continuation_review import record_and_proceed
        advisory_evidence = record_and_proceed(plan)
        if (
            not isinstance(sources, list)
            or (not sources and not advisory_evidence)
            or any(not isinstance(s, str) or not s.strip() for s in sources)
        ):
            raise ValueError("source_ids must list the exact document IDs returned by okf_read")
        if len(sources) > 40 or len(set(sources)) != len(sources):
            raise ValueError("Supply at most 40 distinct source document IDs")
        inventory = {okf_source_path(path) for path in plan.get("knowledge_hashes", {})}
        if inventory and not advisory_evidence and any(s.removesuffix(".md") + ".md" not in inventory for s in sources):
            raise ValueError("Source document is not in the frozen knowledge bundle")
    return sources


def registration_context(plan, resume_state):
    if plan.get("hypothesis_policy", {}).get("concept_path_review"):
        from memstara.knowledge_sources.okf.graph_path_assessment import offered_paths

        state = json.loads(resume_state)
        messages = state.get("messages", [])[state.get("source_start", 0):]
        if plan["hypothesis_policy"].get("source_discovery"):
            from memstara.knowledge_sources.okf.source_discovery import SEARCH, SHARED

            groups = ("all",) if plan["hypothesis_policy"]["source_discovery"] in SHARED else SEARCH
            if state.get("source_group") not in groups:
                raise ValueError("No active source discovery session")
            plan = {**plan, "_discovery_group": state["source_group"]}
        if plan.get("_source_extraction"):
            # This separate model decision follows every read in the exploration transcript.
            messages = [*messages, {"role": "assistant"}]
        plan = {**plan, "offered_review_paths": offered_paths(messages), "_review_messages": messages}
    return plan


def registration(item, contract, plan):
    if "concept_origins" not in contract:
        contract["concept_origins"] = okf_concept_origin.validate(item, plan)
    origins = contract["concept_origins"]
    if not plan.get("_discovery_group") and plan.get("hypothesis_policy", {}).get("prediction_edge_review"):
        from memstara.knowledge_sources.okf.graph_path_assessment import missing_prediction_evidence

        gap = missing_prediction_evidence(plan.get("_review_messages", []), origins)
        if gap:
            raise ValueError(gap)
    cited = [source for o in origins for source in (o, *o.get("additional_sources", []))]
    tags = ([o["discovery_source"] for o in cited] if plan.get("_discovery_group") == "all"
            else item.get("source_tags"))
    if not isinstance(tags, list) or not tags or any(not isinstance(t, str) or not t.strip() for t in tags):
        raise ValueError("Supply nonempty OKF tags")
    suffix = ""
    if (group := plan.get("_discovery_group")):
        evidence = [(o["source_id"], o["evidence_quote"], [r["path_id"] for r in o["path_citations"]])
                    for o in cited]
        citation_key = hashlib.sha256(json.dumps(evidence, ensure_ascii=False).encode()).hexdigest()
        suffix = f":{group}:{citation_key}"
    return tags, origins, suffix


def cited_source_ids(origin):
    for source in (origin, *origin.get("additional_sources", [])):
        yield source["source_id"]
        yield from (path["source_id"] for path in source.get("path_citations", []))


def proposal_evidence(args):
    from memstara.mcp_servers.okf import _load
    from memstara.mcp_servers.frontmatter import parse_field_filter, matches

    root = Path(os.environ["AGENTIC_OKF_BUNDLE_DIR"]).resolve()
    documents, skipped = _load(root)
    if not documents or skipped:
        raise ValueError("Proposal mode requires a valid selected corpus when OKF is enabled")
    filters = parse_field_filter(args.skill) if args.skill else {}
    words = set(args.research_objective.casefold().split())
    candidates = [d for d in documents if matches(d.fields, filters)]
    candidates.sort(
        key=lambda d: (-len(words & set((str(d.fields.get("title", "")) + " " + d.body).casefold().split())), d.address)
    )
    if not candidates:
        raise ValueError("The selected knowledge filter contains no usable documents")
    result = []
    for doc in candidates[:5]:
        if not doc.path.resolve().is_relative_to(root):
            raise ValueError("Knowledge document escapes selected corpus")
        result.append(
            {
                "id": doc.address,
                "title": str(doc.fields.get("title", doc.address)),
                "relative_path": str(doc.path.relative_to(root)),
                "sha256": hashlib.sha256(doc.path.read_bytes()).hexdigest(),
                "text": doc.body[:6000],
                "truncated": len(doc.body) > 6000,
            }
        )
    return result


def verify_proposal_evidence(source):
    bundle = Path(os.environ["AGENTIC_OKF_BUNDLE_DIR"])
    for row in source:
        path = bundle / row["relative_path"]
        if (
            not path.resolve().is_relative_to(bundle.resolve())
            or not path.is_file()
            or (hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"])
        ):
            raise ValueError("Frozen proposal source changed; restore it before resuming")


def bundle_hashes():
    location = os.environ.get(bundle_env)
    if not location:
        return {}
    root = Path(location)
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*.md")) if path.is_file()} if root.is_dir() else {}


display_name = "Open Knowledge Format (OKF)"
required_files = ("index.md",)
audit_read_receipts = {"okf_read": {"collection": "documents", "id": "id"}}


def inspect_bundle(root, issue):
    from memstara.research_inputs import digest

    if not (root / "index.md").is_file():
        issue("okf_root", "Select the actual OKF bundle folder containing index.md")
    files = sorted(root.rglob("*.md"))
    hashes = {}
    for path in sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in {".md", ".yaml", ".yml", ".json", ".jsonl"}
    ):
        if not path.resolve().is_relative_to(root):
            raise ValueError("OKF documents must remain inside the selected folder")
        hashes[str(path.relative_to(root))] = digest(path)
    if not hashes:
        issue("okf_empty", "The OKF folder contains no Markdown documents")
    # Use the same parser as execution; do not change process-global OKF settings.
    from memstara.mcp_servers.okf import _load

    documents, skipped = _load(root)
    if not documents:
        issue("okf_documents", "The runtime parser found no usable OKF documents")
    if skipped:
        issue("okf_skipped", f"The runtime parser skipped {len(skipped)} document(s); review their format")
    return {"documents": len(documents), "markdown_files": len(files),
            "domains": sorted({d.domain for d in documents}), "hashes": hashes}


def _filter_options(root=None):
    """Every branch of the bundle that holds at least one document.

    A branch with nothing in it is left out rather than shown greyed: offering it would
    be offering a run whose agents can read nothing, and the failure would look like a
    thin literature rather than like an empty filter.
    """
    from memstara.mcp_servers.frontmatter import matches, values_for
    from memstara.mcp_servers.okf import _load, _bundle_root
    docs, _ = _load(root or _bundle_root())
    fields = [d.fields for d in docs]
    out = []

    for key in ("terminus_kind", "mechanism_family"):
        for value in values_for(fields, key):
            n = sum(1 for f in fields if matches(f, {key: value}))
            if n:
                out.append({"skill": f"{key}={value}", "label": value, "field": key, "documents": n})

    # The crossings, in the order `--skill` wants them written. Both keys in one
    # expression is how a run gets down to single figures, which is the whole point of
    # choosing a branch at all.
    for mech in values_for(fields, "mechanism_family"):
        for kind in values_for(fields, "terminus_kind"):
            wanted = {"mechanism_family": mech, "terminus_kind": kind}
            n = sum(1 for f in fields if matches(f, wanted))
            if n:
                out.append(
                    {
                        "skill": f"mechanism_family={mech},terminus_kind={kind}",
                        "label": f"{mech} × {kind}",
                        "field": "both",
                        "documents": n,
                    }
                )
    return out

def configure_filter(expression):
    from memstara.mcp_servers.frontmatter import parse_field_filter
    if expression:
        parse_field_filter(expression)
    os.environ["MEMSTARA_OKF_FIELDS"] = expression



def assess_citations(mapping, sources, path_uses, flag):
    declared_paths = list(path_uses or []) + [
        {"source_id": m.get("source_id"), "path_id": m["evidence_path_id"]}
        for m in mapping or []
        if isinstance(m, dict) and m.get("evidence_path_id")
    ]
    for use in declared_paths:
        if not isinstance(use, dict):
            continue
        doc = sources.get(use.get("source_id")) or {}
        paths = (doc.get("knowledge_provenance") or {}).get("paths") or []
        if sum(p.get("path_id") == use.get("path_id") for p in paths) != 1:
            flag(
                "path_not_returned",
                None,
                "Submitted path ID was not uniquely found in the saved returned inventory.",
                "unable_to_verify" if not doc else "review_needed",
            )


reports_graph_paths = True


def feature_evidence(origin, match):
    for cited in (origin, *origin.get("additional_sources", [])):
        yield {
            "source_id": cited.get("source_id") or match.get("source_id"),
            "evidence_quote": cited.get("evidence_quote") or match.get("evidence_quote"),
            "evidence_unit": cited.get("evidence_unit"),
            "packet_id": cited.get("packet_id"), "source_text_sha256": cited.get("source_text_sha256"),
            "path_citations": cited.get("path_citations") or [],
        }


def configure_graph_recovery(policy, incomplete, source_extraction):
    if not incomplete or policy.get("existing_graph_review") != source_discovery.GRAPH_COMPARISON:
        raise ValueError("Graph recovery requires an incomplete schedule with existing graph comparison")
    policy["recover_graph_alternative"] = True
    if source_extraction:
        from .source_extraction import VERSION
        policy["source_candidate_extraction"] = VERSION



def default_health(root):
    from memstara.mcp_servers.okf import OKFError, _load
    try:
        docs, _ = _load(root)
    except OKFError as exc:
        raise ValueError(str(exc)) from exc
    return {"path": str(root), "documents": len(docs)}


def filter_options(root=None):
    from memstara.mcp_servers.okf import OKFError
    try:
        return _filter_options(root)
    except OKFError as exc:
        raise ValueError(str(exc)) from exc


def expert_reader():
    from . import okf_expert
    return okf_expert


def verify_examples(root, checks, directory):
    """Exercise the exact catalog, search, read and browse entries in a readiness recipe."""
    from memstara.mcp_servers import okf

    os.environ.pop("MEMSTARA_OKF_FIELDS", None)
    docs, skipped = okf._load(root)
    if skipped or not any(doc.address.startswith(checks["required_prefix"]) for doc in docs):
        raise ValueError("Required source documents are missing or unreadable")
    domain = checks["literature_domain"]
    papers = [doc for doc in docs if doc.address.startswith(domain + "/")
              and doc.path.name.split("_", 1)[0].isdigit()]
    catalog_root = root / checks["catalog_directory"]
    entries = {(catalog.parent / json.loads(line)["file"]).relative_to(catalog_root)
               for catalog in catalog_root.rglob("_catalog.jsonl") for line in catalog.read_text().splitlines()}
    if not entries or entries != {doc.path.relative_to(catalog_root) for doc in papers}:
        raise ValueError("The readable paper list differs from the source catalog")
    search = json.loads(okf.okf_search(checks["query"], domain=domain))
    if search.get("error") or not any(row.get("hits") for row in search.get("results", [])):
        raise ValueError("The configured literature search returned no hits")
    read = json.loads(okf._read_documents(checks["document"])).get("documents", [])
    if not read or read[0].get("error"):
        raise ValueError("The configured example document could not be read")
    plan = directory / "config.json"
    plan.write_text(json.dumps({"run_tag": "source-readiness",
                                "question_concept_origin_policy": okf_concept_origin.VERSION}))
    os.environ["MEMSTARA_RUN_CONFIG"] = str(plan)
    for name in checks["domains"]:
        page = json.loads(okf.okf_browse(0, domain=name))
        if not page.get("packet_id") or not page["documents"][0].get("text"):
            raise ValueError(f"No readable source packet for {name}")
    return {"literature_papers": len(papers), "readable_documents": len(docs)}
