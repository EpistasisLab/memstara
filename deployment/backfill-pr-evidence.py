# Local dependencies used here include ../src/memstara/precision_recall_evidence.py.
"""Idempotent permanent PR evidence migration, with an optional completion watcher."""
import argparse
import json
import os
from pathlib import Path
import time
from collections import Counter

from memstara.precision_recall_evidence import backfill_bundle, write


def bundles(root):
    for directory, children, files in os.walk(root):
        children[:] = [name for name in children if name not in {
            'huggingface','cache','precision-recall','.git','node_modules','private-model-connections'}]
        path = Path(directory)
        if path.parent.name == 'reproducibility':
            children[:] = []
            if 'manifest.json' in files and 'result.json' in files:
                yield path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path('/app/outputs'))
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--interval', type=float, default=60)
    args = parser.parse_args()
    while True:
        counts = Counter()
        errors = []
        for directory in bundles(args.root):
            counts['bundles_found'] += 1
            try:
                paths = backfill_bundle(directory, args.root)
                counts['fits_persisted'] += len(paths)
                counts['bundles_completed'] += 1
            except Exception as exc:
                counts['bundles_unavailable'] += 1
                errors.append({'bundle':str(directory.relative_to(args.root)), 'error_type':type(exc).__name__,
                               'reason':str(exc) if isinstance(exc, ValueError) else 'Required evidence could not be read'})
        status = {'version':1, 'updated_at':time.time(), 'counts':dict(counts),'errors':errors}
        write(args.root / 'precision-recall' / 'backfill-status.json', status)
        print(json.dumps({'counts':dict(counts), 'updated_at':status['updated_at']}), flush=True)
        if not args.watch:
            break
        time.sleep(args.interval)


if __name__ == '__main__':
    main()
