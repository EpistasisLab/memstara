"""Research material supplied as ordinary UTF-8 files. Addresses refer to frozen file excerpts."""
import hashlib
import json
import os
from pathlib import Path

external = True
display_name = "Text documents"
bundle_env = "MEMSTARA_TEXT_SOURCE_DIR"
server = None
base_tools = report_tools = frozenset()
read_tools = frozenset({"list_documents", "read_document"})
required_files = ()
audit_read_receipts = {"read_document": {"id": "source_id"}}
PAGE = 4000


def files(root):
    root = Path(root).resolve(strict=True)
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Text sources must contain ordinary files and directories")
        if path.is_file():
            yield path.relative_to(root).as_posix(), path


def inspect_bundle(root, issue):
    hashes = {}
    for name, path in files(root):
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = ""
        if not text.strip() or "\x00" in text:
            issue("unreadable_document", f"Expected nonempty UTF-8 text in {name}")
            continue
        hashes[name] = hashlib.sha256(raw).hexdigest()
    if not hashes:
        issue("empty_source", "Select a folder containing UTF-8 text documents")
    return {"documents": len(hashes), "domains": [], "hashes": hashes}


def bundle_hashes():
    def fail(code, message):
        raise ValueError(message)
    return inspect_bundle(Path(os.environ[bundle_env]), fail)["hashes"]


def default_health(root):
    return {"path": str(root), "documents": len(inspect_bundle(root, lambda *_: None)["hashes"])}


def excerpt(root, name, offset, hashes):
    if not isinstance(name, str) or name not in hashes or type(offset) is not int or offset < 0:
        raise ValueError("Unknown document or invalid character offset")
    path = (Path(root) / name).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError("Document outside selected source")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != hashes[name]:
        raise ValueError("The document differs from the registered version")
    text = raw.decode("utf-8-sig")
    if offset >= len(text):
        raise ValueError("Offset beyond end of document")
    return {"source_id": name, "offset": offset, "text": text[offset:offset + PAGE],
            "next_offset": offset + PAGE if len(text) > offset + PAGE else None}


def discovery_session(*args, **kwargs):
    from memstara.pipeline.exploration_session import ModelKnowledgeSession, STRINGS, TEXT, proposal_tool, tool

    class TextSession(ModelKnowledgeSession):
        def tools(self, plan):
            offset = {"type": "integer", "minimum": 0}
            proposal = {"type": "object", "properties": {"predictor_concepts": STRINGS, "rationale": TEXT,
                        "source_id": TEXT, "offset": offset, "quote": TEXT},
                        "required": ["predictor_concepts", "rationale", "source_id", "offset", "quote"]}
            return [tool("list_documents", {"offset": offset}),
                    tool("read_document", {"source_id": TEXT, "offset": offset}, ["source_id"]),
                    proposal_tool(proposal)]

        async def dispatch(self, conn, run, plan, wave, name, args):
            hashes = plan["knowledge_hashes"]
            if name == "list_documents":
                start = args.get("offset", 0)
                if type(start) is not int or start < 0:
                    raise ValueError("Invalid document offset")
                names = sorted(hashes)
                return {"documents": names[start:start + 50], "next_offset": start + 50 if start + 50 < len(names) else None}
            if name == "read_document":
                return excerpt(plan["knowledge_path"], args["source_id"], args.get("offset", 0), hashes)
            return await super().dispatch(conn, run, plan, wave, name, args)

        def observe(self, state, plan, fn, result):
            if fn["name"] == "read_document" and "text" in result:
                offsets = state.setdefault("document_reads", {}).setdefault(result["source_id"], [])
                if result["offset"] not in offsets:
                    offsets.append(result["offset"])

    return TextSession(*args)


def question_tools(plan):
    # Document reads run inside TextSession. Only these tools require an MCP server.
    return {"propose_questions"}


def freeze_reading_policy(state):
    state["hypothesis_policy"]["text_excerpt_chars"] = PAGE


def frozen_origin_policy(previous):
    return None


def evidence_mode(plan):
    return {}


def validate_label(concept):
    pass


def registration_context(plan, resume_state):
    state = json.loads(resume_state) if isinstance(resume_state, str) else resume_state
    return {**plan, "document_reads": state.get("document_reads", {})}


def source_ids(item, plan):
    return item.get("source_ids", [item.get("source_id")])


def origin_fields(item, concepts, plan):
    if plan.get("_revalidate_saved_review"):
        origins = item["concept_origins"]
    else:
        origins = [{"source_id": item.get("source_id"), "offset": item.get("offset"),
                    "evidence_quote": item.get("quote")} for _ in concepts]
    if len(origins) != len(concepts):
        raise ValueError("Each concept requires an excerpt")
    for origin in origins:
        name, offset, quote = origin["source_id"], origin["offset"], origin["evidence_quote"]
        if not plan.get("_revalidate_saved_review") and offset not in plan["document_reads"].get(name, []):
            raise ValueError("Cite an excerpt opened during this exploration")
        page = excerpt(plan["knowledge_path"], name, offset, plan["knowledge_hashes"])
        if not isinstance(quote, str) or not quote.strip() or quote not in page["text"]:
            raise ValueError("The submitted quotation must occur in the cited excerpt")
    return {"concept_origins": origins}


def registration(item, contract, plan):
    return [], contract["concept_origins"], ""


def cited_source_ids(origin):
    return [origin["source_id"]]


def feature_evidence(origin, match):
    return [origin] if origin.get("source_id") else []


def proposal_evidence(args):
    root = Path(os.environ[bundle_env])
    hashes = bundle_hashes()
    documents = []
    for name in sorted(hashes)[:5]:
        page = excerpt(root, name, 0, hashes)
        documents.append({"id": name, "title": name, "relative_path": name, "sha256": hashes[name],
                          "text": page["text"], "truncated": page["next_offset"] is not None})
    return documents


def verify_proposal_evidence(source):
    hashes = bundle_hashes()
    if any(hashes.get(row["relative_path"]) != row["sha256"] for row in source):
        raise ValueError("Frozen proposal source changed")
