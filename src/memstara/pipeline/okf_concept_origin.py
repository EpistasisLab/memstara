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
    """Each exact extracted concept must occur in its actual returned source quote."""
    origins = item.get('concept_origins')
    concepts = item['predictor_concepts']
    if not isinstance(origins, list) or len(origins) != len(concepts):
        raise ValueError('Supply one concept_origins entry for each predictor_concept in order, extracted from okf_browse')
    config = os.environ.get('MEMSTARA_RUN_CONFIG')
    if not config:
        raise ValueError('Source-first question receipt configuration is unavailable')
    root = Path(config).resolve().parent / 'question_source_packets'
    cache, checked = {}, []

    def load_packet(packet):
        if not isinstance(packet, str) or not re.fullmatch('[a-f0-9]{32}', packet):
            raise ValueError('Copy packet_id from the actual okf_browse response')
        if packet not in cache:
            path = root / f'{packet}.json'
            if root.is_symlink() or path.is_symlink():
                raise ValueError('Source receipt symlinks are not allowed')
            try:
                cache[packet] = json.loads(path.read_text())
            except (OSError, ValueError) as exc:
                raise ValueError('Source receipt is unavailable; browse the OKF again') from exc
        record = cache[packet]
        if (record.get('version') != VERSION or record.get('run_tag') != plan.get('run_tag')
                or record.get('origin_wave') != item.get('origin_wave')):
            raise ValueError('Source packet must belong to this run and Pipeline/Replicate position')
        return record

    def document(entry):
        record = load_packet(entry.get('packet_id', ''))
        source = entry.get('source_id')
        docs = [d for d in record.get('documents', []) if d.get('id') == source and not d.get('error')]
        if len(docs) != 1 or source not in (item.get('source_ids') or []):
            raise ValueError('Include the exact source_id from this packet in source_ids')
        return docs[0]

    for concept, entry in zip(concepts, origins):
        if not isinstance(entry, dict) or entry.get('concept') != concept:
            raise ValueError('concept_origins must match the exact predictor_concepts in order')
        doc = document(entry)
        source, packet, quote = entry['source_id'], entry['packet_id'], entry.get('evidence_quote')
        if not isinstance(quote, str) or not 1 <= len(quote) <= 2000:
            raise ValueError('Copy a bounded evidence_quote and source_id from the returned source packet')
        if quote not in doc.get('text', '') or concept.casefold() not in quote.casefold():
            raise ValueError('Extract the concept name from the quoted OKF text; do not add an unmentioned qualifier or retrospectively search for a proposed concept')
        origin = {'concept': concept, 'packet_id': packet, 'source_id': source,
                  'evidence_quote': quote, 'source_text_sha256': hashlib.sha256(doc['text'].encode()).hexdigest()}
        if plan.get('hypothesis_policy', {}).get('concept_path_citations'):
            refs = entry.get('path_citations')
            if not isinstance(refs, list):
                raise ValueError('Supply path_citations for each concept, or [] for source text alone')
            if doc.get('document_type'):
                origin['document_type'] = doc['document_type']
            domain = doc.get('domain')
            if domain:
                origin['domain'] = domain
                parts = source.split('/')
                origin['source_category'] = parts[1] if domain == 'addiction-kb' and len(parts) > 2 else domain
            origin['path_citations'] = verified_paths(refs, document)
            if plan["hypothesis_policy"].get("concept_path_review"):
                from memstara.pipeline.concept_path_review import validate_review

                offered = plan.get("offered_review_paths", {})
                if plan.get("_revalidate_saved_review"):
                    offered = {}
                    review = entry.get("path_review")
                    if not isinstance(review, dict) or not isinstance(review.get("offered_packets"), list):
                        raise ValueError("Saved path review is missing its packet inventory")
                    for identifier in review["offered_packets"]:
                        offered[identifier] = {
                            (d["id"], path["path_id"]) for d in load_packet(identifier)["documents"]
                            if not d.get("error") for path in d.get("visible_paths", [])
                        }
                if packet not in offered:
                    raise ValueError("Concept origin was not offered to this writer before submission")
                origin["path_review"] = validate_review(entry.get("path_review"), origin["path_citations"], offered)
        checked.append(origin)
    return checked


def verified_paths(refs, document):
    citations = []
    seen = set()
    for ref in refs:
        if not isinstance(ref, dict) or not isinstance(ref.get('reason'), str) or not ref['reason'].strip():
            raise ValueError('Explain why each cited path supports this concept in reason')
        doc = document(ref)
        matches = [p for p in doc.get('visible_paths', []) if p['path_id'] == ref.get('path_id')]
        if len(matches) != 1:
            raise ValueError('Copy a unique path_id from visible_paths in the cited document and packet')
        key = (ref['source_id'], ref['path_id'])
        if key in seen:
            raise ValueError('Cite each source path only once per concept')
        seen.add(key)
        citations.append({**matches[0], 'source_id': ref['source_id'], 'packet_id': ref['packet_id'],
                          'reason': ref['reason'].strip(), 'validation': 'source_validated_declared_use'})
    return citations


INSTRUCTIONS = '''
SOURCE-FIRST QUESTION CONTRACT (overrides concept-search suggestions in the skill):
Browse the actual OKF before choosing predictor concepts. Use okf_list_domains for
its existing categories, then okf_browse to read documents in catalog order. The
question stage has no keyword search, arbitrary document lookup, CSV or matcher.
Do not start from a self-proposed clinical concept and search for supporting text.
Extract each predictor_concept as a concrete clinical entity/measurement phrase
present in the returned text. Do not add an unmentioned subtype, timing or history.
The study target and selected skill guide the research scope, not extra predictors.
For each question submit concept_origins in predictor_concepts order, each with
concept, packet_id, source_id and an exact evidence_quote containing that concept.
Include those sources in source_ids. Explain the source relationship and inferential
limits in rationale. A lexical occurrence is not proof of a mechanism or causality.
Use returned next_offset to browse other documents and text_offset to read later
text in the same page. Document/category order is not a scientific relevance score.
Do not report corpus exhaustion after reading only part of it. The later agent maps
these saved, source-extracted concepts to CSV; it must not substitute new concepts.
'''
