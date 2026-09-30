"""Whole local comparison package, including partial and unavailable results."""
import csv
from io import BytesIO
import json
from urllib.error import URLError

from memstara import pilot_experiment as pe
from memstara.pilot_results import build_package
from memstara.confusion_metrics import confusion_metrics


def study(tmp_path):
    plan = pe.build_plan('qwen--qwen38-27b', 'claude-sonnet-5')
    plan['asaree'] = {'replicate_labels': {}}
    rows = [dict(r, condition='Q' if r['model'].startswith('qwen') else 'S', status='not_started')
            for r in plan['schedule']]
    pe.atomic_json(tmp_path / 'manifest.json', plan)
    pe.atomic_json(tmp_path / 'attempts.json', rows)
    return rows


def result():
    run = dict(auc=.7, pr_auc=.4, average_precision=.41, brier=.2, f1_at_0_5=.5,
               confusion_matrix=confusion_metrics(10, 2, 3, 4))
    return {'task_id': 1, 'interpretation': 'Synthetic interpretation',
            'evaluation': {'evaluation': {'replicates': [run]},
                           'explanation': {'method': 'synthetic SHAP'}}}


def test_empty_package_shows_twenty_pending_attempts_without_invented_measurements(tmp_path):
    study(tmp_path)
    out = build_package(tmp_path)
    assert out['assigned_attempts'] == 20 and out['measured_attempts'] == 0
    assert out['confusion_metric_columns'] == 34
    rows = list(csv.DictReader((tmp_path / 'comparison_all_metrics.csv').open()))
    assert len(rows) == 20 and all(r['auc'] == '' for r in rows)
    assert 'Unknown' in (tmp_path / 'comparison.html').read_text()


def test_api_failure_does_not_prevent_other_attempt_collection(tmp_path, monkeypatch):
    rows = study(tmp_path)
    for r in rows[:2]:
        r['status'] = 'completed'
        (tmp_path / 'runs' / r['attempt_id']).mkdir(parents=True)
    pe.atomic_json(tmp_path / 'attempts.json', rows)
    calls = []

    def respond(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise URLError('private endpoint detail must not be exported')
        return BytesIO(json.dumps({'results': [result()], 'failures': []}).encode())

    monkeypatch.setattr('urllib.request.urlopen', respond)
    out = pe.collect(tmp_path, 'http://127.0.0.1:8071')
    assert out[0]['api_collection_error'] == 'URLError'
    assert out[1]['metrics']['auc'] == .7
    assert len(calls) == 2
    csv_rows = list(csv.DictReader((tmp_path / 'comparison_all_metrics.csv').open()))
    assert len(csv_rows) == 20 and csv_rows[0]['auc'] == '' and csv_rows[1]['auc'] == '0.7'
    assert csv_rows[1]['cm_accuracy'] != ''
    assert 'private endpoint' not in (tmp_path / 'attempts.json').read_text()
    root = tmp_path / 'runs' / rows[1]['attempt_id']
    assert (root / 'evaluation_full.json').exists()
    assert 'synthetic SHAP' in (root / 'evaluation_full.json').read_text()


def test_failed_explanation_retains_ml_and_existing_interpretation(tmp_path, monkeypatch):
    rows = study(tmp_path)
    rows[0]['status'] = 'failed'
    root = tmp_path / 'runs' / rows[0]['attempt_id']
    root.mkdir(parents=True)
    (root / 'interpretation.md').write_text('Previously saved valid interpretation')
    pe.atomic_json(tmp_path / 'attempts.json', rows)
    monkeypatch.setattr('urllib.request.urlopen', lambda *a, **k: BytesIO(b'{"results":[],"failures":[]}'))
    fallback = result()
    fallback['interpretation'] = ''
    monkeypatch.setattr(pe, 'local_measured_result', lambda root: fallback)
    out = pe.collect(tmp_path, 'http://localhost:8071')
    assert out[0]['status'] == 'failed'
    assert out[0]['metrics']['auc'] == .7
    assert (root / 'interpretation.md').read_text() == 'Previously saved valid interpretation'
    index = json.loads((tmp_path / 'artifact_index.json').read_text())['attempts'][0]
    assert all(len(a['sha256']) == 64 for a in index['artifacts'])
