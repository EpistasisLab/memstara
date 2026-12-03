#!/usr/bin/env bash
# Consult the individual assertions invoked below to trace a provenance failure to retrieval,
# citation or storage.
# Run the clinical-source provenance matrix with a disposable, local-only PostgreSQL server.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
export MEMSTARA_TEST_PREDICTION_OKF="${MEMSTARA_TEST_PREDICTION_OKF:-$PWD/outputs/research_inputs/prepared/1dc1aa85227f7f30433c0301baae583c955519898e5c26513217588d8eab1e15/okf}"
if [[ ! -d "$MEMSTARA_TEST_PREDICTION_OKF" ]]; then
    echo "Set MEMSTARA_TEST_PREDICTION_OKF to the HIV combined OKF directory." >&2
    exit 1
fi
python_bin="${MEMSTARA_TEST_PYTHON:-$PWD/.private-tmp/memstara-v015-venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
pgbin=$(pg_config --bindir)
work=$(mktemp -d /tmp/memstara-okf-test.XXXXXXXX)
trap 'if [[ -f "$work/db/postmaster.pid" ]]; then "$pgbin/pg_ctl" -D "$work/db" -m fast -w stop; fi; rm -rf -- "$work"' EXIT
"$pgbin/initdb" -D "$work/db" --encoding=UTF8 -A trust --no-locale > "$work/init.log"
"$pgbin/pg_ctl" -D "$work/db" -l "$work/server.log" -o "-k $work -c listen_addresses='' -p 55472" -w start
"$pgbin/createdb" -h "$work" -p 55472 memstara_test
export MEMSTARA_TEST_DATABASE_URL="postgresql:///memstara_test?host=$work&port=55472"
export MEMSTARA_TEST_PROVENANCE_REPORT_DIR="$work/cases"
mkdir "$work/cases"
PYTHONPATH=src "$python_bin" -m pytest -v --tb=short --run-integration -p no:cacheprovider tests/integration/test_okf_provenance_matrix.py
"$python_bin" - "$work/cases" "${1:-}" <<'PY'
import csv
import sys
import tempfile
from pathlib import Path

rows = []
for case in sorted(Path(sys.argv[1]).glob("*.csv")):
    with case.open(newline="") as stream:
        rows.extend(csv.DictReader(stream))
if not rows:
    raise SystemExit("No provenance cases executed")
if sys.argv[2]:
    output = open(sys.argv[2], "x", newline="", encoding="utf-8")
else:
    output = tempfile.NamedTemporaryFile(prefix="okf-provenance-", suffix=".csv", delete=False,
                                         mode="w", newline="", encoding="utf-8")
with output:
    writer = csv.DictWriter(output, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
print("Result CSV:", Path(output.name).resolve())
PY
