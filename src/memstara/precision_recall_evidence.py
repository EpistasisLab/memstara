# To trace how this module is used, follow its import in reproducibility.py and
# ../../deployment/backfill-pr-evidence.py.
# For concrete inputs and expected outcomes, see ../../tests/test_precision_recall_thresholds.py.
"""Durable Test threshold evidence, distinct from fixed-cutoff metrics."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

VERSION = 'test_precision_recall_v1'


# For a worked input to build(), see test_all_thresholds_match_sklearn_with_ties in
# ../../tests/test_precision_recall_thresholds.py.
def build(labels, probability, *, recorded_ap=None, prediction_sha256=None):
    import numpy as np
    from sklearn.metrics import precision_recall_curve, average_precision_score

    y, p = np.asarray(labels), np.asarray(probability)
    if (y.ndim != 1 or y.shape != p.shape or not len(y) or not np.isin(y, [0, 1]).all()
            or not np.isfinite(p).all() or ((p < 0) | (p > 1)).any()):
        raise ValueError('Invalid binary labels or probabilities')
    positive = int(np.sum(y == 1))
    digest = hashlib.sha256(p.tobytes()).hexdigest()
    if prediction_sha256 and prediction_sha256 != digest:
        raise ValueError('Saved predictions do not match the model fit')
    common = dict(version=VERSION, n_test=len(y), positives=positive, prevalence=positive/len(y),
                  prediction_sha256=digest, scope='held_out_test',
                  method='AP = sum((Recall[i] - Recall[i+1]) * Precision[i]); ascending thresholds')
    if not positive:
        return dict(common, status='unavailable', reason='No positive Test labels; AP is undefined.')
    precision, recall, thresholds = precision_recall_curve(y, p, drop_intermediate=False)
    contributions = (recall[:-1] - recall[1:]) * precision[:-1]
    ap = float(average_precision_score(y, p))
    if not np.isclose(contributions.sum(), ap, rtol=1e-12, atol=1e-15):
        raise ValueError('AP contributions do not reproduce Average Precision')
    matches = None if recorded_ap is None else bool(np.isclose(recorded_ap, ap, rtol=1e-9, atol=1e-12))
    predicted = len(p) - np.searchsorted(np.sort(p), thresholds, side='left')
    tp = np.rint(recall[:-1] * positive).astype(int)
    rows = [dict(index=i+1, threshold=float(t), precision=float(precision[i]), recall=float(recall[i]),
                 tp=int(tp[i]), fp=int(predicted[i]-tp[i]), fn=int(positive-tp[i]),
                 ap_contribution=float(contributions[i]), endpoint=False) for i,t in enumerate(thresholds)]
    rows.append(dict(index=len(rows)+1, threshold=None, precision=1.0, recall=0.0,
                     tp=None, fp=None, fn=None, ap_contribution=0.0, endpoint=True))
    return dict(common, status='available', threshold_count=len(thresholds), point_count=len(rows),
                average_precision=ap, stored_ap=recorded_ap, stored_ap_matches=matches, rows=rows)


def write(path: Path, value):
    """Atomic durable JSON; original evidence files are never overwritten by backfill."""
    import os
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.pr-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, allow_nan=False, separators=(',', ':'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


# For a worked input to backfill_bundle(), see test_actual_two_score_case_pagination_and_integrity
# in ../../tests/test_precision_recall_thresholds.py.
def backfill_bundle(directory: Path, output_root: Path):
    import numpy as np

    manifest_file = directory / 'manifest.json'
    manifest_bytes = manifest_file.read_bytes()
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    result_file = directory / 'result.json'
    if hashlib.sha256(result_file.read_bytes()).hexdigest() != manifest['files'].get('result.json'):
        raise ValueError('Result integrity mismatch')
    result = json.loads(result_file.read_text())
    fits = result.get('evaluation', {}).get('replicates', [])
    paths = []
    for i, fit in enumerate(fits):
        name = f'precision-recall-{i}.json'
        if name in manifest['files']:
            paths.append(directory / name)
            continue
        destination = output_root / 'precision-recall' / manifest_hash / name
        checksum = destination.with_suffix('.sha256')
        if destination.is_file() and checksum.is_file():
            if hashlib.sha256(destination.read_bytes()).hexdigest() != checksum.read_text().strip():
                raise ValueError('Permanent threshold evidence integrity mismatch')
            paths.append(destination)
            continue
        split = directory / f'split-{i}.npz'
        split_hash = hashlib.sha256(split.read_bytes()).hexdigest()
        if split_hash != manifest['files'].get(split.name):
            raise ValueError('Prediction file integrity mismatch')
        with np.load(split, allow_pickle=False) as data:
            measured = fit.get('performance', {}).get('test', {}).get('metrics', {})
            value = build(data['labels'], data['probability'],
                          recorded_ap=measured.get('average_precision', fit.get('average_precision')),
                          prediction_sha256=fit.get('prediction_sha256'))
        value.update(fit=i, model=result.get('model'), seed=fit.get('seed'),
                     source_manifest_sha256=manifest_hash, source_split_sha256=split_hash,
                     source_bundle=str(directory), origin='historical_backfill')
        write(destination, value)
        checksum.write_text(hashlib.sha256(destination.read_bytes()).hexdigest() + '\n')
        paths.append(destination)
    return paths
