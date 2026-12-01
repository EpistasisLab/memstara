"""Source-first question concepts; no keyword lookup or CSV access in this stage.

Receipts establish the observable source-before-submission lineage, not private
model reasoning or scientific validity. Historical run policies stay frozen.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")

VERSION = 'okf_source_first_v1'
TOOLS = frozenset({'okf_list_domains', 'okf_browse', 'propose_questions'})


def enabled(plan):
    from memstara.pipeline.stage_contracts import no_external_knowledge
    return (plan or {}).get('question_concept_origin_policy') == VERSION and not no_external_knowledge(plan)


def frozen_policy(previous):
    return VERSION if previous is None else previous.get('question_concept_origin_policy')


def save_packet(config, wave, payload):
    plan = json.loads(Path(config).read_text())
    identifier = uuid4().hex
    record = {'version': VERSION, 'run_tag': plan['run_tag'], 'origin_wave': wave,
              'recorded_at': datetime.now(timezone.utc).isoformat(), **payload}
    from memstara.pipeline.evidence_review import save
    save(Path(config).resolve().parent / 'question_source_packets' / f'{identifier}.json', record)
    return identifier


def validate(item, plan):
    """Verify each concept’s source packet and quoted evidence."""
    origins = item.get('concept_origins')
    concepts = item['predictor_concepts']
    if not isinstance(origins, list) or len(origins) != len(concepts):
        raise ValueError(_guidance_text("supply_one_concept_origins_entry_for"))
    config = os.environ.get('MEMSTARA_RUN_CONFIG')
    if not config:
        raise ValueError(_guidance_text("source_first_question_receipt_configuration_is"))
    root = Path(config).resolve().parent / 'question_source_packets'
    cache, checked = {}, []

    def load_packet(packet):
        if not isinstance(packet, str) or not re.fullmatch('[a-f0-9]{32}', packet):
            raise ValueError(_guidance_text("copy_packet_id_from_the_actual"))
        if packet not in cache:
            path = root / f'{packet}.json'
            if root.is_symlink() or path.is_symlink():
                raise ValueError(_guidance_text("source_receipt_symlinks_are_not_allowed"))
            try:
                cache[packet] = json.loads(path.read_text())
            except (OSError, ValueError) as exc:
                raise ValueError(_guidance_text("source_receipt_is_unavailable_browse_the")) from exc
        record = cache[packet]
        if (record.get('version') != VERSION or record.get('run_tag') != plan.get('run_tag')
                or record.get('origin_wave') != item.get('origin_wave')):
            raise ValueError(_guidance_text("source_packet_must_belong_to_this"))
        return record

    def document(entry):
        record = load_packet(entry.get('packet_id', ''))
        source = entry.get('source_id')
        docs = [d for d in record.get('documents', []) if d.get('id') == source and not d.get('error')]
        if len(docs) != 1 or source not in (item.get('source_ids') or []):
            raise ValueError(_guidance_text("include_the_exact_source_id_from"))
        return docs[0]

    for concept, entry in zip(concepts, origins):
        if not isinstance(entry, dict) or entry.get('concept') != concept:
            raise ValueError(_guidance_text("concept_origins_must_match_the_exact"))
        doc = document(entry)
        source, packet, quote = entry['source_id'], entry['packet_id'], entry.get('evidence_quote')
        if not isinstance(quote, str) or not 1 <= len(quote) <= 2000:
            raise ValueError(_guidance_text("copy_a_bounded_evidence_quote_and"))
        from memstara.pipeline.source_discovery import AGENT_LABEL

        agent_label = plan.get("hypothesis_policy", {}).get("concept_label_policy") == AGENT_LABEL
        if quote not in doc.get('text', ''):
            raise ValueError(_guidance_text("copy_evidence_quote_exactly_from_the"))
        literal = concept.casefold() in quote.casefold()
        origin = {'concept': concept, 'packet_id': packet, 'source_id': source,
                  'evidence_quote': quote, 'source_text_sha256': hashlib.sha256(doc['text'].encode()).hexdigest()}
        if agent_label or not literal:
            origin["concept_label_basis"] = "in_quote" if literal else "agent_interpretation"
        if plan.get('hypothesis_policy', {}).get('concept_path_citations'):
            refs = entry.get('path_citations')
            if not isinstance(refs, list):
                raise ValueError(_guidance_text("supply_path_citations_for_each_concept"))
            if doc.get('document_type'):
                origin['document_type'] = doc['document_type']
            domain = doc.get('domain')
            if domain:
                origin['domain'] = domain
                parts = source.split('/')
                origin['source_category'] = parts[1] if domain == 'addiction-kb' and len(parts) > 2 else domain
            from memstara.pipeline import source_discovery
            if (plan["hypothesis_policy"].get("source_followup") == source_discovery.TYPED_READ
                    and plan["hypothesis_policy"].get("source_discovery") in source_discovery.SHARED):
                paths = doc.get("visible_paths", [])
                if paths:
                    if len(paths) != 1:
                        raise ValueError(_guidance_text("choose_a_single_graph_row_with"))
                    required = (packet, source, paths[0]["path_id"])
                    if refs and any((r.get("packet_id"), r.get("source_id"), r.get("path_id")) != required for r in refs if isinstance(r, dict)):
                        raise ValueError(_guidance_text("the_cited_row_must_match_the"))
                    if not refs:
                        refs = [{"packet_id": packet, "source_id": source, "path_id": paths[0]["path_id"],
                                 "reason": item["rationale"]}]
                elif refs:
                    raise ValueError(_guidance_text("a_passage_receipt_supports_document_text"))
                origin["evidence_unit"] = doc.get("evidence_unit") or (
                    ("predicted_edge" if paths[0]["status"] == "predicted" else "graph_path") if paths
                    else "literature_passage")
                origin["text_offset"] = doc.get("text_offset", paths[0].get("text_offset", 0) if paths else 0)
            origin['path_citations'] = verified_paths(refs, document)
            if plan["hypothesis_policy"].get("source_discovery") in (source_discovery.VERSION, *source_discovery.SHARED):
                group = source_discovery.classify(source, doc.get("document_type", ""))
                expected = (entry.get("discovery_source") if plan.get("_revalidate_saved_review")
                            else plan.get("_discovery_group"))
                if not group or expected not in (group, "all"):
                    raise ValueError(_guidance_text("use_a_source_from_the_active"))
                status = entry.get("outcome_evidence_status", "not_established")
                if status not in source_discovery.OUTCOME_EVIDENCE:
                    raise ValueError(_guidance_text("supply_an_outcome_evidence_status_or"))
                visible_packets = (entry.get("discovery_packets", []) if plan.get("_revalidate_saved_review")
                                   else list(plan.get("offered_review_paths", {})))
                if packet not in visible_packets:
                    raise ValueError(_guidance_text("open_the_discovery_document_before_registration"))
                for ref in refs:
                    cited = document(ref)
                    if (ref["packet_id"] not in visible_packets or
                            source_discovery.classify(cited["id"], cited.get("document_type", "")) != group):
                        raise ValueError(_guidance_text("cite_only_rows_opened_by_this"))
                if plan["hypothesis_policy"].get("random_read") in (source_discovery.RANDOM_READ, *source_discovery.SHARED):
                    draw = load_packet(packet).get("random_draw")
                    origin["read_method"] = "random_draw" if draw else "browse"
                    if draw:
                        origin["draw_number"] = draw["draw_number"]
                origin.update(discovery_source=group, outcome_evidence_status=status,
                              discovery_packets=sorted({packet, *(ref["packet_id"] for ref in refs)}))
            elif plan["hypothesis_policy"].get("concept_path_review"):
                from memstara.pipeline.concept_path_review import validate_review

                offered = plan.get("offered_review_paths", {})
                if plan.get("_revalidate_saved_review"):
                    offered = {}
                    review = entry.get("path_review")
                    if not isinstance(review, dict) or not isinstance(review.get("offered_packets"), list):
                        raise ValueError(_guidance_text("saved_path_review_is_missing_its"))
                    for identifier in review["offered_packets"]:
                        offered[identifier] = {
                            (d["id"], path["path_id"]) for d in load_packet(identifier)["documents"]
                            if not d.get("error") for path in d.get("visible_paths", [])
                        }
                if packet not in offered:
                    raise ValueError(_guidance_text("concept_origin_was_not_offered_to"))
                origin["path_review"] = validate_review(
                    entry.get("path_review"), origin["path_citations"], offered,
                    version=plan["hypothesis_policy"]["concept_path_review"],
                )
        checked.append(origin)
    return checked


def verified_paths(refs, document):
    citations = []
    seen = set()
    for ref in refs:
        if not isinstance(ref, dict) or not isinstance(ref.get('reason'), str) or not ref['reason'].strip():
            raise ValueError(_guidance_text("explain_why_each_cited_path_supports"))
        doc = document(ref)
        matches = [p for p in doc.get('visible_paths', []) if p['path_id'] == ref.get('path_id')]
        if len(matches) != 1:
            raise ValueError(_guidance_text("copy_a_unique_path_id_from"))
        key = (ref['source_id'], ref['path_id'])
        if key in seen:
            raise ValueError(_guidance_text("cite_each_source_path_only_once"))
        seen.add(key)
        citations.append({**matches[0], 'source_id': ref['source_id'], 'packet_id': ref['packet_id'],
                          'reason': ref['reason'].strip(), 'validation': 'source_validated_declared_use'})
    return citations


INSTRUCTIONS = "\n" + _guidance_text("source_first_question_contract_overrides_concept") + "\n"
