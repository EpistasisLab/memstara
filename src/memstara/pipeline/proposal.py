# To trace how this module is used, follow its import in board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_optional_inputs.py and
# ../../../tests/test_execution_preparation.py.
"""Capability-aware research planning when no dataset is attached.

Each role produces a proposal, never simulated empirical evidence. Uses the same
provider adapter, model routing, cost ledger, controller and execution registry.
"""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Any
import time
import uuid

from memstara.pipeline.checkpoint import Checkpoint, atomic_json
from memstara.combinations import execution_label
from memstara.proposal_contract import STAGES


# For a worked input to validate_output(), see test_unfounded_structured_evidence_is_rejected in
# ../../../tests/test_optional_inputs.py.
def validate_output(text, stage, sources):
    if text.strip().startswith("```"):
        text = "\n".join(text.strip().splitlines()[1:-1])
    value = json.loads(text)
    if not isinstance(value, dict) or set(value) != {"summary", "items", "source_ids"}:
        raise ValueError("Return exactly summary, items and source_ids")
    if not isinstance(value["summary"], str) or not value["summary"].strip():
        raise ValueError("A substantive summary is required")
    items = value["items"]
    if not isinstance(items, list) or not items or any(not isinstance(x, str) or not x.strip() for x in items):
        raise ValueError("Provide substantive planning items")
    if stage == "hypothesis" and not 4 <= len(items) <= 20:
        raise ValueError("Propose 4–20 predictor concepts; these are not verified CSV columns")
    ids = value["source_ids"]
    if not isinstance(ids, list) or any(not isinstance(x, str) or x not in sources for x in ids):
        raise ValueError("Cite only source IDs supplied to this execution")
    if sources and stage in ("question", "hypothesis") and not ids:
        raise ValueError("Cite the supplied evidence used for the question or hypothesis")
    return value


def evidence_for(args):
    if args.ablate_okf:
        return []
    from memstara.mcp_servers.okf import _load
    from memstara.mcp_servers.frontmatter import parse_field_filter, matches

    root = Path(os.environ["AGENTIC_OKF_BUNDLE_DIR"]).resolve()
    documents, skipped = _load(root)
    if not documents or skipped:
        raise ValueError("Proposal mode requires a valid selected corpus when OKF is enabled")
    filters = parse_field_filter(args.skill) if args.skill else {}
    words = set(args.research_objective.casefold().split())
    candidates = [d for d in documents if matches(d.fields, filters)]
    candidates.sort(
        key=lambda d: (-len(words & set((str(d.fields.get("title", "")) + " " + d.body).casefold().split())), d.address)
    )
    if not candidates:
        raise ValueError("The selected knowledge filter contains no usable documents")
    result = []
    for doc in candidates[:5]:
        if not doc.path.resolve().is_relative_to(root):
            raise ValueError("Knowledge document escapes selected corpus")
        result.append(
            {
                "id": doc.address,
                "title": str(doc.fields.get("title", doc.address)),
                "relative_path": str(doc.path.relative_to(root)),
                "sha256": hashlib.sha256(doc.path.read_bytes()).hexdigest(),
                "text": doc.body[:6000],
                "truncated": len(doc.body) > 6000,
            }
        )
    return result


async def invoke_model(profile, system, payload):
    from motoro.schemas.agent import ModelConfig
    from memstara.pipeline.llm import PipelineLLMService

    from pydantic import BaseModel, ConfigDict, Field

    class ResearchProposal(BaseModel):
        model_config = ConfigDict(extra="forbid")
        summary: str = Field(min_length=1)
        items: list[str] = Field(min_length=1)
        source_ids: list[str]

    result, record = await PipelineLLMService().complete(
        ModelConfig(**profile),
        [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
        ResearchProposal,
    )
    return result.model_dump_json(), record


def freeze(args, root, books):
    from memstara.control.catalog import resolve
    from memstara.stage_models import resolve_run_profiles

    prior = json.loads((root / "config.json").read_text()) if args.resume else None
    from memstara.explanation_length import frozen_words

    explanation_words = frozen_words(args, prior)
    profiles = resolve_run_profiles(args.stage_models, recovering=args.resume, frozen=prior)
    args.stage_models = profiles
    source = evidence_for(args) if not prior else prior["knowledge_evidence"]
    if args.resume and not args.ablate_okf:
        bundle = Path(os.environ["AGENTIC_OKF_BUNDLE_DIR"])
        for row in source:
            path = bundle / row["relative_path"]
            if (
                not path.resolve().is_relative_to(bundle.resolve())
                or not path.is_file()
                or (hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"])
            ):
                raise ValueError("Frozen proposal source changed; restore it before resuming")
    all_books = dict(books)
    schedule = json.loads(args.combination_plan or "null")
    if schedule:
        all_books = {stage: [item["id"] for item in entries] for stage, entries in schedule["skills"].items()}
    skills = {}
    for stage, names in all_books.items():
        for name in names:
            if name:
                item = resolve(name)
                skills[name] = {"stage": stage, "content": item["content"], "hash": item["hash"]}
    state = {
        "schema_version": 1,
        **({"explanation_words": explanation_words} if explanation_words is not None else {}),
        "mode": "proposal",
        "data_mode": "proposal",
        "knowledge_mode": "llm_only" if args.ablate_okf else "okf",
        "knowledge_policy": {"mode": "no_okf" if args.ablate_okf else "okf"},
        "run_tag": args.run_tag,
        "pipeline_id": args.pipeline_id,
        "pipeline_name": args.pipeline_name,
        "question": args.research_objective,
        "research_objective": args.research_objective,
        "y_column": None,
        "provider": args.provider,
        "model": args.model,
        "stage_models": profiles,
        "trials": 1,
        "waves": args.waves,
        "continuous": False,
        "hypotheses": 1,
        "interpreters": 1,
        "books": all_books,
        "prompts": skills,
        "combination_plan": schedule,
        "knowledge_evidence": source,
        "research_profile": getattr(args, "research_profile", None),
        "empirical_evaluation": {"status": "not_executed", "reason": "No dataset attached", "metrics": None},
        "input_contract": "Research planning only; proposed variables are not verified dataset columns",
        "planning_adapter": "proposal_v1",
    }
    if prior is None:
        from memstara.pipeline.prompts import load_prompt
        state["role_instructions"] = {
            role: load_prompt("board/exploration_instruction_no_knowledge" if role == "hypothesis" and args.ablate_okf
                              else "board/" + role)["system_prompt"]
            for role in STAGES if role != "question"
        }
    elif "role_instructions" in prior:
        state["role_instructions"] = prior["role_instructions"]
    if getattr(args, "model_connection_id", ""):
        state["model_connection_id"] = args.model_connection_id
    from memstara.ml_configuration import validate_overrides

    overrides = validate_overrides(json.loads(getattr(args, "ml_overrides", "{}")), all_books.get("ml", []))
    if overrides:
        state["ml_overrides"] = overrides
    if prior and prior != state:
        raise ValueError("Proposal configuration changed; start a new execution")
    if not prior:
        atomic_json(root / "config.json", state)
        from memstara.operational import save_source

        save_source(root)
    os.environ["MEMSTARA_RUN_CONFIG"] = str((root / "config.json").resolve())
    return state


# For a worked input to run(), see
# test_no_csv_full_workflow_records_six_handoffs_and_no_empirical_metrics in
# ../../../tests/test_optional_inputs.py.
async def run(args, root, *, invoke=invoke_model, persist=None):
    from memstara.pipeline.board import chosen_playbooks

    if invoke is invoke_model:
        from motoro import configure
        from memstara.config import Settings

        configure(Settings())
        from memstara.pipeline.diagnostics import install

        install()
    from memstara.experiment_registry import sync, sync_after_agent
    from memstara.execution_journal import load_calls, save_call

    incremental_mirror = persist is None
    persist = persist or sync
    state = freeze(args, root, chosen_playbooks(args))
    checkpoint = Checkpoint(root, resume=args.resume)
    if not args.resume:
        atomic_json(root / "resume_arguments.json", vars(args))
    atomic_json(root / "pipeline_status.json", {"status": "running", "mode": "proposal", "report_completed": False})
    await persist(root, evidence=False)
    calls = load_calls(root) if args.resume else []
    source_ids = {row["id"] for row in state["knowledge_evidence"]}
    from memstara.pipeline.diagnostics import call_context, call_loop
    from memstara.pipeline.exploration import write_progress

    for loop in range(checkpoint.state["next_wave"], args.waves):
        outputs: list[dict[str, Any]] = []
        books = state["books"]
        if state["combination_plan"]:
            from memstara.combinations import loop_flavors

            flavor = loop_flavors(state["combination_plan"], loop + 1)
            books = {row["stage"]: [row["id"]] for row in flavor["agents"]}
            atomic_json(root / "combination_progress.json", flavor)
        started = time.time()
        for stage in STAGES:
            while (root / "pause.request").exists():
                await asyncio.sleep(0.5)
            key = f"proposal:{loop}:{stage}"
            write_progress(root, loop + 1, "hypothesis" if stage == "question" else stage)

            async def execute_stage(stage=stage, books=books, outputs=outputs, loop=loop):
                from memstara.stage_models import for_stage

                role = "hypothesis" if stage == "question" else stage
                profile = (
                    for_stage(state["stage_models"], stage)
                    if state["stage_models"]
                    else {"provider": args.provider, "model": args.model}
                )
                names = books.get(role, [])
                from memstara.pipeline.prompts import load_prompt

                role_prompt = (state["role_instructions"][role] if "role_instructions" in state
                               else load_prompt("board/" + role)["system_prompt"])
                system = "\n\n".join([role_prompt, *(state["prompts"][n]["content"] for n in names if n)])
                payload = {
                    "operation": "research_proposal", "stage": stage, "dataset": None,
                    "output_schema": {
                        "type": "object", "additionalProperties": False,
                        "required": ["summary", "items", "source_ids"],
                        "properties": {
                            "summary": {"type": "string", "minLength": 1},
                            "items": {"type": "array", "items": {"type": "string", "minLength": 1},
                                      **({"minItems": 4, "maxItems": 20} if stage == "hypothesis" else {"minItems": 1})},
                            "source_ids": {"type": "array", "items": {"type": "string", **({"enum": sorted(source_ids)} if source_ids else {})},
                                           **({} if source_ids else {"maxItems": 0}),
                                           "minItems": int(bool(source_ids) and stage in ("question", "hypothesis"))},
                        },
                    },
                    "report_words": state.get("explanation_words") if stage == "report" else None,
                    "fixed_ml_settings": state.get("ml_overrides", {}),
                    "objective": state["research_objective"],
                    "target": (state.get("research_profile") or {}).get("configuration", {}).get("target", {}),
                    "evidence": state["knowledge_evidence"],
                    "prior_stages": list(outputs),
                    "empirical_evaluation": state["empirical_evaluation"],
                }
                identifier, timestamp = str(uuid.uuid4()), time.time()
                record = {
                    "run_id": identifier,
                    "stage": stage,
                    "status": "running",
                    "mode": "proposal",
                    "loop": loop + 1,
                    "started_at": timestamp,
                    "model": profile["model"],
                    "provider": profile["provider"],
                    "computation_status": "not_executed",
                    "execution_adapter": "proposal_text",
                    "core_run_id": None,
                }
                calls.append(record)

                def save_calls():
                    save_call(root, record)
                    atomic_json(root / "execution.json", {"calls": calls, "mode": "proposal"})

                save_calls()
                io = root / "proposal_io" / f"loop-{loop + 1:04d}"
                io.mkdir(parents=True, exist_ok=True)
                atomic_json(io / f"{stage}.input.json", {"system": system, "payload": payload, "profile": profile})
                print(f"{execution_label(loop + 1, state['combination_plan'])}: {stage} planning started", flush=True)
                ctx = call_context.set((root, identifier, stage))
                loop_token = call_loop.set(loop + 1)
                try:
                    for attempt in range(5):
                        text, usage = await invoke(
                            {**profile, "max_tokens": min(16384, 4096 * 2**attempt)}, system, payload
                        )
                        atomic_json(
                            io / f"{stage}.attempt-{attempt + 1}.json",
                            {
                                "text": text,
                                "usage": usage.model_dump(mode="json") if hasattr(usage, "model_dump") else usage,
                            },
                        )
                        try:
                            value = validate_output(text, stage, source_ids)
                            break
                        except (ValueError, TypeError) as error:
                            if attempt == 4:
                                raise ValueError(
                                    f"{stage}: model output remained invalid after five attempts"
                                ) from error
                            payload["validation_status"] = "invalid_output"
                    length_audit = None
                    if stage == "report":
                        from memstara.explanation_length import refine

                        async def revise(previous, assessment):
                            revised, revised_usage = await invoke(
                                profile,
                                system,
                                {
                                    **payload,
                                    "validation_status": "report_length_out_of_range",
                                    "length_assessment": assessment,
                                    "previous_summary": previous,
                                },
                            )
                            atomic_json(
                                io / f"report.length-revision-{len(revisions) + 1}.json",
                                {
                                    "text": revised,
                                    "usage": (
                                        revised_usage.model_dump(mode="json")
                                        if hasattr(revised_usage, "model_dump")
                                        else revised_usage
                                    ),
                                },
                            )
                            try:
                                candidate = validate_output(revised, stage, source_ids)
                            except (ValueError, TypeError):
                                return "", {"status": "failed"}
                            revisions.append(candidate)
                            return candidate["summary"], {"status": "completed"}

                        revisions: list[dict[str, Any]] = []
                        summary, length_entry = await refine(
                            value["summary"], {"status": "completed"}, state.get("explanation_words"), revise
                        )
                        if revisions:
                            value = revisions[-1]
                        value["summary"] = summary
                        length_audit = length_entry.get("explanation_length")
                    record.update(
                        {
                            "run_id": identifier,
                            "stage": stage,
                            "status": "completed",
                            "mode": "proposal",
                            "loop": loop + 1,
                            "started_at": timestamp,
                            "ended_at": time.time(),
                            "duration_seconds": time.time() - timestamp,
                            "model": profile["model"],
                            "provider": profile["provider"],
                            "computation_status": "not_executed",
                            "execution_adapter": "proposal_text",
                            "core_run_id": None,
                            "output": value,
                            **({"explanation_length": length_audit} if length_audit else {}),
                        }
                    )
                    atomic_json(io / f"{stage}.output.json", record)
                    save_calls()
                    print(
                        f"{execution_label(loop + 1, state['combination_plan'])}: {stage} planning completed "
                        f"({record['duration_seconds']:.2f}s)",
                        flush=True,
                    )
                    return record
                except (Exception, asyncio.CancelledError) as error:
                    record.update(
                        status="cancelled" if isinstance(error, asyncio.CancelledError) else "failed",
                        ended_at=time.time(),
                        duration_seconds=time.time() - timestamp,
                        error_type=type(error).__name__,
                    )
                    save_calls()
                    atomic_json(
                        root / "pipeline_status.json",
                        {
                            "status": record["status"],
                            "mode": "proposal",
                            "stage": stage,
                            "loop": loop + 1,
                            "report_completed": False,
                            "empirical_evaluation": state["empirical_evaluation"],
                        },
                    )
                    await persist(root, evidence=False)
                    raise
                finally:
                    call_context.reset(ctx)
                    call_loop.reset(loop_token)

            outputs.append(await checkpoint.phase(key, execute_stage))
            if incremental_mirror:
                await sync_after_agent(root, call=outputs[-1])
            else:
                await persist(root, evidence=False)
        report = [
            "# Research proposal — empirical evaluation not executed",
            "",
            "No dataset was attached. The content below is a proposal, not measured model performance.",
            "",
            (
                "Knowledge evidence was retrieved from the selected corpus."
                if source_ids
                else "No external knowledge source was used. Claims from model knowledge require independent review."
            ),
            "",
        ]
        for output in outputs:
            report.extend(
                [
                    f"## {output['stage'].title()}",
                    "",
                    output["output"]["summary"],
                    "",
                    *["- " + item for item in output["output"]["items"]],
                    "",
                    "Sources: " + (", ".join(output["output"]["source_ids"]) or "None retrieved"),
                    "",
                ]
            )
        atomic_json(
            root / f"proposal-loop-{loop + 1:04d}.json",
            {
                "outputs": outputs,
                "empirical_evaluation": state["empirical_evaluation"],
                "started_at": started,
                "ended_at": time.time(),
            },
        )
        (root / "report.md").write_text("\n".join(report))
        atomic_json(root / "report_status.json", {"status": "completed", "mode": "proposal"})
        checkpoint.advance(loop)
    checkpoint.finish()
    atomic_json(root / "runs.json", calls)
    atomic_json(root / "calls_checkpoint.json", calls)
    write_progress(root, args.waves, "report", completed=True)
    from memstara.pipeline.feature_audit import generate as generate_feature_audit

    audit_status = await generate_feature_audit(root)
    atomic_json(
        root / "pipeline_status.json",
        {
            "status": "completed",
            "mode": "proposal",
            "report_completed": True,
            "feature_audit": audit_status,
            "unfinished_task_ids": [],
            "missing_trials": [],
            "empirical_evaluation": state["empirical_evaluation"],
        },
    )
    await persist(root, evidence=False)
    return 0
