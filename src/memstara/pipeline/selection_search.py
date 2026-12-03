# To trace how this module is used, follow its import in snapshot.py and no_knowledge.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_selection_search.py.
"""CSV-only retrieval receipts and experiment/skill-scoped combination selection.

No patient values, outcomes or previous model scores are read. The database lock
is held through task insertion so concurrent submissions cannot accept the same
combination. Resume of an existing task happens before this check.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

VERSION = "cosine_ranked_unique_combinations_v1"


def enabled(plan):
    return (plan or {}).get("selection_search_policy") == VERSION


def frozen_policy(previous):
    return VERSION if previous is None else previous.get("selection_search_policy")


def directory(config):
    if not config:
        raise ValueError("Selection search requires an execution configuration")
    return Path(config).resolve().parent / "selection_search"


def save(config, category, value):
    from memstara.pipeline.evidence_review import save as write
    identifier = uuid4().hex
    write(directory(config) / category / f"{identifier}.json", value)
    return identifier


def record_retrieval(config, plan, rows, offset, total, dataset_sha256, comparison=None):
    """Persist exactly returned CSV candidates before the tool responds."""
    if not enabled(plan):
        return rows
    record = {"version": VERSION, "run_tag": plan["run_tag"], "at": datetime.now(timezone.utc).isoformat(),
              "dataset_sha256": dataset_sha256, "offset": offset, "total_candidates": total,
              "ranking_policy": "cosine_only_no_floor_v1", "results": rows}
    if comparison is not None:
        record["similarity_comparison"] = comparison
    identifier = save(config, "retrievals", record)
    return [{**row, "retrieval_id": identifier} for row in rows]


# For a worked input to verified_mapping(), see
# test_pages_include_low_and_negative_scores_with_durable_receipts in
# ../../../tests/test_selection_search.py.
def verified_mapping(config, plan, mappings):
    """Copy scores/ranks from receipts, never trust model-authored numbers."""
    result, cache = [], {}
    for mapping in mappings or []:
        identifier = mapping.get("retrieval_id", "")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("Every feature_mapping needs a retrieval_id returned by the CSV matcher")
        if identifier not in cache:
            root = directory(config) / "retrievals"
            path = root / f"{identifier}.json"
            if root.is_symlink() or path.is_symlink():
                raise ValueError("Retrieval receipt symlinks are not allowed")
            record = json.loads(path.read_text())
            if (record.get("run_tag") != plan.get("run_tag") or record.get("version") != VERSION
                    or record.get("dataset_sha256") != plan.get("dataset_sha256")):
                raise ValueError("Retrieval receipt does not belong to this run and dataset")
            cache[identifier] = record
        query = mapping.get("matcher_query")
        hits = [candidate for row in cache[identifier]["results"] if row["concept"] == query
                for candidate in row["candidates"] if candidate["feature_name"] == mapping["column"]]
        if len(hits) != 1:
            raise ValueError("Selected column and matcher_query must occur in the referenced retrieval")
        comparison = cache[identifier].get("similarity_comparison")
        recorded_comparison = None
        if isinstance(comparison, dict):
            recorded_comparison = {k: v for k, v in comparison.items() if k != "feature_representations"}
            recorded_comparison.update(query_text=query, feature_name=mapping["column"],
                feature_representation=comparison.get("feature_representations", {}).get(mapping["column"]),
                dataset_sha256=cache[identifier].get("dataset_sha256"))
        result.append({"concept": mapping["concept"], "column": mapping["column"],
                       "matcher_query": query, "retrieval_id": identifier,
                       "similarity_score": hits[0]["similarity_score"], "rank": hits[0]["rank"],
                       "rationale": mapping["rationale"],
                       "similarity_comparison": recorded_comparison,
                       "similarity_comparison_status": "recorded" if recorded_comparison else "not_recorded"})
    return result


def scope(plan, trial):
    from memstara.combinations import task_books
    from memstara.pipeline.feature_selection import context
    if not enabled(plan):
        return None
    from memstara.pipeline.hybrid import selected as hybrid_selected
    if hybrid_selected(plan, trial):
        return None  # Its separately frozen baseline/augmentation contract is unchanged.
    selection = context(plan, trial)
    if selection and selection["mode"] != "guided":
        return None  # Preserve deliberate all-feature and random controls.
    experiment = plan.get("pipeline_id") or plan.get("retry_selection", {}).get("source_run_tag") or plan["run_tag"]
    value = {"experiment_id": experiment, "dataset_sha256": plan["dataset_sha256"],
             "target": plan["y_column"], "hypothesis_skills": sorted(task_books(plan, trial).get("hypothesis", []))}
    value["scope_key"] = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    return value


def signature(columns):
    return hashlib.sha256(json.dumps(sorted(set(columns)), ensure_ascii=False).encode()).hexdigest()


# For a worked input to prepare(), see
# test_duplicate_returns_bounded_feedback_then_alternative_is_accepted in
# ../../../tests/test_selection_search.py.
async def prepare(conn, plan, trial, columns, mappings, question_id):
    selected_scope = scope(plan, trial)
    if selected_scope is None:
        return None, None
    config = os.environ.get("MEMSTARA_RUN_CONFIG", "")
    verified = verified_mapping(config, plan, mappings)
    if set(columns) != {item["column"] for item in verified}:
        raise ValueError("Every selected column must have a recorded matcher candidate")
    record = {"version": VERSION, **selected_scope, "run_tag": plan["run_tag"], "trial": trial,
              "question_id": question_id, "signature": signature(columns), "columns": list(columns),
              "mappings": verified, "at": datetime.now(timezone.utc).isoformat()}
    await conn.execute("SET LOCAL lock_timeout = '3s'")
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                       "memstara:selection:" + selected_scope["scope_key"])
    duplicate = await conn.fetchrow(
        "SELECT task_id, run_tag, trial FROM memstara_blackboard WHERE "
        "(evaluation->'selection_search'->>'scope_key'=$1 "
        "AND evaluation->'selection_search'->>'signature'=$2) OR "
        "(NOT (evaluation ? 'selection_search') "
        "AND (evaluation->'feature_selection'->>'pipeline_id'=$3 OR run_tag=$3) "
        "AND evaluation->'feature_selection'->>'dataset_sha256'=$4 AND y_column=$5 "
        "AND evaluation->'skills'->'hypothesis'=$6::jsonb "
        "AND columns @> $7::jsonb AND columns <@ $7::jsonb) "
        "ORDER BY task_id LIMIT 1",
        selected_scope["scope_key"], record["signature"], selected_scope["experiment_id"],
        selected_scope["dataset_sha256"], selected_scope["target"],
        json.dumps(selected_scope["hypothesis_skills"]), json.dumps(sorted(set(columns))),
    )
    if duplicate:
        event = {**record, "decision": "request_lower_ranked_alternative", "duplicate_of": dict(duplicate)}
        event_id = save(config, "attempts", event)
        return None, {"error": "This predictor combination is already used in this experiment and hypothesis skill",
                      "code": "duplicate_predictor_combination", "event_id": event_id,
                      "duplicate_of": dict(duplicate)}
    record["decision"] = "accept_unique_combination"
    record["attempt_id"] = save(config, "attempts", record)
    # A written attempt is not a committed task: acceptance is authoritative only
    # when this record appears in the committed task evaluation.
    return record, None
