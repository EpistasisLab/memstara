# To trace how this module is used, follow its import in concept_feature_matching.py and
# hypothesis_exploration.py.
# For concrete inputs and expected outcomes, see
# ../../../tests/integration/test_hypothesis_exploration_postgres.py and
# ../../../tests/integration/test_hypothesis_storage_postgres.py.
"""Durable replicate, concept and accepted feature identities for hypothesis exploration."""

import hashlib
import json

from memstara.combinations import loop_flavors
from memstara.experiment_registry import identity


async def open_exploration(conn, run_tag, run_dir, schedule, loop):
    experiment, combination, _ = identity({"run_tag": run_tag}, run_dir)
    position = loop_flavors(schedule, loop) if schedule else {"combination": 1, "repetition": loop}
    return await conn.fetchval(
        """INSERT INTO memstara_hypothesis_explorations
               (experiment_id, combination_id, run_tag, pipeline_number, replicate)
           VALUES ($1, $2, $3, $4, $5)
           ON CONFLICT (experiment_id, combination_id, run_tag, pipeline_number, replicate)
           DO UPDATE SET run_tag = EXCLUDED.run_tag
           RETURNING exploration_id""",
        experiment, combination, run_tag, position["combination"], position["repetition"],
    )


async def register_concept(conn, exploration_id, question_id, position, name, rationale, evidence, citations=None):
    """May share the caller's question-registration transaction. Replays preserve evidence."""
    concept_id = await conn.fetchval(
        """INSERT INTO memstara_hypothesis_concepts AS c
               (exploration_id, question_id, concept_position, concept_name, rationale, concept_evidence, source_citations)
           VALUES ($1, $2, $3, $4, $5, $6, $7)
           ON CONFLICT (exploration_id, question_id, concept_position)
           DO UPDATE SET source_citations = COALESCE(c.source_citations, EXCLUDED.source_citations)
           WHERE (c.concept_name, c.rationale, c.concept_evidence)
               = (EXCLUDED.concept_name, EXCLUDED.rationale, EXCLUDED.concept_evidence)
             AND (c.source_citations IS NULL OR EXCLUDED.source_citations IS NULL
                  OR c.source_citations = EXCLUDED.source_citations)
           RETURNING concept_id""",
        exploration_id, question_id, position, name, rationale, json.dumps(evidence, allow_nan=False),
        json.dumps(citations, allow_nan=False) if citations is not None else None,
    )
    # A conflicting replay may share the registration key but disagree on the underlying evidence.
    # Do not treat that as an accepted repeat.
    if concept_id is None:
        raise ValueError("Concept replay conflicts with the registered evidence")
    return concept_id


# Store each association against its concept ID. Two concepts may therefore point to the same
# predictor even though final selection lists that predictor once.
# When tracing stored results from complete_matches(), check memstara_hypothesis_feature_matches,
# memstara_hypothesis_concepts.
# For a worked input to complete_matches(), see test_resume_and_replicate_isolation in
# ../../../tests/integration/test_hypothesis_storage_postgres.py.
async def complete_matches(conn, exploration_id, concept_id, scores):
    """Atomically record the first completed result, including an empty result."""
    # Changes to memstara_hypothesis_feature_matches and memstara_hypothesis_concepts within this
    # block commit together. An exception leaving the block rolls them back.
    async with conn.transaction():
        status = await conn.fetchval(
            """SELECT status FROM memstara_hypothesis_concepts
               WHERE exploration_id = $1 AND concept_id = $2 FOR UPDATE""",
            exploration_id, concept_id,
        )
        if status is None:
            raise ValueError("Concept does not belong to this exploration")
        if status == "completed":
            return
        await conn.executemany(
            """INSERT INTO memstara_hypothesis_feature_matches
                   (concept_id, feature_name, cosine_similarity) VALUES ($1, $2, $3)""",
            [(concept_id, name, score) for name, score in scores.items()],
        )
        await conn.execute(
            """UPDATE memstara_hypothesis_concepts SET status = 'completed', last_error = ''
               WHERE concept_id = $1""",
            concept_id,
        )


async def register_proposals(conn, plan, wave, writer, proposals):
    """Return durable IDs in submission order, without reading any feature matches."""
    from memstara.pipeline.question_contract import make_contract, question_text
    from memstara.knowledge_sources.exploration_sources import provider_for

    accepted = []
    rejected = []
    # Changes to memstara_questions within this block commit together. An exception leaving the
    # block rolls them back.
    async with conn.transaction():
        run = await conn.fetchrow(
            """SELECT exploration_id, pipeline_number, replicate, resume_state FROM memstara_hypothesis_explorations
               WHERE run_tag = $1 AND registration_writer::text = $2
                 AND NOT exploration_finished FOR UPDATE""",
            plan["run_tag"], writer,
        )
        if run is None:
            raise ValueError("No open exploration assigned to this writer")
        schedule = plan.get("combination_plan")
        if schedule:
            position = loop_flavors(schedule, wave + 1)
            belongs = (run["pipeline_number"], run["replicate"]) == (position["combination"], position["repetition"])
        else:
            belongs = (run["replicate"] - 1) // plan["trials"] == wave
        if not belongs:
            raise ValueError("Proposal wave differs from the assigned exploration")
        provider = provider_for(plan)
        plan = provider.registration_context(plan, run["resume_state"])
        for index, item in enumerate(proposals):
            try:
                if not isinstance(item, dict):
                    raise ValueError("Each proposal must be an object")
                item = {**item, "origin_wave": wave}
                contract = make_contract(item, plan)
                tags, origins, evidence_key = provider.registration(item, contract, plan)
                records = []
                for origin in origins:
                    citations = list(provider.feature_evidence(origin, {}))
                    for citation in citations:
                        if not all(isinstance(citation.get(k), str) and citation[k].strip()
                                   for k in ("source_id", "evidence_quote")):
                            raise ValueError("Each citation requires a source and a quotation")
                    records.append((origin, citations))
            except ValueError as exc:
                rejected.append({"proposal_index": index, "reason": str(exc)})
                continue
            text = question_text(contract)
            digest = hashlib.sha256(json.dumps(contract["predictor_concepts"], ensure_ascii=False).encode()).hexdigest()
            key = f"exploration:{run['exploration_id']}:{digest}"
            key += evidence_key
            qid = await conn.fetchval(
                """INSERT INTO memstara_questions AS q
                       (text, text_key, source_tags, rationale, origin_run, origin_wave, writer, question_contract)
                   VALUES ($1,$2,$3::jsonb,$4,$5,$6,'hypothesis',$7::jsonb)
                   ON CONFLICT (text_key) DO UPDATE SET text_key = EXCLUDED.text_key
                   WHERE q.question_contract = EXCLUDED.question_contract AND q.source_tags = EXCLUDED.source_tags
                   RETURNING question_id""",
                text, key, json.dumps(tags), contract["rationale"], plan["run_tag"], wave, json.dumps(contract),
            )
            if qid is None:
                rejected.append({"proposal_index": index, "reason": "Existing registration has different evidence"})
                continue
            ids = []
            for position, (name, (origin, citations)) in enumerate(zip(contract["predictor_concepts"], records, strict=True)):
                ids.append(await register_concept(conn, run["exploration_id"], qid, position, name, contract["rationale"], origin, citations))
            accepted.append({"proposal_index": index, "question_id": qid, "concept_ids": ids})
    # The caller receives registration IDs and rejection reasons. Later, process_pending()
    # in concept_feature_matching.py reads the saved concept names for this exploration.
    return {"registered": accepted, "rejected": rejected}
