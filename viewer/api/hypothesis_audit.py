# To trace how this module is used, follow its import in main.py and developer.py.
# For concrete inputs and expected outcomes, see ../../tests/test_generation_review.py and
# ../../tests/test_hypothesis_generation_audit.py.
"""Read recorded generation evidence on demand; never substitute today's skills.

The ledger proves recorded inputs/actions, not the origin of a model's internal
reasoning or semantic support for a medical claim. No model requests or DB writes.
"""
import hashlib
import json
import re
from pathlib import Path

import run_artifacts as archive

VERSION = 'hypothesis_generation_audit_v1'
CATALOG_TOOLS = {'lookup_predictor_catalog', 'describe_dataset', 'list_columns', 'search_columns'}
SUBMISSION_TOOLS = {'propose_questions', 'register_concepts', 'claim_question', 'create_task', 'review_candidate'}
MATCH_TOOLS = {'match', 'match_many', 'match_features', 'match_concepts', 'match_concept'}
NO_KNOWLEDGE_TOOLS = {'lookup_predictor_catalog', 'propose_questions', 'register_concepts', 'create_task', 'review_candidate'}


def audit_id(tag, result_id):
    return 'gen-' + hashlib.sha256(json.dumps([tag, result_id], separators=(',', ':')).encode()).hexdigest()


def obj(value):
    return value if isinstance(value, dict) else {}


def decode(value):
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            break
    return value


def safe(value):
    """Exclude credential keys and private reasoning fields, including nested JSON."""
    if isinstance(value, dict):
        return {k: safe(v) for k, v in value.items()
                if not re.search(r'(?i)(api.?key|authorization|password|secret|access.?token|reasoning|thinking|chain.of.thought)', k)}
    if isinstance(value, list):
        return [safe(v) for v in value]
    if isinstance(value, str):
        parsed = decode(value)
        if isinstance(parsed, (dict, list)):
            return safe(parsed)
        value = re.sub(r'(?i)\bBearer\s+[^\s"\']+', 'Bearer [REDACTED]', value)
        return re.sub(r'://[^/\s:@]+:[^@\s]+@', '://[REDACTED]@', value)
    return value


def confined(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('Unsafe evidence path')
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Evidence escaped execution directory')
    return path


def verified_steps(root, call):
    ref = obj(call.get('step_evidence'))
    raw = confined(root, ref.get('path')).read_bytes()
    if not ref.get('sha256') or hashlib.sha256(raw).hexdigest() != ref['sha256']:
        raise ValueError('Step evidence hash mismatch')
    value = json.loads(raw)
    if any(value.get(k) != call.get(k) for k in ('run_id', 'stage', 'loop')):
        raise ValueError('Step evidence identity mismatch')
    if not isinstance(value.get('steps'), list):
        raise ValueError('Step evidence is incomplete')
    return value


# Use the recorded steps to reconstruct the tools that actually ran for the audit view.
def tools_from_steps(steps, reader=None):
    """Retain invocation order, failures and model-declared submission rationales.

    Do not export step input/output/LLM reasoning. Unknown tool payloads (including
    arbitrary file/database readers) stay in the original private trace; their
    invocation metadata remains visible for boundary review.
    """
    events = []
    for step in steps:
        step = obj(step)
        payload = obj(decode(step.get('tool_call')))
        calls = payload.get('calls') if isinstance(payload.get('calls'), list) else [payload]
        for position, raw in enumerate(calls):
            tool = obj(raw)
            name = tool.get('tool')
            if not isinstance(name, str):
                continue
            name = name.rsplit('.', 1)[-1]
            source = obj(reader)
            is_knowledge = (name in (source.get('tools') or [])
                            or bool(source.get('server') and tool.get('server') == source['server'])
                            or (source.get('format', 'okf') == 'okf' and name.startswith('okf_')))
            is_matcher = 'matcher' in str(tool.get('server', '')).lower() or name in MATCH_TOOLS
            retain = (is_knowledge and source.get('format', 'okf') == 'okf') or is_matcher or name in CATALOG_TOOLS | SUBMISSION_TOOLS
            receipt = obj(source.get('read_receipts')).get(name)
            ids = []
            if receipt and tool.get('success') is not False:
                body = obj(decode(tool.get('result')))
                records = body.get(receipt['collection'], []) if receipt.get('collection') else [body]
                if isinstance(records, list):
                    ids = [record[receipt['id']] for record in records if isinstance(record, dict)
                           and not record.get('error') and isinstance(record.get(receipt['id']), str)]
            events.append({
                'step_id': step.get('id'), 'sequence': step.get('sequence'), 'position': position,
                'at': step.get('started_at'), 'server': tool.get('server'), 'tool': name,
                'kind': 'knowledge' if is_knowledge else 'matcher' if is_matcher else
                        'csv_catalog' if name in CATALOG_TOOLS else 'submission' if name in SUBMISSION_TOOLS else 'other',
                'success': tool.get('success'), 'error_type': tool.get('error_type'),
                'arguments': safe(decode(tool.get('arguments'))) if retain else None,
                'result': safe(decode(tool.get('result'))) if retain else None,
                'payload_coverage': 'recorded' if retain else 'metadata_only',
                **({'read_source_ids': ids} if receipt else {}),
            })
    return events


def loop_context(tag, loop, config, root=None, candidates=None):
    context = {'calls': [], 'missing': [], 'scope': 'question_and_hypothesis_calls_in_original_loop'}
    root = root or archive.directory_for(tag)
    if root is None or type(loop) is not int or loop < 1:
        context['missing'].append('Execution directory or original loop identity was not recorded.')
        return context
    root = Path(root)
    # execution.json is compact metadata; do not load all historical prompts/calls.
    if candidates is None:
        candidates = recorded_calls(root)
    candidates = [c for c in candidates if isinstance(c, dict) and c.get('loop') == loop
                  and str(c.get('stage', '')).startswith(('question', 'hypothesis', 'concept-evidence-review-'))]
    if not candidates:
        context['missing'].append('No question/hypothesis call identities were recorded for this loop.')
    for call in candidates:
        record = {k: call.get(k) for k in ('run_id', 'stage', 'loop', 'seq', 'skill', 'status', 'step_evidence')}
        record.update(tools=[], input=None, configured_tools=None, coverage='not_recorded',
                      association='loop_shared_not_necessarily_used_by_this_result')
        # New per-call index records the effective source/tool policy. Legacy runs
        # retain their original step evidence; never create retrospective receipts.
        ref = obj(call.get('generation_audit'))
        if ref:
            try:
                raw = confined(root, ref.get('path')).read_bytes()
                if hashlib.sha256(raw).hexdigest() != ref.get('sha256'):
                    raise ValueError('Audit index hash mismatch')
                indexed = json.loads(raw)
                if indexed.get('run_tag') != tag or indexed.get('run_id') != call.get('run_id') or indexed.get('loop') != loop:
                    raise ValueError('Audit index identity mismatch')
                record['effective_knowledge_condition'] = indexed.get('knowledge_condition')
            except (OSError, ValueError, TypeError):
                context['missing'].append(f"Generation index unavailable or invalid for {call.get('run_id')}.")
        try:
            steps = verified_steps(root, call)
            record.update(coverage='verified_step_evidence', input=safe(steps.get('input')),
                          configured_tools=steps.get('allowed_tools'), tools=tools_from_steps(steps['steps'], config.get('knowledge_reader')))
        except (OSError, ValueError, TypeError, AttributeError):
            context['missing'].append(f"Verified step evidence unavailable for {call.get('run_id')}.")
        skill_id = obj(call.get('skill') or call.get('generation_skill')).get('id')
        # Preserve matching frozen instructions only; do not consult the live catalog.
        record['frozen_instructions'] = [
            {'key': key, 'text': safe(value['system_prompt']),
             'sha256': hashlib.sha256(value['system_prompt'].encode()).hexdigest()}
            for key, value in obj(config.get('prompts')).items()
            if skill_id and key.endswith(':' + skill_id)
            and isinstance(value, dict)
            and isinstance(value.get('system_prompt'), str)
        ]
        if not record['frozen_instructions']:
            context['missing'].append(f"Frozen skill instructions unavailable for {call.get('run_id')}.")
        context['calls'].append(record)
    return context


def assemble(row, config, context):
    tag, result_id = row['run_tag'], row['result_id']
    evaluation = obj(decode(row.get('evaluation')))
    identity = archive.result_identity(config, tag, row.get('trial', 0))
    skills = obj(evaluation.get('skills')).get('hypothesis') or []
    mode = config.get('knowledge_mode')
    no_knowledge = skills == ['hiv-no-knowledge'] or mode == 'llm_only' or bool(config.get('no_knowledge_condition'))
    if no_knowledge:
        condition = 'general_knowledge_only'
    elif mode and mode != 'okf':
        condition = 'external_knowledge'
    else:
        condition = 'okf_based' if skills or mode == 'okf' else 'not_recorded'
    missing = list(context['missing'])
    calls = context['calls']
    events = [event for call in calls for event in call['tools']]
    task_events = [e for e in events if e['tool'] == 'create_task'
                   and obj(e['result']).get('task_id') == row.get('task_id')
                   and row.get('task_id') is not None
                   and obj(e['arguments']).get('run_tag') == tag
                   and obj(e['arguments']).get('trial') == row.get('trial')
                   and not obj(e['result']).get('error') and e.get('success') is not False]
    question_ids = sorted({obj(e['arguments'])['question_id'] for e in task_events
                           if type(obj(e['arguments']).get('question_id')) is int})
    if not task_events:
        missing.append('No matching successful create_task receipt was recorded; task provenance is incomplete.')
    contract = obj(evaluation.get('question_contract'))
    mapping = evaluation.get('feature_mapping')
    if not contract:
        missing.append('Question contract was not recorded.')
    if not isinstance(mapping, list):
        missing.append('Predictor mapping rationales were not recorded.')
    read_ids = set()
    for event in events:
        if 'read_source_ids' in event:
            read_ids.update(event['read_source_ids'])
        elif event['tool'] == 'okf_read' and event.get('success') is not False:
            documents = obj(event['result']).get('documents') or []
            for doc in documents if isinstance(documents, list) else []:
                if isinstance(doc, dict) and doc.get('id') and not doc.get('error'):
                    read_ids.add(doc['id'])
    flags = []
    csv_matcher_allowed = config.get('selection_search_policy') == 'cosine_ranked_unique_combinations_v1'
    nk_tools = NO_KNOWLEDGE_TOOLS | ({'match_concepts', 'match_concept'} if csv_matcher_allowed else set())
    if no_knowledge:
        for e in events:
            if e['tool'] not in nk_tools:
                flags.append({'code': 'non_catalog_tool_observed', 'tool': e['tool'], 'sequence': e['sequence']})
        if contract.get('source_ids') or row.get('okf_concept_ids') or any(obj(m).get('source_id') for m in (mapping if isinstance(mapping, list) else [])):
            flags.append({'code': 'knowledge_citation_in_no_knowledge_result'})
    predictor_evidence = []
    for m in mapping if isinstance(mapping, list) else []:
        m = obj(m)
        source = m.get('source_id')
        predictor_evidence.append({**safe(m), 'rationale_origin': 'agent_declared',
            'source_read_status': 'recorded_read_in_this_loop' if source in read_ids else
                                  'not_applicable' if no_knowledge and not source else 'not_verified',
            'semantic_support': 'not_assessed'})
    frozen_boundary = any('OKF-only evidence boundary' in i['text'] or 'General-knowledge-only evidence boundary' in i['text']
                          for c in calls for i in c['frozen_instructions'])
    value = {
        'schema_version': VERSION, 'audit_id': audit_id(tag, result_id), **identity,
        'result_id': result_id, 'task_id': row.get('task_id'), 'question_ids': question_ids,
        'hypothesis_skills': skills, 'condition': condition, 'knowledge_format': mode, 'frozen_evidence_boundary_present': frozen_boundary,
        'status': 'partial' if missing else 'recorded', 'missing': list(dict.fromkeys(missing)),
        'question': row.get('perspective'), 'hypothesis': row.get('hypothesis'),
        'target': row.get('y_column') or config.get('y_column'),
        'question_contract': safe(contract), 'selected_predictors': row.get('columns_used') or row.get('columns') or [],
        'predictor_evidence': predictor_evidence,
        'submission_review': safe(evaluation.get('evidence_review')),
        'selection_search': safe(evaluation.get('selection_search')),
        'selection_search_policy': config.get('selection_search_policy'),
        'path_provenance': safe(obj(evaluation.get('knowledge_provenance')).get('path_reporting')),
        'path_disclosures': safe([i.get('path_disclosure') for i in evaluation.get('interpretations', []) if isinstance(i, dict) and i.get('path_disclosure')] or evaluation.get('path_disclosure')),
        'path_uses': [safe(obj(e['arguments']).get('path_uses', [])) for e in task_events],
        'source_ids_read': sorted(read_ids), 'calls': calls,
        'boundary_review': {'flags': flags, 'status': 'review_required' if flags else
                            'not_assessed' if missing or condition == 'not_recorded' else 'no_recorded_violation_found',
                            'coverage': 'partial' if missing else 'recorded_steps_only',
                            'prompt_contamination': 'not_semantically_assessed'},
        'limitations': [
            'Recorded calls and inputs are observable evidence, not proof of the model\'s internal reasoning.',
            'A successful document read does not establish semantic support, use, or causality.',
            'Calls are shared by this original loop; only matching task receipts are linked to this result.',
            'Missing historical evidence is not reconstructed from current skills, knowledge files or other executions.',
        ],
    }
    from generation_review import review
    value['review'] = review(value)
    return value


def recorded_calls(root):
    manifest = obj(archive.read_json(Path(root) / 'execution.json')) if root is not None else {}
    return manifest.get('calls') if isinstance(manifest.get('calls'), list) else []


def for_result(row, config=None, contexts=None):
    config = config if config is not None else archive.config_for(row['run_tag']) or {}
    identity = archive.result_identity(config, row['run_tag'], row.get('trial', 0))
    key = (row['run_tag'], identity.get('iteration'))
    contexts = contexts if contexts is not None else {}
    if key not in contexts:
        # One compact manifest read per execution in a bulk export, rather than
        # re-reading/scanning its entire call list for every saved result.
        manifest_key = ('manifest', row['run_tag'])
        if manifest_key not in contexts:
            root = archive.directory_for(row['run_tag'])
            grouped = {}
            for call in recorded_calls(root):
                if isinstance(call, dict) and type(call.get('loop')) is int:
                    grouped.setdefault(call['loop'], []).append(call)
            contexts[manifest_key] = (root, grouped)
        root, grouped = contexts[manifest_key]
        contexts[key] = loop_context(*key, config, root=root, candidates=grouped.get(key[1], []))
    return assemble(row, config, contexts[key])
