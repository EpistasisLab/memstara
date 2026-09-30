"""Prepare, audit and execute a frozen pilot; execution is explicitly opt-in.

python -m memstara.pilot_experiment prepare --directory outputs/experiments/pilot
python -m memstara.pilot_experiment check --directory outputs/experiments/pilot
No credentials are written to the manifest. Incomplete gates fail closed.
"""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from memstara.paths import REPO_ROOT
from memstara.pilot_plan import build_plan
from memstara.pilot_runtime import positive, PilotBlocked
from memstara.pipeline.checkpoint import atomic_json


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def fingerprint():
    """Hash current code/resources including uncommitted and untracked source."""
    roots = [REPO_ROOT / 'src', REPO_ROOT.parent / 'motoro' / 'src']
    files = [p for root in roots for p in root.rglob('*')
             if p.is_file() and p.suffix in ('.py', '.md', '.json', '.yaml', '.yml')]
    files += [REPO_ROOT / name for name in ('pyproject.toml', 'environment.yml')
              if (REPO_ROOT / name).exists()]
    return {os.path.relpath(p, REPO_ROOT): digest(p) for p in sorted(files)}


def input_snapshot():
    dataset = Path(os.environ.get('MEMSTARA_DATASET_PATH', '/nonexistent'))
    knowledge = Path(os.environ.get('AGENTIC_OKF_BUNDLE_DIR', '/nonexistent'))
    return {'dataset_path': str(dataset.resolve()),
            'dataset_sha256': digest(dataset) if dataset.is_file() else None,
            'knowledge_path': str(knowledge.resolve()),
            'knowledge_hashes': {str(p.relative_to(knowledge)): digest(p)
                                 for p in sorted(knowledge.rglob('*')) if p.is_file()}
            if knowledge.is_dir() else {}}


def profile_fingerprint(profile):
    frozen = {k: v for k, v in profile.items() if k not in ('acceptance_receipt', 'acceptance_sha256')}
    return hashlib.sha256(json.dumps(frozen, sort_keys=True, allow_nan=False).encode()).hexdigest()


def prepare(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'manifest.json'
    if path.exists():
        raise PilotBlocked('Manifest already exists; preserve it or choose a new study directory')
    plan = build_plan('qwen--qwen38-27b', 'claude-sonnet-5')
    plan.update({
        'study_id': 'pilot-v1-1-' + directory.name,
        'inputs': input_snapshot(), 'source_hashes': fingerprint(),
        'dependencies': subprocess.check_output([sys.executable, '-m', 'pip', 'freeze'], text=True).splitlines(),
        'code_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO_ROOT, text=True).strip(),
        'limits': {'total_budget_usd': None, 'attempt_budget_usd': None,
                   'attempt_timeout_seconds': 7200, 'hosting_reservation_usd': None},
        'approvals': {key: None for key in ('data_eligibility', 'sdoh_scope', 'privacy_review',
                     'quality_reviewer', 'billing_bounds', 'cache_policy')},
        'asaree': {'experiment_id': None, 'api_base': None, 'token_env': 'ASAREE_API_TOKEN',
                   'replicate_labels': {}, 'binding_verified': False},
        'profiles': {
            'Q': {'model': 'qwen--qwen38-27b', 'provider': 'openai',
                  'api_base_env': 'MEMSTARA_LLM_API_BASE', 'key_env': 'OPENAI_API_KEY'},
            'S': {'model': 'claude-sonnet-5', 'provider': None,
                  'api_base_env': None, 'key_env': None}},
    })
    for profile in plan['profiles'].values():
        profile.update({'max_output_tokens': 8192, 'max_request_bytes': 1000000,
                        'max_provider_requests': 80, 'request_reservation_usd': None,
                        'acceptance_receipt': None, 'acceptance_sha256': None})
    for item in plan['schedule']:
        item['condition'] = 'Q' if item['model'] == plan['profiles']['Q']['model'] else 'S'
        item['attempt_id'] = f"{plan['study_id']}-{item['condition']}{item['replicate']:02d}"
    atomic_json(path, plan)
    atomic_json(directory / 'attempts.json', [dict(item, status='not_started') for item in plan['schedule']])
    blind_order = sorted(plan['schedule'], key=lambda r: hashlib.sha256(r['attempt_id'].encode()).hexdigest())
    atomic_json(directory / 'private_review_mapping.json', {
        f'B{i:02d}': row['attempt_id'] for i, row in enumerate(blind_order, 1)})
    with (directory / 'quality_reviews.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['blinded_report_id', 'reviewer', 'rubric_version', 'hypothesis_validity',
                         'evidence_grounding', 'numeric_fidelity', 'interpretation_restraint',
                         'specific_limitations', 'useful_followup', 'critical_error', 'evidence_notes'])
        writer.writerows([[f'B{i:02d}'] + [''] * 10 for i in range(1, 21)])
    return plan


def blockers(plan, *, verify_inputs=True):
    errors = []
    if {k: p['model'] for k, p in plan['profiles'].items()} != {
            'Q': 'qwen--qwen38-27b', 'S': 'claude-sonnet-5'}:
        errors.append('Model identities differ from the approved protocol')
    for key, value in plan['approvals'].items():
        if not isinstance(value, str) or not value.strip():
            errors.append(f'Approval or decision missing: {key}')
    for key in ('total_budget_usd', 'attempt_budget_usd', 'attempt_timeout_seconds'):
        if not positive(plan['limits'].get(key)):
            errors.append(f'Positive approved limit missing: {key}')
    host = plan['limits'].get('hosting_reservation_usd')
    if type(host) not in (int, float) or not (host == 0 or positive(host)):
        errors.append('Hosting reservation and allocation must be explicit (zero requires billing justification)')
    if plan['source_hashes'] != fingerprint():
        errors.append('Source changed since preparation; freeze a new version')
    installed = subprocess.check_output([sys.executable, '-m', 'pip', 'freeze'], text=True).splitlines()
    if installed != plan['dependencies']:
        errors.append('Dependencies changed since preparation')
    if verify_inputs and plan['inputs'] != input_snapshot():
        errors.append('Dataset or knowledge changed since preparation')
    if not plan['inputs']['dataset_sha256'] or not plan['inputs']['knowledge_hashes']:
        errors.append('Dataset and knowledge snapshots required')
    expected = build_plan(plan['profiles']['Q']['model'], plan['profiles']['S']['model'])
    fields = ('model', 'replicate', 'pipeline_replicates')
    if [[r[k] for k in fields] for r in plan['schedule']] != [
            [r[k] for k in fields] for r in expected['schedule']]:
        errors.append('Schedule differs from the balanced 20-attempt protocol')
    if plan['fixed_settings'] != expected['fixed_settings']:
        errors.append('Fixed study settings differ from protocol v1.1')
    for label, profile in plan['profiles'].items():
        if profile['provider'] not in ('openai', 'anthropic', 'azure_foundry'):
            errors.append(f'{label}: provider required')
        if not profile.get('key_env') or not os.environ.get(profile['key_env']):
            errors.append(f'{label}: credential environment variable unavailable')
        if profile.get('api_base_env') and not os.environ.get(profile['api_base_env']):
            errors.append(f'{label}: endpoint environment variable unavailable')
        for key in ('max_output_tokens', 'max_request_bytes', 'max_provider_requests'):
            if type(profile.get(key)) is not int or profile[key] <= 0:
                errors.append(f'{label}: positive integer required: {key}')
        if not positive(profile.get('request_reservation_usd')):
            errors.append(f'{label}: reviewed worst-case request reservation required')
        receipt = Path(profile.get('acceptance_receipt') or '/nonexistent')
        if not receipt.is_file() or digest(receipt) != profile.get('acceptance_sha256'):
            errors.append(f'{label}: frozen acceptance receipt required')
        else:
            evidence = json.loads(receipt.read_text())
            if not (evidence.get('passed') is True and evidence.get('model') == profile['model']
                    and evidence.get('source_hashes') == plan['source_hashes']
                    and evidence.get('profile_sha256') == profile_fingerprint(profile)
                    and evidence.get('tool_calling_passed') is True and evidence.get('io_complete') is True
                    and evidence.get('independent_run') is True):
                errors.append(f'{label}: acceptance does not match the frozen independent-run configuration')
    binding = plan['asaree']
    if not binding.get('binding_verified') or not binding.get('experiment_id'):
        errors.append('ASAREE binding must be verified against the actual experiment')
    if not binding.get('api_base') or not os.environ.get(binding.get('token_env') or ''):
        errors.append('ASAREE endpoint and credential must be available')
    labels = binding.get('replicate_labels', {})
    if set(labels) != {r['attempt_id'] for r in plan['schedule']} or len(set(labels.values())) != 20:
        errors.append('ASAREE requires an explicit unique mapping for all 20 attempt labels')
    return errors


def verify_asaree(directory):
    """Read existing ASAREE cells; never invent labels or create an experiment."""
    from urllib.request import Request, urlopen
    from urllib.parse import urlsplit
    import uuid
    path = directory / 'manifest.json'
    plan = json.loads(path.read_text())
    binding = plan['asaree']
    base = binding.get('api_base') or ''
    parsed = urlsplit(base)
    if (parsed.scheme != 'https' and not (parsed.scheme == 'http' and
            parsed.hostname in ('127.0.0.1', 'localhost'))):
        raise PilotBlocked('ASAREE requires HTTPS or a local HTTP endpoint')
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise PilotBlocked('ASAREE endpoint must not contain credentials or query parameters')
    experiment_id = str(uuid.UUID(binding.get('experiment_id') or ''))
    token = os.environ.get(binding['token_env'])
    if not token:
        raise PilotBlocked('ASAREE credential environment variable is unavailable')
    request = Request(base.rstrip('/') + '/api/experiments/' + experiment_id + '/replicates',
                      headers={'Authorization': 'Bearer ' + token})
    with urlopen(request, timeout=30) as response:
        rows = json.load(response)
    mapping = {}
    for condition in ('Q', 'S'):
        model = plan['profiles'][condition]['model']
        candidates = [r for r in rows if (r.get('factor_values') or {}).get('llm_model') == model]
        if len(candidates) != 10 or any(r.get('metric_values') or r.get('run_id')
                                       or r.get('artifacts') for r in candidates):
            raise PilotBlocked('ASAREE must have exactly ten unused cells for each model')
        if {r['replicate_number'] for r in candidates} != set(range(1, 11)):
            raise PilotBlocked('ASAREE replicate numbers must be 1 through 10 per model')
        labels = [r['replicate_label'] for r in sorted(candidates, key=lambda r: r['replicate_number'])]
        attempts = [r for r in plan['schedule'] if r['condition'] == condition]
        for item, label in zip(attempts, labels, strict=True):
            mapping[item['attempt_id']] = label
    if len(set(mapping.values())) != 20:
        raise PilotBlocked('ASAREE labels are not unique')
    binding.update(binding_verified=True, replicate_labels=mapping)
    atomic_json(path, plan)
    return mapping


def sync_asaree(directory):
    """Explicit upload of allowlisted result bodies; never upload raw journals."""
    from urllib.request import Request, urlopen
    from urllib.parse import quote, urlsplit
    import uuid
    plan = json.loads((directory / 'manifest.json').read_text())
    binding = plan['asaree']
    base = binding.get('api_base') or ''
    parsed = urlsplit(base)
    if (parsed.scheme != 'https' and not (parsed.scheme == 'http' and
            parsed.hostname in ('127.0.0.1', 'localhost'))):
        raise PilotBlocked('ASAREE requires HTTPS or local HTTP')
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise PilotBlocked('Invalid ASAREE endpoint')
    token = os.environ.get(binding['token_env'])
    if not token or not binding.get('binding_verified'):
        raise PilotBlocked('Verified ASAREE binding and credential required')
    experiment_id = str(uuid.UUID(binding['experiment_id']))
    receipt = []
    for item in export(directory):
        if item['body']['artifacts']['attempt_status'] not in ('completed', 'failed'):
            continue
        if not item['replicate_label']:
            raise PilotBlocked('Missing replicate mapping')
        request = Request(base.rstrip('/') + '/api/experiments/' + experiment_id + '/replicates/' +
                          quote(item['replicate_label'], safe=''), method='PUT',
                          data=json.dumps(item['body'], allow_nan=False).encode(),
                          headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        with urlopen(request, timeout=30) as response:
            receipt.append({'attempt_id': item['attempt_id'], 'http_status': response.status})
        atomic_json(directory / 'asaree_sync_receipt.json', receipt)
    return receipt


def command(plan, item, run_dir):
    fixed = plan['fixed_settings']
    return [sys.executable, '-m', 'memstara.pipeline.board', '--run-dir', str(run_dir),
            '--run-tag', item['attempt_id'], '--trials', '1', '--pipeline-replicates', '1',
            '--waves', '1', '--hypothesis-agents', '1', '--interpret-agents', '1',
            '--playbook-hypothesis', fixed['hypothesis_skill'],
            '--playbook-interpreter', fixed['interpretation_skill'],
            '--playbook-explanation', fixed['explanation_skill'], '--y-column', 'HIV_DETECTABLE',
            '--evaluation', json.dumps(fixed['evaluation']), '--max-attempts', '1']


def attempt_environment(profile, policy_path, parent=None):
    env = dict(os.environ if parent is None else parent)
    # Empty values prevent dotenv from reintroducing the other deployment's endpoint.
    env.update(MEMSTARA_LLM_PROVIDER=profile['provider'], MEMSTARA_LLM_MODEL=profile['model'],
               MEMSTARA_LLM_API_BASE=env.get(profile.get('api_base_env') or '', ''),
               MEMSTARA_PILOT_POLICY=str(policy_path), MEMSTARA_RANDOM_CONTROL_POLICY_PATH='',
               MOTORO_LLM_STRUCTURED_MAX_RETRIES='0')
    key = env.get(profile['key_env'], '')
    target = {'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY',
              'azure_foundry': 'ANTHROPIC_FOUNDRY_API_KEY'}[profile['provider']]
    env[target] = key
    return env


def execute_next(directory):
    """One independently assigned attempt, never replace failures or replay unknown work."""
    import fcntl
    with (directory / '.execution.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from memstara.pipeline.reliability import check_study
        check_study(directory, [])
        plan = json.loads((directory / 'manifest.json').read_text())
        errors = blockers(plan)
        if errors:
            raise PilotBlocked('; '.join(errors))
        rows = json.loads((directory / 'attempts.json').read_text())
        check_study(directory, rows)
        if [{k: r[k] for k in plan['schedule'][0]} for r in rows] != plan['schedule']:
            raise PilotBlocked('Attempt ledger no longer matches the frozen schedule')
        frozen_path = directory / 'frozen_manifest.json'
        if frozen_path.exists():
            if json.loads(frozen_path.read_text()) != plan:
                raise PilotBlocked('Study manifest changed after execution began')
        else:
            atomic_json(frozen_path, plan)
        if any(r['status'] == 'running' for r in rows):
            raise PilotBlocked('Unresolved running attempt; reconcile before continuing')
        row = next((r for r in rows if r['status'] == 'not_started'), None)
        if row is None:
            raise PilotBlocked('All 20 attempts already assigned')
        limits = plan['limits']
        reserved = sum(r.get('reserved_usd', 0) for r in rows) + limits['hosting_reservation_usd']
        if reserved + limits['attempt_budget_usd'] > limits['total_budget_usd']:
            raise PilotBlocked('Insufficient total reservation budget for another attempt')
        run_dir = (directory / 'runs' / row['attempt_id']).resolve()
        run_dir.mkdir(parents=True, exist_ok=False)
        profile = plan['profiles'][row['condition']]
        p = {k: profile[k] for k in ('model', 'max_output_tokens', 'max_request_bytes',
                                     'max_provider_requests', 'request_reservation_usd')}
        p.update(attempt_budget_usd=limits['attempt_budget_usd'],
                 request_ledger=str(run_dir / 'request_reservations.jsonl'))
        policy_path = run_dir / 'pilot_policy.json'
        atomic_json(policy_path, p)
        row.update(status='running', started_at=time.time(), reserved_usd=limits['attempt_budget_usd'])
        atomic_json(directory / 'attempts.json', rows)
        try:
            with (run_dir / 'driver.log').open('x') as stream:
                child = subprocess.Popen(command(plan, row, run_dir), cwd=REPO_ROOT,
                                         env=attempt_environment(profile, policy_path),
                                         stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    code = child.wait(timeout=limits['attempt_timeout_seconds'])
                except BaseException:
                    os.killpg(child.pid, signal.SIGTERM)
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.wait()
                    raise
            status = json.loads((run_dir / 'pipeline_status.json').read_text())
            audit = json.loads((run_dir / 'io_audit.json').read_text())
            row.update(status='completed' if code == 0 and status.get('status') == 'completed'
                       and status.get('io_complete') and audit.get('complete') else 'failed', exit_code=code)
        except BaseException as exc:
            row.update(status='failed', error_type=type(exc).__name__)
            raise
        finally:
            row['ended_at'] = time.time()
            atomic_json(directory / 'attempts.json', rows)
        return row


def export(directory):
    """Export only allowlisted administrative fields; full artifacts remain local."""
    plan = json.loads((directory / 'manifest.json').read_text())
    rows = json.loads((directory / 'attempts.json').read_text())
    requests = []
    for row in rows:
        requests.append({'attempt_id': row['attempt_id'],
                         'replicate_label': plan['asaree']['replicate_labels'].get(row['attempt_id']),
                         'body': {'factor_values': {'llm_model': row['model']},
                                  'artifacts': {'attempt_status': row['status'],
                                                'block': row['block'],
                                                'reserved_usd': row.get('reserved_usd'),
                                                'error_type': row.get('error_type')}}})
        measured_path = directory / 'runs' / row['attempt_id'] / 'pilot_measurements.json'
        if measured_path.is_file():
            measured = json.loads(measured_path.read_text())
            requests[-1]['body']['metric_values'] = measured['metrics']
            requests[-1]['body']['artifacts']['confusion_matrix'] = measured['confusion_matrix']
    atomic_json(directory / 'asaree_result_requests.json', requests)
    return requests


def extract_measurements(data):
    """One hypothesis per attempt; never select the best of multiple results."""
    results = data.get('results', [])
    if len(results) != 1:
        raise PilotBlocked('Expected exactly one measured result; preserve failure without selecting a winner')
    result = results[0]
    runs = result.get('evaluation', {}).get('evaluation', {}).get('replicates', [])
    if len(runs) != 1:
        raise PilotBlocked('Expected exactly one ML replicate')
    run = runs[0]
    metrics = {key: run.get(key) for key in ('auc', 'pr_auc', 'average_precision', 'brier', 'f1_at_0_5')}
    # Evaluator scalar metrics may be nested; do not fill absent values with zero.
    for key in metrics:
        if metrics[key] is None:
            metrics[key] = run.get('metrics', {}).get(key)
    for value in metrics.values():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise PilotBlocked('Non-finite or nonnumeric measured metric')
    raw_confusion = run.get('confusion_matrix')
    confusion = ({k: raw_confusion.get(k) for k in ('labels', 'rows', 'columns', 'matrix', 'counts',
                 'n', 'actual_positive', 'actual_negative', 'predicted_positive', 'predicted_negative',
                 'probability_cutoff', 'positive_class', 'metrics', 'formulas', 'unavailable')}
                 if isinstance(raw_confusion, dict) else None)
    if not isinstance(confusion, dict) or len(confusion.get('metrics', {})) != 34:
        raise PilotBlocked('Missing complete confusion-matrix metrics')
    return {'metrics': metrics, 'confusion_matrix': confusion, 'split_id': run.get('split_id'),
            'train_split_id': run.get('train_split_id'), 'task_id': result.get('task_id'),
            'missing_metrics': [k for k, v in metrics.items() if v is None],
            'interpretation_present': bool(result.get('interpretation')),
            'failure_count': len(data.get('failures', []))}


def collect(directory, api_base):
    from urllib.request import urlopen
    from urllib.parse import urlencode, urlsplit
    if urlsplit(api_base).hostname not in ('127.0.0.1', 'localhost'):
        raise PilotBlocked('Results collection is local only')
    rows = json.loads((directory / 'attempts.json').read_text())
    for row in rows:
        if row['status'] not in ('completed', 'failed'):
            continue
        root = directory / 'runs' / row['attempt_id']
        try:
            row['usage'] = usage_summary(root)
            try:
                with urlopen(api_base.rstrip('/') + '/api/pipeline-results?' +
                             urlencode({'run_tags': row['attempt_id']}), timeout=30) as response:
                    data = json.load(response)
                row['api_collection_error'] = None
            except Exception as exc:
                row['api_collection_error'] = type(exc).__name__
                data = {'results': [], 'failures': []}
            if not data.get('results'):
                local = local_measured_result(root)
                if local is not None:
                    data = {'results': [local], 'failures': data.get('failures', [])}
            measured = extract_measurements(data)
            atomic_json(root / 'pilot_measurements.json', measured)
            # Full evaluation is local-only: explainability, ablations, feature
            # mapping and reproducibility references are not lost in scalar export.
            atomic_json(root / 'evaluation_full.json', data['results'][0]['evaluation'])
            interpretation = data['results'][0].get('interpretation')
            if interpretation:
                (root / 'interpretation.md').write_text(interpretation)
            row['metrics'] = measured['metrics']
            row['collection_error'] = None
        except Exception as exc:
            # Preserve previously collected measurements and continue other attempts.
            row['collection_error'] = type(exc).__name__
        finally:
            atomic_json(directory / 'attempts.json', rows)
    atomic_json(directory / 'attempts.json', rows)
    with (directory / 'attempts.csv').open('w', newline='') as stream:
        columns = ['attempt_id', 'condition', 'block', 'status', 'auc', 'pr_auc', 'average_precision',
                   'brier', 'f1_at_0_5', 'collection_error']
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get('metrics', {}).get(k) if k in columns[4:9] else row.get(k)
                             for k in columns})
    export(directory)
    summarize(directory)
    from memstara.pilot_results import build_package
    build_package(directory)
    return rows


def local_measured_result(root):
    """Recover only the single task's artifact with the exact frozen config hash."""
    from memstara.paths import output_dir
    if not (root / 'config.json').exists() or not (root / 'execution.json').exists():
        return None
    config = json.loads((root / 'config.json').read_text())
    calls = json.loads((root / 'execution.json').read_text())['calls']
    ids = {c['task_id'] for c in calls if c.get('task_id') is not None}
    if len(ids) != 1:
        return None
    task_id = next(iter(ids))
    if type(task_id) is not int:
        return None
    candidates = []
    for path in output_dir().glob(f'task_{task_id}_*.evaluation.json'):
        artifact = json.loads(path.read_text())
        if artifact.get('config_hash') == config.get('config_hash') and config.get('config_hash'):
            candidates.append(artifact)
    if len(candidates) != 1:
        return None
    return {'task_id': task_id, 'evaluation': candidates[0], 'interpretation': ''}


def usage_summary(root):
    """Provider-reported counts only; missing usage is unknown, never zero cost."""
    path = root / 'io' / 'events.jsonl'
    if not path.exists():
        return {'available': False}
    outputs, pending = [], 0
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if event['event'] == 'provider_output':
            outputs.append(event['payload'])
        pending += event['event'] == 'provider_unobserved'
    fields = ('prompt_tokens', 'completion_tokens', 'total_tokens',
              'cache_creation_input_tokens', 'cache_read_input_tokens')
    totals = {}
    for key in fields:
        values = [(o.get('usage') or {}).get(key) for o in outputs]
        totals[key] = sum(values) if values and all(type(v) is int and v >= 0 for v in values) else None
    return {'available': bool(outputs), 'response_count': len(outputs), 'unobserved_attempts': pending,
            'response_models': sorted({o['model'] for o in outputs if o.get('model')}),
            'tokens': totals, 'billed_usd': None,
            'billing_status': 'Provider invoice and hosting allocation must be reconciled separately'}


def summarize(directory):
    """Descriptive analysis with assigned-attempt denominators and explicit missingness."""
    import statistics
    rows = json.loads((directory / 'attempts.json').read_text())
    summary = {'scope': 'Exploratory fixed-cohort pilot; no equivalence or clinical validation claim',
               'conditions': {}, 'auc_mean_difference_q_minus_s': None}
    for condition in ('Q', 'S'):
        selected = [r for r in rows if r['condition'] == condition]
        out = {'assigned': len(selected), 'completed': sum(r['status'] == 'completed' for r in selected),
               'failed': sum(r['status'] == 'failed' for r in selected),
               'not_started': sum(r['status'] == 'not_started' for r in selected), 'metrics': {}}
        for key in ('auc', 'pr_auc', 'average_precision', 'brier', 'f1_at_0_5'):
            values = [r.get('metrics', {}).get(key) for r in selected]
            valid = [v for v in values if type(v) in (float, int) and math.isfinite(v)]
            out['metrics'][key] = {'values': valid, 'n': len(valid), 'missing': len(values) - len(valid),
                                  'mean': statistics.mean(valid) if valid else None,
                                  'median': statistics.median(valid) if valid else None,
                                  'std': statistics.stdev(valid) if len(valid) > 1 else None,
                                  'min': min(valid) if valid else None, 'max': max(valid) if valid else None}
            quartiles = statistics.quantiles(valid, n=4, method='inclusive') if len(valid) > 1 else None
            out['metrics'][key]['q1'] = quartiles[0] if quartiles else None
            out['metrics'][key]['q3'] = quartiles[2] if quartiles else None
        summary['conditions'][condition] = out
    means = [summary['conditions'][key]['metrics']['auc']['mean'] for key in ('Q', 'S')]
    if all(m is not None for m in means):
        summary['auc_mean_difference_q_minus_s'] = means[0] - means[1]
    atomic_json(directory / 'descriptive_summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'check', 'commands', 'execute-next',
                                          'export', 'collect', 'package', 'verify-asaree', 'sync-asaree'])
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--results-api', default='http://127.0.0.1:8071')
    args = parser.parse_args()
    from memstara.env import load_env
    load_env()
    directory = args.directory.resolve()
    if args.action == 'prepare':
        prepare(directory)
        print('Prepared 20 attempts; approvals and live acceptance remain required.')
    elif args.action == 'execute-next':
        try:
            print(json.dumps(execute_next(directory)))
        finally:
            try:
                collect(directory, args.results_api)
            except Exception as exc:
                atomic_json(directory / 'collection_status.json', {'complete': False,
                            'error_type': type(exc).__name__})
    elif args.action == 'export':
        export(directory)
        print('Prepared ASAREE result request bodies; nothing uploaded.')
    elif args.action == 'collect':
        collect(directory, args.results_api)
        print('Collected local measurements and all assigned attempt statuses.')
    elif args.action == 'package':
        from memstara.pilot_results import build_package
        summarize(directory)
        print(json.dumps(build_package(directory)))
    elif args.action == 'verify-asaree':
        verify_asaree(directory)
        print('Verified existing ASAREE cells and mapped 20 independent attempts.')
    elif args.action == 'sync-asaree':
        print(json.dumps(sync_asaree(directory)))
    else:
        plan = json.loads((directory / 'manifest.json').read_text())
        errors = blockers(plan)
        if args.action == 'commands':
            atomic_json(directory / 'commands.json', [command(plan, r, directory / 'runs' / r['attempt_id'])
                                                      for r in plan['schedule']])
        atomic_json(directory / 'readiness.json', {'ready': not errors, 'blockers': errors})
        print(json.dumps({'ready': not errors, 'blockers': errors}, indent=2))
        if errors:
            raise SystemExit(2)


if __name__ == '__main__':
    main()
