# Local dependencies used here include ../src/memstara/env.py and
# ../src/memstara/matcher/service.py.
# SOURCE: SANDBOX-ORIGINAL — replay recorded medication identity regressions.
"""Validate current cohort identity without rebuilding caches or reading patient rows.

Historical membership is reported separately: missing historical columns must not
be invented to satisfy an old acceptance expectation.
"""
import argparse

import json
from pathlib import Path

PROTOCOL = json.loads(Path(__file__).with_suffix(".json").read_text())
QUERIES = tuple(PROTOCOL["queries"])
HISTORICAL_PRESENT = set(PROTOCOL["historical"])


def check_results(matcher, columns, queries=QUERIES):
    """Check exact-name membership separately from cosine candidate retrieval."""
    rows = []
    for query, result in zip(queries, matcher.match_many(queries, feature_type=PROTOCOL["feature_type"]), strict=True):
        name = PROTOCOL["column_prefix"] + query.upper()
        present = name in columns
        catalog_present = any(e.feature_name == name for e in matcher.entries)
        if catalog_present != present:
            raise AssertionError(f"{query}: catalog and dataset header disagree")
        rows.append({"query": query, "present": present,
                     "candidates": [m.feature_name for m in result.matches],
                     "historical_membership_changed": query in QUERIES and present != (query in HISTORICAL_PRESENT)})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-historical-catalog", action="store_true",
                        help="Fail if current membership differs from the original five-query fixture.")
    args = parser.parse_args()
    from memstara.env import load_env
    load_env()
    from memstara.matcher.service import dataset_path, get_matcher, read_columns
    rows = check_results(get_matcher(), read_columns(dataset_path()), (*QUERIES, *PROTOCOL["additional"]))
    for row in rows:
        status = "exact name exists in catalog" if row["present"] else "no exact name in current cohort"
        changed = " (different from historical expectation)" if row["historical_membership_changed"] else ""
        print(f"{row['query']}: {status}{changed}")
    print("PASS: catalog/header membership checks. Cosine candidates are not identity assertions.")
    changed = any(row["historical_membership_changed"] for row in rows)
    if changed:
        print("Historical acceptance differs from current membership; original dataset replay is not claimed.")
        if args.require_historical_catalog:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
