# This test imports local code from ../viewer/api/precision_recall.py and
# ../src/memstara/precision_recall_evidence.py.
# Cases include "all thresholds match sklearn with ties" and "missing and unsafe evidence is
# explicit".
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import precision_recall_curve, average_precision_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'viewer/api'))
from precision_recall import for_result, EvidenceUnavailable, bundle_directory
from memstara.precision_recall_evidence import build, backfill_bundle


@pytest.mark.parametrize('seed', range(5))
def test_all_thresholds_match_sklearn_with_ties(seed):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 2, 100)
    p = np.round(rng.random(100), 1)
    curve = build(y, p)
    rows = curve['rows']
    expected_p, expected_r, expected_t = precision_recall_curve(y, p)
    np.testing.assert_array_equal([r['threshold'] for r in rows[:-1]], expected_t)
    np.testing.assert_allclose([r['precision'] for r in rows], expected_p)
    np.testing.assert_allclose([r['recall'] for r in rows], expected_r)
    assert sum(r['ap_contribution'] for r in rows) == pytest.approx(average_precision_score(y, p))
    for row in rows[:-1]:
        assert row['tp'] == np.sum((p >= row['threshold']) & (y == 1))
        assert row['fp'] == np.sum((p >= row['threshold']) & (y == 0))



def fixture(tmp_path, monkeypatch):
    monkeypatch.setenv('VIEWER_OUTPUT_ROOT', str(tmp_path))
    directory = tmp_path / 'research_inputs/derived/reproducibility/ml-example'
    directory.mkdir(parents=True)
    y = np.array([1]*23 + [0]*144 + [1]*81 + [0]*606)
    p = np.array([.2559838593006134]*167 + [.2703966498374939]*687)
    file = directory/'split-0.npz'
    np.savez_compressed(file, labels=y, probability=p)
    manifest = directory/'manifest.json'
    manifest.write_text(json.dumps({'files':{'split-0.npz':hashlib.sha256(file.read_bytes()).hexdigest()}}))
    result = {'result_id':1,'run_tag':'actual-example','evaluation':{'model':'xgboost','evaluation':{
        'replicates':[{'prediction_sha256':hashlib.sha256(p.tobytes()).hexdigest(),'average_precision':.1187611068150119}],
        'reproducibility':{'bundle_path':'/app/outputs/research_inputs/derived/reproducibility/ml-example',
                           'manifest_sha256':hashlib.sha256(manifest.read_bytes()).hexdigest()}}}}
    saved = directory/'result.json'
    saved.write_text(json.dumps(result['evaluation']))
    manifest.write_text(json.dumps({'files':{'split-0.npz':hashlib.sha256(file.read_bytes()).hexdigest(),
                                            'result.json':hashlib.sha256(saved.read_bytes()).hexdigest()}}))
    result['evaluation']['evaluation']['reproducibility']['manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    return result, file


def test_actual_two_score_case_pagination_and_integrity(tmp_path, monkeypatch):
    result, file = fixture(tmp_path, monkeypatch)
    original = file.read_bytes()
    paths = backfill_bundle(file.parent, tmp_path)
    before = paths[0].stat().st_mtime_ns
    backfill_bundle(file.parent, tmp_path)
    assert paths[0].stat().st_mtime_ns == before
    assert file.read_bytes() == original
    page = for_result(result, limit=2)
    assert page['threshold_count'] == 2 and page['point_count'] == 3
    assert page['stored_ap_matches'] is True
    assert page['average_precision'] == pytest.approx(.1187611068150119)
    assert page['prevalence'] == 104/854
    assert page['rows'][0]['tp'] == 104 and page['rows'][1]['tp'] == 81
    assert sum(r['ap_contribution'] for r in page['rows']) == pytest.approx(page['average_precision'])
    endpoint = for_result(result, offset=2)['rows'][0]
    assert endpoint['endpoint'] and endpoint['threshold'] is None
    assert endpoint['precision'] == 1 and endpoint['recall'] == 0
    result['evaluation']['evaluation']['replicates'][0]['prediction_sha256'] = 'wrong'
    with pytest.raises(EvidenceUnavailable, match='match'):
        for_result(result)


def test_missing_and_unsafe_evidence_is_explicit(tmp_path, monkeypatch):
    result, file = fixture(tmp_path, monkeypatch)
    with pytest.raises(EvidenceUnavailable):
        for_result(result, fit=1)
    file.unlink()
    with pytest.raises(EvidenceUnavailable, match='not available'):
        for_result(result)
    with pytest.raises(EvidenceUnavailable):
        bundle_directory('/app/outputs/../../reproducibility/secret')
    assert build([0,0],[.1,.2])['status'] == 'unavailable'
    with pytest.raises(ValueError):
        build([0,1],[.1,float('nan')])
