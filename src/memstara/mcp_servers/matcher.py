#!/usr/bin/env python3
# For concrete inputs and expected outcomes, see ../../../tests/test_selection_search.py and
# ../../../tests/test_cosine_only_matcher.py.
# Local dependencies used here include debug_hook.py and ../evaluation.py.
# SOURCE: SANDBOX-ORIGINAL — not copied from afc-forge. afc-forge exposes the
#   matcher through its own CLI, not through MCP, so it has no counterpart to
#   this file. The matcher itself lives in memstara/matcher/ and IS a copy — see the
#   SOURCE banner at the top of each file there.
"""Semantic matcher MCP server — clinical concept names -> exact cohort columns.

Core launches this file as a stdio child process. The hypothesis agent calls
`match_concepts` (or `match_concept`) to turn the concepts it named into the
column names this cohort actually has.

    MEMSTARA_DATASET_PATH     the cohort CSV (its header is the catalog's source)
    MEMSTARA_OUTCOME_COLUMN   the label, excluded from the catalog and re-checked here
    MEMSTARA_OUTPUT_DIR       where the cache lives

WHAT THESE TOOLS RETURN
-----------------------
A GROUP, not an answer. The matcher's ranking is cosine over clinical text, and on
this cohort rank 1 is frequently a false friend: "hypertension" ranks
`DX__I11.0__Hypertensive heart disease` above `DX__I10__Essential hypertension`.
Neither the threshold nor the rank separates them, so the tool shows the group and
the agent judges it. See §6.7.1.

Structure only — feature_name, feature_type, similarity_score. Never a prevalence,
a coverage percentage, or any other statistic computed from patient rows: the
matcher is the one component that sees the whole column list and it must not be
the one that leaks what is in them.
"""

from __future__ import annotations

import json
import os

from mcp.server.fastmcp import FastMCP

from memstara.mcp_servers.debug_hook import quiet_child, wait_for_debugger

quiet_child()
wait_for_debugger("semantic-matcher")

mcp = FastMCP("semantic-matcher")


@mcp.tool()
def describe_matcher() -> str:
    """Report what the matcher is holding: entry counts, the floor, the artifacts.

    Operational tool — not exposed to the agents. Use it to confirm the cache was
    built against the cohort you think it was.
    """
    from memstara.matcher import config
    from memstara.matcher.embedder import embeddings_path
    from memstara.matcher.service import current_fingerprint, get_matcher, valid_feature_types

    try:
        matcher = get_matcher()
    except Exception as exc:  # a stale or missing cache is the expected failure
        return json.dumps(
            {
                "status": "not_ready",
                "reason": str(exc),
                "fix": "conda run -n memstara python scripts/build_matcher_cache.py",
            },
            ensure_ascii=False,
            indent=2,
        )

    by_type: dict[str, int] = {}
    for e in matcher.entries:
        by_type[e.feature_type] = by_type.get(e.feature_type, 0) + 1
    fingerprint = current_fingerprint()
    return json.dumps(
        {
            "status": "ready",
            "ranking_policy": "cosine_only_no_floor_v1",
            "feature_type_filtering": False,
            "total_columns": len(matcher.entries),
            "by_type": by_type,
            "valid_feature_types": list(valid_feature_types()),
            "sim_threshold": None,
            "top_k": matcher.config.matcher.top_k,
            "embedding_model": f"{matcher.config.embedding.model}@{matcher.config.embedding.revision}",
            "catalog_path": str(config.CATALOG_JSON),
            "embedding_path": str(embeddings_path(config.CATALOG_JSON)),
            "catalog_version": {
                "schema": fingerprint["schema_version"],
                "builder": fingerprint["builder_version"],
                "cohort_file": fingerprint["cohort_file"],
                "columns_sha1": fingerprint["columns_sha1"],
            },
            "outcome_excluded": fingerprint["outcome_col"],
        },
        ensure_ascii=False,
        indent=2,
    )


def _retrieve(concepts, top_k, offset):
    from memstara.matcher.service import get_matcher
    from memstara.evaluation import active_plan
    from memstara.pipeline.selection_search import record_retrieval
    if (not isinstance(concepts, list) or not 1 <= len(concepts) <= 40
            or any(not isinstance(c, str) or not c.strip() or len(c) > 1000 for c in concepts)):
        raise ValueError("Supply 1–40 nonempty concepts, at most 1000 characters each")
    matcher = get_matcher()
    size = matcher.config.matcher.top_k if top_k is None else top_k
    if type(size) is not int or not 1 <= size <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("Use top_k 1–100 and a nonnegative offset")
    total = len(matcher.entries)
    results = matcher.match_many(concepts, top_k=min(offset + size, total) or 1)
    rows = []
    for result in results:
        row = result.to_dict()
        row["candidates"] = [{**candidate, "rank": offset + i + 1}
                             for i, candidate in enumerate(row["candidates"][offset:offset + size])]
        row.update(offset=offset, total_candidates=total,
                   next_offset=offset + size if offset + size < total else None,
                   ranking_policy="cosine_only_no_floor_v1")
        rows.append(row)
    # Keep CSV responses inline even for the isolated No Knowledge agent, which
    # cannot use the generic shared-context reader. Shorten pages, never discard
    # candidates by score: next_offset still exposes every remaining candidate.
    while len(json.dumps(rows, ensure_ascii=False)) > 10000:
        largest = max(rows, key=lambda row: len(row["candidates"]))
        if len(largest["candidates"]) <= 1:
            raise ValueError("Concept batch is too large for an inline CSV response; use fewer or shorter queries")
        largest["candidates"].pop()
        largest["next_offset"] = offset + len(largest["candidates"])
    plan = active_plan() or {}
    # Receipt-only metadata: do not expand the agent's tool response or alter ranking.
    selected_names = {candidate["feature_name"] for row in rows for candidate in row["candidates"]}
    comparison = {
        "version": "concept_feature_cosine_v1",
        "metric": "cosine_similarity",
        "left_operand": "embedding of the exact matcher concept query",
        "right_operand": "embedding of the CSV catalog entry match_text",
        "normalization": "L2-normalized vectors; dot product",
        "feature_representations": {entry.feature_name: entry.match_text for entry in matcher.entries
                                    if entry.feature_name in selected_names},
        "configured_embedding_model": matcher.config.embedding.model,
        "configured_embedding_revision": matcher.config.embedding.revision,
        "score_range": [-1, 1],
        "selection_score_floor": None,
        "warning_threshold": 0.8,
        "meaning": "Text-embedding proximity, not prediction performance or clinical validity",
    }
    return record_retrieval(os.environ.get("MEMSTARA_RUN_CONFIG", ""), plan, rows, offset, total,
                            plan.get("dataset_sha256"), comparison=comparison)


# For a worked input to match_concepts(), see test_both_tool_surfaces_ignore_legacy_filters in
# ../../../tests/test_cosine_only_matcher.py.
@mcp.tool()
def match_concepts(
    concepts: list[str],
    top_k: int | None = None,
    threshold: float | None = None,
    feature_type: str | None = None,
    offset: int = 0,
) -> str:
    """Find CSV candidates for each concept by cosine similarity, with no cutoff.

    This tool reads CSV catalog metadata only, never OKF or patient values. It is
    available in both OKF-based and No Knowledge hypothesis-mapping conditions.
    No code/name bonuses, medication identity filters or categorical expansion.
    Scores are similarity, not verified meaning or biomedical evidence.

    Args:
        concepts: 1–40 concepts; batch them in one encoder pass.
        top_k: Maximum page size, 1–100 (default configured 8). Long responses
            shorten pages automatically; follow each returned next_offset.
        offset: Zero-based offset; use returned next_offset for lower-ranked candidates.
        threshold: Deprecated; ignored. No score threshold excludes a candidate.
        feature_type: Deprecated; ignored. All eligible catalog types are searched.

    Returns:
        results with concept, candidates (feature_name, feature_type,
        similarity_score, absolute rank), next_offset and retrieval_id for new
        executions. Copy retrieval_id and the exact concept used for this search
        as matcher_query into each selected feature_mapping. Preserve the assigned
        question concept separately. Candidates are not automatic final selections.
    """
    try:
        return json.dumps({"results": _retrieve(concepts, top_k, offset)}, ensure_ascii=False)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})


@mcp.tool()
def match_concept(
    concept: str,
    top_k: int | None = None,
    threshold: float | None = None,
    feature_type: str | None = None,
    offset: int = 0,
) -> str:
    """Search one CSV concept. Same no-cutoff ranking and pagination as match_concepts.

    Copy retrieval_id and matcher_query into the final mapping. Use next_offset
    to inspect lower-ranked alternatives. No OKF or patient rows are accessed.
    Legacy threshold and feature_type are ignored.
    """
    try:
        return json.dumps(_retrieve([concept], top_k, offset)[0], ensure_ascii=False)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})


if __name__ == "__main__":
    mcp.run()
