# To trace how this module is used, follow its import in hypothesis_exploration.py and
# final_feature_selection.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_source_extraction.py and
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
"""Controller-owned matching and atomic handoff for one hypothesis exploration."""

from memstara.pipeline.experiment_policy import final_selection_record

import asyncio
import json
import random
from itertools import islice

import asyncpg

from memstara.combinations import task_books
from memstara.seed_schedule import task_seed
from memstara.pipeline.experiment_policy import MATCH_COSINE_MINIMUM, MAX_MATCHES_PER_CONCEPT
from memstara.pipeline.hypothesis_storage import complete_matches


def accepted_scores(matcher, concept, allowed, *, limit=MAX_MATCHES_PER_CONCEPT):
    (result,) = matcher.match_many([concept], top_k=max(1, len(matcher.entries)))
    # VerifiedMatcher ranks by descending raw cosine, then ascending feature name.
    eligible = (m for m in result.matches if m.feature_name in allowed and m.similarity >= MATCH_COSINE_MINIMUM)
    return {m.feature_name: m.similarity for m in islice(eligible, limit)}


def score_concept(concept, allowed, *, limit=MAX_MATCHES_PER_CONCEPT):
    from memstara.matcher.service import get_matcher

    return accepted_scores(get_matcher(), concept, allowed, limit=limit)


# When tracing stored results from record_error(), check memstara_hypothesis_concepts,
# memstara_hypothesis_explorations.
async def record_error(conn, exploration, concept, attempts, reason, terminal):
    async with conn.transaction():
        await conn.execute(
            """UPDATE memstara_hypothesis_concepts SET last_error=$2, status=$3
                              WHERE concept_id=$1""",
            concept,
            reason,
            "technical_error" if terminal else "pending",
        )
        await conn.execute(
            """UPDATE memstara_hypothesis_explorations
            SET technical_error=$2, error_history=error_history || $3::jsonb WHERE exploration_id=$1""",
            exploration,
            reason,
            json.dumps([{"concept_id": concept, "attempt": attempts, "error": reason}]),
        )


# The discovery loop passes its exploration ID here after it exits. Fetch only concepts whose
# matching work has not already completed.
# For a worked input to process_pending(), see
# test_same_label_two_origins_scored_once_both_receive_matches in
# ../../../tests/test_source_extraction.py.
async def process_pending(conn, exploration, allowed, *, score=score_concept, resume=False):
    """Reserve attempts before computing. The caller holds the exploration session lock."""
    concepts = await conn.fetch(
        """SELECT concept_id, concept_name, attempts, status FROM memstara_hypothesis_concepts
           WHERE exploration_id=$1 AND status <> 'completed'
           ORDER BY concept_id""",
        exploration,
    )
    score_cache = {}
    for concept in concepts:
        cid = concept["concept_id"]
        if concept["status"] == "technical_error" and not resume:
            return False
        # A deliberate resume after terminal failure opens a new recovery budget.
        attempts = concept["attempts"] if concept["status"] != "technical_error" else 0
        while attempts < 3:
            attempts += 1
            await conn.execute(
                """UPDATE memstara_hypothesis_concepts SET attempts=$2, status='pending'
                                  WHERE concept_id=$1""",
                cid,
                attempts,
            )
            try:
                name = concept["concept_name"]
                # Reuse a score calculation for identical concept names in this pass. Still
                # persist each result under its own concept ID.
                if name not in score_cache:
                    score_cache[name] = await asyncio.to_thread(score, name, allowed)
                scores = score_cache[name]
                # scores maps candidate column names to cosine scores for this one concept.
                # hypothesis_storage.complete_matches() saves those pairs under cid. After all
                # pending concepts finish, explore() continues in final_feature_selection.py.
                await complete_matches(conn, exploration, cid, scores)
                break
            except Exception as exc:
                if conn.is_closed():
                    raise
                transient = isinstance(
                    exc,
                    (
                        TimeoutError,
                        ConnectionError,
                        asyncpg.PostgresConnectionError,
                        asyncpg.SerializationError,
                        asyncpg.DeadlockDetectedError,
                    ),
                )
                terminal = attempts == 3 or not transient
                await record_error(conn, exploration, cid, attempts, str(exc), terminal)
                if terminal:
                    return False
        else:
            await record_error(conn, exploration, cid, attempts, "Interrupted final matching attempt", True)
            return False
    return True


def select_matched_columns(names, plan, trial):
    """Sample only after unioning accepted matches, retaining dataset column order."""
    columns = [f["column"] for f in plan["feature_context"]["features"] if f["column"] in names]
    if len(columns) != len(names) or set(columns) != names or plan["y_column"] in names:
        raise ValueError("Matches differ from the frozen predictor scope")
    limit = plan["hypothesis_policy"].get("uniform_subset_on_overflow")
    if limit is None or len(columns) <= limit:
        return columns, None
    base_seed = task_seed(plan, trial)
    if base_seed is None:
        base_seed = plan["evaluation"]["seed"]
    seed = f"matched_features_v1:{base_seed}:{trial}"
    rng = random.Random(seed)
    count = rng.randint(1, limit)
    indices = sorted(rng.sample(range(len(columns)), count))
    return [columns[i] for i in indices], {
        "seed": seed, "candidate_count": len(columns), "selected_count": count,
    }


def validate_selected_columns(decision, names, plan):
    columns = decision.get("columns")
    if not isinstance(columns, list):
        raise ValueError(f"Final selection columns must be an array, received {type(columns).__name__}")
    seen = set()
    for index, name in enumerate(columns):
        if not isinstance(name, str):
            raise ValueError(f"columns[{index}] must be a feature name, received {type(name).__name__}")
        if name == plan["y_column"]:
            raise ValueError(f"columns[{index}] contains the prediction target {name!r}")
        if name not in names:
            raise ValueError(f"columns[{index}] = {name!r} is outside the {len(names)} supplied candidates")
        if name in seen:
            raise ValueError(f"columns[{index}] repeats feature {name!r}")
        seen.add(name)
    return columns


# This is where the hypothesis result becomes a data-agent task. The exploration stores the task
# ID so a retry can find the existing handoff.
# When tracing stored results from handoff(), check memstara_blackboard,
# memstara_hypothesis_explorations.
# For a worked input to handoff(), see test_matched_feature_sampling_at_handoff in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
async def handoff(conn, exploration, plan, trial):
    # Changes to memstara_blackboard and memstara_hypothesis_explorations within this block commit
    # together. An exception leaving the block rolls them back.
    async with conn.transaction():
        run = await conn.fetchrow(
            """SELECT * FROM memstara_hypothesis_explorations
            WHERE exploration_id=$1 AND run_tag=$2 FOR UPDATE""",
            exploration,
            plan["run_tag"],
        )
        if not run or not run["exploration_finished"]:
            raise ValueError("Exploration must finish before handoff")
        if run["data_task_id"]:
            return run["data_task_id"]
        if await conn.fetchval(
            """SELECT EXISTS(SELECT FROM memstara_hypothesis_concepts
            WHERE exploration_id=$1 AND status <> 'completed')""",
            exploration,
        ):
            raise ValueError("Exploration has unfinished matching")
        rows = await conn.fetch(
            """SELECT c.question_id,c.concept_id,c.concept_name,c.rationale,c.okf_evidence,
                m.feature_name,m.cosine_similarity FROM memstara_hypothesis_concepts c
                JOIN memstara_hypothesis_feature_matches m USING(concept_id)
                WHERE c.exploration_id=$1 AND m.cosine_similarity >= $2 ORDER BY c.concept_id,m.feature_name""",
            exploration, MATCH_COSINE_MINIMUM,
        )
        if not rows:
            await conn.execute(
                """UPDATE memstara_hypothesis_explorations SET stop_reason=CASE
                    WHEN EXISTS (SELECT FROM memstara_hypothesis_concepts WHERE exploration_id=$1) THEN 'no_features'
                    WHEN stop_reason IN ('insufficient_evidence','turn_limit_without_proposal','ended_without_proposal')
                        THEN stop_reason
                    ELSE 'ended_without_proposal' END,
                technical_error='' WHERE exploration_id=$1""",
                exploration,
            )
            return None
        names = {row["feature_name"] for row in rows}
        draw = None
        decision = None
        if final_selection_record(plan["hypothesis_policy"]):
            if run["final_feature_selection"] is None:
                raise ValueError("Missing final hypothesis agent selection")
            decision = json.loads(run["final_feature_selection"])
            columns = validate_selected_columns(decision, names, plan)
            if not columns:
                await conn.execute(
                    "UPDATE memstara_hypothesis_explorations SET stop_reason='no_features_selected', "
                    "technical_error='' WHERE exploration_id=$1", exploration,
                )
                return None
        else:
            columns, draw = select_matched_columns(names, plan, trial)
        selected = set(columns)
        mappings = []
        sources = set()
        for row in rows:
            if row["feature_name"] not in selected:
                continue
            origin = json.loads(row["okf_evidence"])
            if not plan.get("no_knowledge_condition"):
                for cited in (origin, *origin.get("additional_sources", [])):
                    sources.add(cited["source_id"])
                    sources.update(path["source_id"] for path in cited.get("path_citations", []))
            mappings.append(
                dict(
                    concept=row["concept_name"],
                    column=row["feature_name"],
                    similarity_score=row["cosine_similarity"],
                    rationale=row["rationale"],
                    question_id=row["question_id"],
                    concept_id=row["concept_id"],
                    source_id=origin.get("source_id", ""),
                    evidence_quote=origin.get("evidence_quote", ""),
                    concept_origin=origin,
                )
            )
        evaluation = dict(
            plan=plan["evaluation"],
            config_hash=plan.get("config_hash"),
            skills=task_books(plan, trial),
            hypothesis_policy={**plan["hypothesis_policy"], "minimum_cosine_similarity": MATCH_COSINE_MINIMUM},
            exploration_id=exploration,
            feature_mapping=mappings,
            origin_wave=trial // plan["trials"],
            replicate=run["replicate"],
        )
        from memstara.pipeline.feature_selection import validate

        if decision is not None:
            evaluation["final_feature_selection"] = {"candidate_count": len(names), "selected_count": len(columns)}
        if draw is not None:
            evaluation["matched_feature_draw"] = draw
        if selection := validate(columns, plan, trial):
            evaluation["feature_selection"] = selection
        # The Data task carries the unique selected columns and their individual concept links
        # in evaluation["feature_mapping"]. Its task ID travels back to board.run() via explore_wave().
        target = plan["y_column"]
        task = await conn.fetchval(
            """INSERT INTO memstara_blackboard
            (run_tag,trial,status,task_type,perspective,hypothesis,columns,y_column,okf_concept_ids,evaluation,hypothesis_id)
            VALUES ($1,$2,'ready','data',$3,$4,$5,$6,$7,$8,'hypothesis') RETURNING task_id""",
            plan["run_tag"],
            trial,
            plan.get("question") or target,
            f"Evaluate whether the matched predictors in this replicate predict {target}.",
            json.dumps(columns),
            target,
            json.dumps(sorted(sources)),
            json.dumps(evaluation),
        )
        await conn.execute(
            """UPDATE memstara_hypothesis_explorations SET data_task_id=$2, technical_error=''
                              WHERE exploration_id=$1""",
            exploration,
            task,
        )
        return task


# For a worked input to verify_task(), see test_final_selection_controls_data_handoff in
# ../../../tests/integration/test_hypothesis_exploration_postgres.py.
async def verify_task(conn, task, evaluation, plan, source_task):
    row = await conn.fetchrow(
        """SELECT run_tag, replicate, pipeline_number, final_feature_selection FROM memstara_hypothesis_explorations
        WHERE exploration_id=$1 AND data_task_id=$2 AND exploration_finished""",
        evaluation["exploration_id"],
        source_task,
    )
    if not row or row["run_tag"] != plan["run_tag"] or task["y_column"] != plan["y_column"]:
        raise ValueError("Task does not belong to the frozen matcher exploration")
    matches = await conn.fetch(
        """SELECT DISTINCT feature_name FROM memstara_hypothesis_feature_matches
        JOIN memstara_hypothesis_concepts USING(concept_id) WHERE exploration_id=$1 AND cosine_similarity >= $2""",
        evaluation["exploration_id"], MATCH_COSINE_MINIMUM,
    )
    names = {r["feature_name"] for r in matches}
    draw = None
    if final_selection_record(plan["hypothesis_policy"]):
        if row["final_feature_selection"] is None:
            raise ValueError("Missing final hypothesis agent selection")
        expected = validate_selected_columns(json.loads(row["final_feature_selection"]), names, plan)
    else:
        expected, draw = select_matched_columns(names, plan, task["trial"])
    if evaluation.get("matched_feature_draw") != draw:
        raise ValueError("Task sampling record differs from the frozen matcher draw")
    columns = task["columns"]
    if not names or (json.loads(columns) if isinstance(columns, str) else columns) != expected:
        raise ValueError("Task predictors differ from the completed matcher results")
