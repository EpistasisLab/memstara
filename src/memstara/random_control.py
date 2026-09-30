"""Preregistered, feature-count-matched random controls on paired held-out rows."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def freeze_policy(dataset, target):
    """An explicit candidate pool is required; never infer eligible clinical predictors."""
    location = os.environ.get('MEMSTARA_RANDOM_CONTROL_POLICY_PATH', '').strip()
    if not location:
        return None
    import pandas as pd
    policy = json.loads(Path(location).read_text())
    pool = policy.get('eligible_columns')
    if not isinstance(pool, list) or not pool or any(not isinstance(c, str) or not c for c in pool):
        raise ValueError('Random control requires a nonempty eligible_columns list')
    if len(pool) != len(set(pool)) or target in pool:
        raise ValueError('Random-control candidates must be distinct and exclude the target')
    header = set(pd.read_csv(dataset, nrows=0).columns)
    if any(c not in header for c in pool):
        raise ValueError('Random-control candidate absent from dataset')
    count, seed = policy.get('repetitions', 10), policy.get('seed', 42)
    if type(count) is not int or not 1 <= count <= 100:
        raise ValueError('Random-control repetitions must be 1–100')
    if type(seed) is not int or not 0 <= seed <= 2147483547:
        raise ValueError('Invalid random-control selection seed')
    return {'version': 'paired_random_features_v1', 'eligible_columns': sorted(pool),
            'repetitions': count, 'seed': seed, 'dataset_path': str(Path(dataset).resolve()),
            'dataset_sha256': hashlib.sha256(Path(dataset).read_bytes()).hexdigest(),
            'candidate_policy': 'Explicit predeclared candidates; target excluded; baseline held fixed'}


def score_controls(subset_path, target, plan, snapshot, context, reference):
    from memstara.evaluation import score
    import numpy as np
    import pandas as pd
    policy = snapshot['random_control_policy']
    source = Path(policy['dataset_path'])
    reference_runs = reference['evaluation']['replicates']
    try:
        if hashlib.sha256(source.read_bytes()).hexdigest() != policy['dataset_sha256']:
            raise ValueError('Frozen random-control dataset changed')
        frame, subset = pd.read_csv(source), pd.read_csv(subset_path)
        # A shared split ID is meaningful only with identical input row ordering.
        if not frame[subset.columns].equals(subset):
            raise ValueError('Random-control cohort rows differ from hypothesis cohort')
        baseline = context['baseline_columns']
        count = len(set(context['hypothesis_columns']) - set(baseline))
        pool = sorted(set(policy['eligible_columns']) - set(baseline) - {target})
        if not count or len(pool) < count:
            return [{'id': 'random_features', 'status': 'not_applicable',
                     'reason': 'No non-baseline predictors or insufficient eligible candidates'}]
    except Exception as exc:
        return [{'id': 'random_features', 'status': 'failed', 'error_type': type(exc).__name__}]
    variants = []
    for index in range(policy['repetitions']):
        seed = policy['seed'] + index
        selected = sorted(np.random.default_rng(seed).choice(pool, size=count, replace=False).tolist())
        columns = list(dict.fromkeys(baseline + selected))
        item = {'id': f'random_features_{index + 1}', 'label': f'Random feature control {index + 1}',
                'features': columns, 'selection_seed': seed, 'sampled_feature_count': count,
                'hypothesis_overlap': sorted(set(selected) & set(context['hypothesis_columns'])),
                'method': 'Uniform sampling without replacement within each draw; overlaps allowed across draws'}
        try:
            with tempfile.TemporaryDirectory(prefix='random-control-', dir=Path(subset_path).parent) as directory:
                path = Path(directory) / 'subset.csv'
                frame[columns + [target]].to_csv(path, index=False)
                measured = score(path, target, plan, predictors=columns, persist=False, explain=False,
                                 partition=snapshot.get('validation_partition'),
                                 fixed_trials=[r['selected_trial'] for r in reference_runs])
            runs = measured['evaluation']['replicates']
            if [(r['split_id'], r['train_split_id']) for r in runs] != [
                    (r['split_id'], r['train_split_id']) for r in reference_runs]:
                raise ValueError('Random-control splits are not paired')
            item.update(status='completed', auc=measured['auc'], replicates=runs,
                        metric_summary=measured['evaluation']['metric_summary'],
                        delta_from_full=measured['auc'] - reference['auc'],
                        paired_auc_deltas=[r['auc'] - ref['auc'] for r, ref in zip(runs, reference_runs, strict=True)])
        except Exception as exc:
            item.update(status='failed', error_type=type(exc).__name__)
        variants.append(item)
    return variants
