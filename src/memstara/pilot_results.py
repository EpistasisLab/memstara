"""Local comparison package with all assignments, missingness and artifact hashes."""
import csv
from html import escape
import json
from pathlib import Path

from memstara.confusion_metrics import confusion_metrics
from memstara.pipeline.checkpoint import atomic_json

CORE = ('auc', 'pr_auc', 'average_precision', 'brier', 'f1_at_0_5')


def build_package(directory):
    from memstara.pilot_experiment import digest
    directory = Path(directory)
    rows = json.loads((directory / 'attempts.json').read_text())
    cm_keys = list(confusion_metrics(1, 1, 1, 1)['metrics'])
    columns = ['attempt_id', 'condition', 'model', 'block', 'status', 'collection_error',
               'api_collection_error', 'duration_seconds', 'reserved_usd', 'billed_usd',
               'prompt_tokens', 'completion_tokens', 'total_tokens', *CORE,
               'tn', 'fp', 'fn', 'tp', *['cm_' + k for k in cm_keys]]
    flat, index = [], []
    for row in rows:
        root = directory / 'runs' / row['attempt_id']
        measured_path = root / 'pilot_measurements.json'
        measured = json.loads(measured_path.read_text()) if measured_path.exists() else {}
        cm = measured.get('confusion_matrix', {})
        item = {key: row.get(key) for key in columns}
        item.update(row.get('metrics', {}))
        item.update({key: value for key, value in cm.get('counts', {}).items() if key in columns})
        item.update({'cm_' + k: cm.get('metrics', {}).get(k) for k in cm_keys})
        usage = row.get('usage', {})
        item.update({key: usage.get('tokens', {}).get(key)
                     for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')})
        item['billed_usd'] = usage.get('billed_usd')
        if row.get('started_at') is not None and row.get('ended_at') is not None:
            item['duration_seconds'] = row['ended_at'] - row['started_at']
        flat.append(item)
        artifacts = []
        for name in ('config.json', 'pilot_measurements.json', 'evaluation_full.json',
                     'interpretation.md', 'report.md', 'io/events.jsonl', 'io_audit.json',
                     'pipeline_status.json', 'execution.json', 'request_reservations.jsonl'):
            path = root / name
            if path.is_file():
                artifacts.append({'path': str(path.relative_to(directory)), 'sha256': digest(path)})
        index.append({'attempt_id': row['attempt_id'], 'status': row['status'], 'artifacts': artifacts,
                      'missing_core_metrics': [k for k in CORE if item.get(k) is None],
                      'undefined_confusion_metrics': cm.get('unavailable', {}),
                      'collection_error': row.get('collection_error')})
    with (directory / 'comparison_all_metrics.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(flat)
    atomic_json(directory / 'artifact_index.json', {'scope': 'LOCAL ONLY; contains references to private artifacts',
                                                  'attempts': index})
    headings = ['Attempt', 'Model', 'Status', 'AUROC', 'PR-AUC', 'AP', 'Brier', 'F1', 'Reports', 'Collection']
    table = ['<tr>' + ''.join('<th>' + h + '</th>' for h in headings) + '</tr>']
    for row, item in zip(rows, flat, strict=True):
        links = []
        for name, label in [('interpretation.md', 'Interpretation'), ('report.md', 'Explanation')]:
            path = directory / 'runs' / row['attempt_id'] / name
            if path.exists():
                links.append('<a href="' + escape(str(path.relative_to(directory)), quote=True) + '">' + label + '</a>')
        cells = [escape(str(row[k])) for k in ('attempt_id', 'model', 'status')]
        cells += ['Unknown' if item[k] is None else escape(str(item[k])) for k in CORE]
        cells += [' / '.join(links) or 'Not available', escape(str(row.get('collection_error') or ''))]
        table.append('<tr>' + ''.join('<td>' + c + '</td>' for c in cells) + '</tr>')
    (directory / 'comparison.html').write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Pilot comparison</title>'
        '<style>body{font:16px system-ui;margin:2rem}table{border-collapse:collapse}'
        'td,th{border:1px solid #bbb;padding:.5rem;text-align:left}</style>'
        '<h1>Qwen / Sonnet pilot comparison</h1><p>All assigned attempts are shown. '
        'Missing measurements are unknown, not zero. These are exploratory pipeline outcomes.</p>'
        '<p><a href="comparison_all_metrics.csv">All metrics CSV</a> · '
        '<a href="descriptive_summary.json">Descriptive summary</a> · '
        '<a href="artifact_index.json">Local artifact index</a></p><table>' + ''.join(table) + '</table></html>')
    return {'assigned_attempts': len(rows), 'csv_columns': len(columns),
            'confusion_metric_columns': len(cm_keys),
            'measured_attempts': sum(any(item[k] is not None for k in CORE) for item in flat)}
