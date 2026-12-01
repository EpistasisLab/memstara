"""Durable replicate, concept and accepted feature identities for OKF exploration."""

import hashlib
import json

from memstara.combinations import loop_flavors
from memstara.experiment_registry import identity

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")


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


async def register_concept(conn, exploration_id, question_id, position, name, rationale, evidence):
    """May share the caller's question-registration transaction. Replays preserve evidence."""
    concept_id = await conn.fetchval(
        """INSERT INTO memstara_hypothesis_concepts AS c
               (exploration_id, question_id, concept_position, concept_name, rationale, okf_evidence)
           VALUES ($1, $2, $3, $4, $5, $6)
           ON CONFLICT (exploration_id, question_id, concept_position)
           DO UPDATE SET concept_position = EXCLUDED.concept_position
           WHERE (c.concept_name, c.rationale, c.okf_evidence)
               = (EXCLUDED.concept_name, EXCLUDED.rationale, EXCLUDED.okf_evidence)
           RETURNING concept_id""",
        exploration_id, question_id, position, name, rationale, json.dumps(evidence, allow_nan=False),
    )
    if concept_id is None:
        raise ValueError(_guidance_text("concept_replay_conflicts_with_the_registered_evidence"))
    return concept_id


async def complete_matches(conn, exploration_id, concept_id, scores):
    """Atomically record the first completed result, including an empty result."""
    async with conn.transaction():
        status = await conn.fetchval(
            """SELECT status FROM memstara_hypothesis_concepts
               WHERE exploration_id = $1 AND concept_id = $2 FOR UPDATE""",
            exploration_id, concept_id,
        )
        if status is None:
            raise ValueError(_guidance_text("concept_does_not_belong_to_this_exploration"))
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
    from memstara.pipeline.okf_concept_origin import validate as validate_origins

    accepted = []
    rejected = []
    async with conn.transaction():
        run = await conn.fetchrow(
            """SELECT exploration_id, pipeline_number, replicate, resume_state FROM memstara_hypothesis_explorations
               WHERE run_tag = $1 AND registration_writer::text = $2
                 AND NOT exploration_finished FOR UPDATE""",
            plan["run_tag"], writer,
        )
        if run is None:
            raise ValueError(_guidance_text("no_open_exploration_assigned_to_this_writer"))
        schedule = plan.get("combination_plan")
        if schedule:
            position = loop_flavors(schedule, wave + 1)
            belongs = (run["pipeline_number"], run["replicate"]) == (position["combination"], position["repetition"])
        else:
            belongs = (run["replicate"] - 1) // plan["trials"] == wave
        if not belongs:
            raise ValueError(_guidance_text("proposal_wave_differs_from_the_assigned_exploration"))
        if plan.get("hypothesis_policy", {}).get("concept_path_review") and not plan.get("no_knowledge_condition"):
            from memstara.pipeline.concept_path_review import offered_paths

            state = json.loads(run["resume_state"])
            messages = state.get("messages", [])[state.get("source_start", 0):]
            if plan["hypothesis_policy"].get("source_discovery"):
                from memstara.pipeline.source_discovery import SEARCH, SHARED

                groups = ("all",) if plan["hypothesis_policy"]["source_discovery"] in SHARED else SEARCH
                if state.get("source_group") not in groups:
                    raise ValueError(_guidance_text("no_active_source_discovery_session"))
                plan = {**plan, "_discovery_group": state["source_group"]}
            plan = {**plan, "offered_review_paths": offered_paths(messages)}
        for index, item in enumerate(proposals):
            try:
                if not isinstance(item, dict):
                    raise ValueError(_guidance_text("each_proposal_must_be_an_object"))
                general = plan.get("no_knowledge_condition", False)
                if general and set(item) != {"predictor_concepts", "rationale"}:
                    raise ValueError(_guidance_text("submit_only_predictor_concepts_and_a"))
                item = {**item, "origin_wave": wave}
                contract = make_contract(item, plan)
                if general:
                    tags = []
                    origins = [{} for _ in contract["predictor_concepts"]]
                else:
                    if "concept_origins" not in contract:
                        contract["concept_origins"] = validate_origins(item, plan)
                    origins = contract["concept_origins"]
                    if not plan.get("_discovery_group") and plan.get("hypothesis_policy", {}).get("prediction_edge_review"):
                        from memstara.pipeline.concept_path_review import prediction_review_gap

                        gap = prediction_review_gap(messages, origins)
                        if gap:
                            raise ValueError(gap)
                    tags = ([o["discovery_source"] for o in origins] if plan.get("_discovery_group") == "all"
                            else item.get("okf_tags"))
                    if not isinstance(tags, list) or not tags or any(not isinstance(t, str) or not t.strip() for t in tags):
                        raise ValueError(_guidance_text("supply_nonempty_okf_tags"))
            except ValueError as exc:
                rejected.append({"proposal_index": index, "reason": str(exc)})
                continue
            text = question_text(contract)
            digest = hashlib.sha256(json.dumps(contract["predictor_concepts"], ensure_ascii=False).encode()).hexdigest()
            key = f"exploration:{run['exploration_id']}:{digest}"
            if group := plan.get("_discovery_group"):
                evidence = [(o["source_id"], o["evidence_quote"], [r["path_id"] for r in o["path_citations"]])
                            for o in origins]
                citation_key = hashlib.sha256(json.dumps(evidence, ensure_ascii=False).encode()).hexdigest()
                key += f":{group}:{citation_key}"
            qid = await conn.fetchval(
                """INSERT INTO memstara_questions AS q
                       (text, text_key, okf_tags, rationale, origin_run, origin_wave, writer, question_contract)
                   VALUES ($1,$2,$3::jsonb,$4,$5,$6,'hypothesis',$7::jsonb)
                   ON CONFLICT (text_key) DO UPDATE SET text_key = EXCLUDED.text_key
                   WHERE q.question_contract = EXCLUDED.question_contract AND q.okf_tags = EXCLUDED.okf_tags
                   RETURNING question_id""",
                text, key, json.dumps(tags), contract["rationale"], plan["run_tag"], wave, json.dumps(contract),
            )
            if qid is None:
                rejected.append({"proposal_index": index, "reason": "Existing registration has different evidence"})
                continue
            ids = []
            for position, (name, origin) in enumerate(zip(contract["predictor_concepts"], origins, strict=True)):
                ids.append(await register_concept(conn, run["exploration_id"], qid, position, name, contract["rationale"], origin))
            accepted.append({"proposal_index": index, "question_id": qid, "concept_ids": ids})
    return {"registered": accepted, "rejected": rejected}
