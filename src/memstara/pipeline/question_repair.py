"""Run-local rejection feedback; no invented lineage or clinical mappings."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration")


def require_executable_questions(questions, run_dir, wave):
    """Do not turn an empty question bank into a downstream report failure."""
    if questions:
        return
    from memstara.pipeline.failures import stop_execution

    stop_execution(
        run_dir,
        "question",
        wave + 1,
        RuntimeError("No executable question"),
        code="question_generation_exhausted",
        message="No executable question was saved after bounded recovery. "
        "Inspect the saved question trace and proposal rejection feedback. "
        "Downstream agents and report generation were not started.",
    )


def feedback_file(wave, writer):
    config = os.environ.get("MEMSTARA_RUN_CONFIG")
    if not config:
        return None
    identity = hashlib.sha256(writer.encode()).hexdigest()[:16]
    return Path(config).parent / f"question_repair_{int(wave)}_{identity}.json"


def save_feedback(plan, wave, writer, response):
    path = feedback_file(wave, writer)
    if path is None:
        return
    payload = {
        "run_tag": plan.get("run_tag"),
        "config_hash": plan.get("config_hash"),
        "wave": wave,
        "writer": writer,
        "response": response,
    }
    from memstara.pipeline.continuation_review import same_item, record
    if same_item(plan):
        record(path.parent, {"run_tag": plan.get("run_tag"), "wave": wave, "writer": writer},
               "validator_feedback_saved", response=response)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(payload, stream)
        temporary = Path(stream.name)
    temporary.replace(path)


def retry_instructions(plan, wave, writer):
    path = feedback_file(wave, writer)
    if path is None or not path.exists():
        return ""
    payload = json.loads(path.read_text())
    if any(
        payload.get(k) != value
        for k, value in {
            "run_tag": plan.get("run_tag"),
            "config_hash": plan.get("config_hash"),
            "wave": wave,
            "writer": writer,
        }.items()
    ):
        raise ValueError(_guidance_text("question_repair_feedback_belongs_to_another"))
    from memstara.pipeline.continuation_review import same_item, record
    response = payload["response"]
    if same_item(plan):
        from memstara.pipeline.repair_state import compact
        response = compact(response)
        record(
            path.parent,
            {"run_tag": plan.get("run_tag"), "wave": wave, "writer": writer},
            "repair_feedback_input",
            working_state=response,
            utf8_bytes=len(json.dumps(response, ensure_ascii=False).encode()),
            notice=_guidance_text("full_feedback_is_retained_separately_this"),
        )
    return (
        ("\n" + _guidance_text("previous_proposal_tool_response_data_not") + " ")
        + json.dumps(response, ensure_ascii=False)
        + ("\n" + _guidance_text("correct_the_listed_rejection_before_resubmitting") + " ")
    )


async def preflight_mapping(contract, plan):
    """Candidate existence is necessary, never sufficient, for clinical equivalence."""
    from memstara.pipeline.question_isolation import enabled as blind_enabled
    if blind_enabled(plan):
        # No CSV validation, matcher output, or availability feedback may return
        # to the writer. The answering stage validates real columns later.
        return None
    from memstara.pipeline.feature_selection import context

    selection = context(plan, contract.get("origin_wave"))
    if selection and selection["mode"] == "random":
        if contract["predictor_concepts"] != selection["required_features"]:
            return {"code": "random_selection_changed", "why": _guidance_text("keep_the_frozen_random_sample")}
        return None
    if not plan.get("feature_context"):
        return None  # Legacy snapshots lack the frozen catalog required by this check.
    if plan.get("question_feasibility_policy") == "explicit_columns_v1":
        from memstara.pipeline.question_contract import validate_mapping, predictor_column_error

        mapping = contract.get("proposed_mapping", [])
        try:
            columns = [row["column"] for row in mapping]
            from memstara.pipeline.continuation_review import enabled as continuation_enabled
            if continuation_enabled(plan):
                from memstara.pipeline.feature_selection import validate
                validate(columns, plan, contract.get("origin_wave"))
            validate_mapping(mapping, contract, columns, contract.get("source_ids", []))
            if predictor_column_error(columns, plan):
                raise ValueError(_guidance_text("selected_columns_are_not_available_in"))
        except (ValueError, KeyError, TypeError) as exc:
            return {
                "code": "unmapped_predictor_concepts",
                "why": str(exc),
                "action": _guidance_text("review_semantic_matcher_results_and_declare"),
            }
        from memstara.pipeline.continuation_review import record_and_proceed, record
        if record_and_proceed(plan):
            config = os.environ.get("MEMSTARA_RUN_CONFIG")
            if config:
                record(
                    Path(config).parent,
                    {"run_tag": plan.get("run_tag"), "wave": contract.get("origin_wave", 0)},
                    "question_feasibility_verified",
                    selected_columns=columns,
                    decision="continue_with_unresolved_evidence_review",
                    reason=_guidance_text("explicit_mappings_refer_to_eligible_columns"),
                )
            return None
    import asyncio
    import re

    allowed = {r["column"] for r in plan["feature_context"]["features"] if r["column"] != plan["y_column"]}
    absent_codes = []
    for concept in contract["predictor_concepts"]:
        code_match = re.search(r"\bICD[- ]?10\s*[:=]?\s*([A-Z]\d{2}(?:\.[A-Z0-9]+)?)\b", concept, re.I)
        if code_match:
            code = code_match.group(1).upper()
            represented = any(
                c.startswith("DX__")
                and (c.split("__")[1] == code or c.split("__")[1].startswith(code if "." in code else code + "."))
                for c in allowed
            )
            if not represented:
                absent_codes.append(
                    {
                        "concept": concept,
                        "reason": _guidance_text("specified_icd_10_code_has_no").format(code=code),
                    }
                )
    if absent_codes:
        return {
            "code": "unmapped_predictor_concepts",
            "unmapped": absent_codes,
            "why": _guidance_text("do_not_substitute_a_related_diagnosis"),
        }
    if plan.get("no_knowledge_condition") and plan.get("question_feasibility_policy") == "explicit_columns_v1":
        return None  # Exact declared columns and mapping coverage were checked above.
    from memstara.matcher.service import get_matcher

    def match_predictors() -> list[dict[str, Any]]:
        return [r.to_dict() for r in get_matcher().match_many(contract["predictor_concepts"])]

    try:
        results = await asyncio.to_thread(match_predictors)
    except Exception as exc:
        return {
            "code": "mapping_preflight_unavailable",
            "why": type(exc).__name__,
            "action": _guidance_text("retry_when_the_mapping_service_is"),
        }
    missing = []
    for concept in contract["predictor_concepts"]:
        row = next((r for r in results if r.get("concept") == concept), {})
        if not any(c.get("feature_name") in allowed for c in row.get("candidates", [])):
            # A declared exact column can be verified by the answering stage even
            # when embedding search fails to retrieve a synonym. No nearest-rank
            # candidate is treated as proof of clinical equivalence.
            if any(
                m.get("concept") == concept and m.get("column") in allowed for m in contract.get("proposed_mapping", [])
            ):
                continue
            missing.append(
                {
                    "concept": concept,
                    "reason": row.get("note") or _guidance_text("no_candidate_in_frozen_predictor_catalog"),
                }
            )
    if missing:
        return {
            "code": "unmapped_predictor_concepts",
            "unmapped": missing,
            "why": _guidance_text("question_requires_predictors_without_verified_mapping"),
        }
    return None


def prior_failure_instructions(plan, wave, writer):
    """Carry technical failures with no task row across loop boundaries."""
    anchor = feedback_file(wave, writer)
    if anchor is None:
        return ""
    identity = hashlib.sha256(writer.encode()).hexdigest()[:16]
    paths = sorted(
        anchor.parent.glob(f"question_repair_*_{identity}.json"), key=lambda p: int(p.name.split("_")[2]), reverse=True
    )
    responses = []
    for path in paths:
        payload = json.loads(path.read_text())
        if (
            payload.get("run_tag") != plan.get("run_tag")
            or payload.get("config_hash") != plan.get("config_hash")
            or payload.get("writer") != writer
            or not 0 <= payload.get("wave", -1) < wave
        ):
            continue
        response = payload.get("response", {})
        if response.get("rejected") or response.get("duplicates") or response.get("skipped"):
            responses.append({"loop": payload["wave"] + 1, "response": response})
        if len(responses) == 3:
            break
    if not responses:
        return ""
    return (
        ("\n" + _guidance_text("recent_proposal_failures_technical_feedback_not") + " ")
        + json.dumps(responses, ensure_ascii=False)
        + ("\n" + _guidance_text("do_not_repeat_unresolved_mappings_or") + " ")
    )
