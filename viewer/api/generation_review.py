# To trace how this module is used, follow its import in hypothesis_audit.py.
# For concrete inputs and expected outcomes, see ../../tests/test_generation_review.py.
"""Non-blocking review annotations derived only from recorded generation evidence.

No clinical entailment is inferred from matcher scores, keywords or document reads.
This module does not write scientific records, invoke models, or control execution.
"""
from datetime import datetime, timezone
import hashlib
import json
import re

VERSION = 'generation_review_v1'


def obj(value):
    return value if isinstance(value, dict) else {}


def items(value):
    return value if isinstance(value, list) else []


def review(audit):
    events = []
    for call in items(audit.get('calls')):
        for event in items(call.get('tools')):
            reference = {k: call.get(k) for k in ('run_id', 'stage', 'loop')}
            reference.update({k: event.get(k) for k in ('step_id', 'sequence', 'position', 'tool')})
            events.append((event, reference))
    # A later read must not retrospectively validate an earlier submission.
    submissions = [i for i, (event, _) in enumerate(events)
                   if event.get('tool') == 'create_task' and event.get('success') is not False
                   and obj(event.get('result')).get('task_id') == audit.get('task_id')
                   and audit.get('task_id') is not None and not obj(event.get('result')).get('error')
                   and obj(event.get('arguments')).get('run_tag') == audit.get('run_tag')
                   and obj(event.get('arguments')).get('question_id') in audit.get('question_ids', [])]
    prior = events[:submissions[0] + 1] if submissions else []
    documents = {}
    for event, reference in prior:
        if event.get('success') is False:
            continue
        if event.get('tool') != 'okf_read':
            for source_id in items(event.get('read_source_ids')):
                documents.setdefault(source_id, []).append(({'id': source_id}, reference))
            continue
        for doc in items(obj(event.get('result')).get('documents')):
            if isinstance(doc, dict) and doc.get('id') and not doc.get('error'):
                documents.setdefault(doc['id'], []).append((doc, reference))

    findings = []
    def add(status, code, reason, *, column=None, source_id=None, path_id=None, evidence=None, references=None):
        finding = dict(status=status, code=code, reason=reason, column=column, source_id=source_id,
                       path_id=path_id, evidence=evidence or {}, references=references or [])
        raw = json.dumps([audit.get('audit_id'), VERSION, finding], sort_keys=True, default=str)
        finding['id'] = 'review-' + hashlib.sha256(raw.encode()).hexdigest()[:24]
        finding['method'] = 'recorded_evidence_rule' if status == 'confirmed_issue' else 'screening_rule'
        findings.append(finding)
        return finding['id']

    nk = audit.get('condition') == 'general_knowledge_only'
    csv_matcher_allowed = audit.get('selection_search_policy') == 'cosine_ranked_unique_combinations_v1'
    if nk and obj(audit.get('question_contract')).get('source_ids'):
        add('confirmed_issue', 'no_knowledge_question_citation',
            'The final No Knowledge question contract contains knowledge-source citations.',
            evidence={'source_ids': audit['question_contract']['source_ids']})
    for missing in items(audit.get('missing')):
        add('unable_to_verify', 'incomplete_generation_evidence', str(missing))
    if not submissions:
        add('unable_to_verify', 'submission_lineage_unavailable',
            'No matching successful task receipt establishes which reads preceded this result.')
    for event, reference in prior:
        forbidden_matcher = event.get('kind') == 'matcher' and (
            not csv_matcher_allowed or str(reference.get('stage', '')).startswith(('question', 'concept-evidence-review-')))
        if nk and (event.get('kind') == 'knowledge' or forbidden_matcher):
            add('confirmed_issue', 'no_knowledge_tool_attempt',
                'A tool invocation outside the frozen No Knowledge stage boundary was recorded. '
                'A denied attempt is not evidence that content was retrieved or used.',
                evidence={'tool': event.get('tool'), 'reported_success': event.get('success'),
                          'scope': 'shared_loop_call_not_proof_of_use_by_this_result'}, references=[reference])

    mappings = []
    for mapping in items(audit.get('predictor_evidence')):
        mapping = obj(mapping)
        column, source = mapping.get('column'), mapping.get('source_id')
        rationale = str(mapping.get('rationale') or '')
        first = len(findings)
        reads = documents.get(source, [])
        if nk and source:
            add('confirmed_issue', 'no_knowledge_source_citation',
                'This final No Knowledge mapping contains a knowledge-source citation.',
                column=column, source_id=source, evidence={'recorded_rationale': rationale})
        elif not nk and not reads:
            add('unable_to_verify', 'cited_source_read_unavailable',
                'A successful read of this cited source before the matching task submission was not verified. '
                'Missing records do not prove that the agent invented the concept.', column=column, source_id=source)
        if re.search(r'\b(proxy|subtype|near.synonym|broader|narrower|extension)\b', rationale, re.I):
            add('review_needed', 'mapping_scope_review',
                'The agent describes a proxy, specificity change or concept extension. Check that the selected '
                'CSV measurement represents the supported concept. This wording alone is not a violation.',
                column=column, source_id=source, evidence={'recorded_rationale': rationale})
        if re.search(r'\bminimum\b', rationale, re.I) and re.search(r'\b(add\w*|includ\w*|reach|meet|satisf\w*)\b', rationale, re.I):
            add('review_needed', 'minimum_count_motivation',
                'The rationale mentions adding or including a predictor in connection with a minimum count. '
                'Check its independent justification; another level of one variable family is not automatically unsupported.',
                column=column, source_id=source, evidence={'recorded_rationale': rationale})
        if re.search(r'\bunsupported\b|not (?:explicitly )?(?:named|mentioned|supported)|does not (?:name|link|support)', rationale, re.I):
            add('review_needed', 'declared_support_limitation',
                'The recorded rationale describes a support limitation. Compare the precise claim with the cited passage; '
                'a keyword cannot establish biomedical entailment.', column=column, source_id=source,
                evidence={'recorded_rationale': rationale})
        if re.search(r'\bbaseline\b|pre[- ](?:treatment|outcome)', str(mapping.get('concept') or ''), re.I) and re.search(
                r'unknown|unverified|not (?:specified|documented|stated)', rationale, re.I):
            add('review_needed', 'timing_claim_review',
                'The proposed concept asserts a measurement time while its rationale records uncertainty. '
                'Do not treat the stated time as a verified measurement fact.', column=column,
                evidence={'concept': mapping.get('concept'), 'recorded_rationale': rationale})
        matches = []
        catalog = []
        for event, reference in prior:
            if event.get('success') is False:
                continue
            if event.get('kind') == 'matcher':
                payload = obj(event.get('result'))
                returned = items(payload.get('results')) if 'results' in payload else [payload]
                for result in returned:
                    for candidate in items(obj(result).get('candidates')):
                        if obj(candidate).get('feature_name') == column:
                            matches.append({'query_concept': obj(result).get('concept'),
                                            'candidate': candidate, 'reference': reference,
                                            'association': 'exact_column_in_returned_candidates_not_proof_of_selection_or_support'})
            elif event.get('kind') == 'csv_catalog':
                # Do not infer a column linkage from approximate string matching.
                def contains(value):
                    if isinstance(value, dict):
                        return any(contains(v) for v in value.values())
                    if isinstance(value, list):
                        return any(contains(v) for v in value)
                    return isinstance(value, str) and value == column
                if contains(event.get('result')):
                    catalog.append(reference)
        mappings.append({'column': column, 'concept': mapping.get('concept'), 'source_id': source,
                         'source_reads': [{'reference': ref,
                                           'source_sha256': obj(doc.get('knowledge_provenance')).get('parsed_source_sha256')}
                                          for doc, ref in reads],
                         'matcher_candidates': matches, 'csv_catalog_reads': catalog,
                         'matcher_status': 'not_permitted_in_no_knowledge' if nk and not csv_matcher_allowed else
                                           'candidate_recorded' if matches else 'no_exact_candidate_link_recorded',
                         'finding_ids': [f['id'] for f in findings[first:]],
                         'semantic_support': 'not_assessed'})

    for i in submissions:
        event, reference = events[i]
        for path in items(obj(event.get('arguments')).get('path_uses')):
            path = obj(path); source = path.get('source_id'); identifier = path.get('path_id')
            if nk:
                add('confirmed_issue', 'no_knowledge_path_citation',
                    'The final No Knowledge task contains a graph-path citation.', source_id=source,
                    path_id=identifier, references=[reference])
                continue
            reads = documents.get(source, [])
            supplied = {str(p['path_id']) for doc, _ in reads
                        for p in items(obj(doc.get('knowledge_provenance')).get('paths'))
                        if isinstance(p, dict) and p.get('path_id') is not None}
            if str(identifier) in supplied:
                continue
            complete_inventory = bool(reads) and all(
                isinstance(obj(doc.get('knowledge_provenance')).get('paths'), list)
                and obj(obj(doc.get('knowledge_provenance')).get('path_inventory')).get('truncated') is False
                for doc, _ in reads)
            add('confirmed_issue' if complete_inventory else 'unable_to_verify',
                'path_id_not_returned' if complete_inventory else 'path_inventory_incomplete',
                'The submitted path ID does not occur in the recorded returned inventory. '
                'An unavailable structured inventory does not mean the document has no graph paths; '
                'a descriptive row or pattern cannot be represented as a returned ID.' if complete_inventory else
                'The recorded inventory is missing, truncated or incomplete, so this path ID cannot be verified.',
                source_id=source, path_id=identifier, references=[reference] + [ref for _, ref in reads],
                evidence={'submitted_path_id': identifier, 'returned_path_ids': sorted(supplied)})
    # Source/path issues belong to every mapping using that source, without altering it.
    for mapping in mappings:
        mapping['finding_ids'] = list(dict.fromkeys(mapping['finding_ids'] + [f['id'] for f in findings
            if f['column'] is None and f['source_id'] and f['source_id'] == mapping['source_id']]))
    counts = {status: sum(f['status'] == status for f in findings)
              for status in ('confirmed_issue', 'review_needed', 'unable_to_verify')}
    return {'version': VERSION, 'reviewed_at': datetime.now(timezone.utc).isoformat(),
            'execution_effect': 'none', 'storage': 'derived_from_immutable_records_on_read_and_included_in_exports',
            'rule_basis': 'recorded_condition_and_evidence_not_current_skill_catalog',
            'frozen_skill_versions': [call.get('skill') for call in items(audit.get('calls')) if call.get('skill')],
            'semantic_support': 'not_assessed', 'counts': counts, 'findings': findings, 'mappings': mappings,
            'notice': 'Review annotations never block, retry, delete or change an experiment. '
                      'No findings is not semantic clearance. Matcher similarity is not OKF evidence.'}
