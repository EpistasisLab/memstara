# To trace how this module is used, follow its import in main.py.
# For concrete inputs and expected outcomes, see ../../tests/test_precision_recall_thresholds.py.
"""Read only persisted Test threshold evidence; never recompute on a UI request."""
import hashlib
import json
import math
import os
from pathlib import Path
from functools import lru_cache


class EvidenceUnavailable(ValueError):
    pass


def bundle_directory(recorded):
    root = Path(os.environ.get('VIEWER_OUTPUT_ROOT', '/outputs')).resolve()
    value = str(recorded or '')
    if '/outputs/' in value:
        relative = value.split('/outputs/', 1)[1]
    elif value.startswith('outputs/'):
        relative = value[len('outputs/'):]
    else:
        raise EvidenceUnavailable('Saved prediction location is not available in the viewer output mount.')
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path.parent.name != 'reproducibility':
        raise EvidenceUnavailable('Saved prediction location is invalid.')
    return path


@lru_cache(maxsize=8)
def _load(file, size, mtime, expected):
    if size > 128 * 1024 * 1024:
        raise EvidenceUnavailable('Threshold evidence exceeds the viewer limit.')
    raw = Path(file).read_bytes()
    if expected and hashlib.sha256(raw).hexdigest() != expected:
        raise EvidenceUnavailable('Threshold evidence integrity check failed.')
    return json.loads(raw)


def for_result(result, fit=0, offset=0, limit=50, model=''):
    primary = result.get('evaluation') or {}
    variants = primary.get('model_results') or {}
    models = [{'key':'', 'label':str(primary.get('model') or 'Primary model') + ' (primary)'}]
    primary_bundle = primary.get('evaluation', {}).get('reproducibility', {}).get('bundle_path')
    for key, item in variants.items():
        if item.get('evaluation', {}).get('reproducibility', {}).get('bundle_path') != primary_bundle:
            models.append({'key':key, 'label':str(item.get('model') or key)})
    if model not in [item['key'] for item in models]:
        raise EvidenceUnavailable('This model does not belong to the result.')
    measured = variants[model] if model else primary
    evaluation = measured.get('evaluation') or {}
    fits = evaluation.get('replicates') or []
    if fit < 0 or fit >= len(fits):
        raise EvidenceUnavailable('This model fit has no saved Test prediction record.')
    proof = evaluation.get('reproducibility') or {}
    directory = bundle_directory(proof.get('bundle_path'))
    root = Path(os.environ.get('VIEWER_OUTPUT_ROOT', '/outputs')).resolve()
    try:
        manifest_bytes = (directory / 'manifest.json').read_bytes()
        manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
        if proof.get('manifest_sha256') and proof['manifest_sha256'] != manifest_hash:
            raise EvidenceUnavailable('Prediction manifest integrity check failed.')
        manifest = json.loads(manifest_bytes)
        name = f'precision-recall-{fit}.json'
        expected = manifest.get('files', {}).get(name)
        file = (directory / name if expected else root / 'precision-recall' / manifest_hash / name).resolve()
        if not file.is_relative_to(root):
            raise EvidenceUnavailable('Invalid threshold evidence location.')
        stat = file.stat()
        checksum = expected or file.with_suffix('.sha256').read_text().strip()
        curve = _load(str(file), stat.st_size, stat.st_mtime_ns, checksum)
        if curve.get('version') != 'test_precision_recall_v1':
            raise EvidenceUnavailable('Unsupported threshold evidence version.')
        if not expected and curve.get('source_manifest_sha256') != manifest_hash:
            raise EvidenceUnavailable('Threshold evidence is linked to a different manifest.')
        if curve.get('source_split_sha256') != manifest.get('files', {}).get(f'split-{fit}.npz'):
            raise EvidenceUnavailable('Threshold evidence is linked to different predictions.')
    except EvidenceUnavailable:
        raise
    except (OSError, ValueError, KeyError):
        raise EvidenceUnavailable('Permanent threshold evidence is not available yet. Original predictions may be missing or awaiting backfill.') from None
    recorded = fits[fit]
    if recorded.get('prediction_sha256') and recorded['prediction_sha256'] != curve.get('prediction_sha256'):
        raise EvidenceUnavailable('Threshold evidence does not match this model fit.')
    if curve.get('status') != 'available':
        raise EvidenceUnavailable(curve.get('reason') or 'Threshold evidence is unavailable.')
    stored = recorded.get('performance', {}).get('test', {}).get('metrics', {}).get('average_precision')
    if stored is None:
        stored = recorded.get('average_precision')
    return {**{key:curve[key] for key in ('n_test','positives','prevalence','threshold_count','point_count','average_precision','method','origin')},
            'status':'available','result_id':result['result_id'],'run_tag':result['run_tag'],
            'model':measured.get('model'), 'models':models, 'model_key':model,
            'fit':fit,'fit_count':len(fits),'stored_ap':stored,
            'stored_ap_matches':None if stored is None else math.isclose(stored,curve['average_precision'],rel_tol=1e-9,abs_tol=1e-12),
            'offset':offset,'limit':limit,'rows':curve['rows'][offset:offset+limit],
            'source':'Permanently saved Test threshold evidence'}
