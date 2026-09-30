"""Freeze a run before provisioning agents; the MCP children read the same policy."""

import hashlib
import json
import os
from pathlib import Path

from memstara.evaluation import validate, preflight
from memstara.agent_labels import AGENT_LABELS
from memstara.pipeline.prompts import load_prompt


def freeze(args, run_dir: Path, books: dict) -> dict:
    os.environ.pop("MEMSTARA_RUN_CONFIG", None)
    combination_plan = json.loads(getattr(args, "combination_plan", "") or "null")
    if combination_plan:
        books = {stage: [s['id'] for s in entries] for stage, entries in combination_plan['skills'].items()}
    from memstara.pipeline.specialties import assigned_books, EVIDENCE_LIMIT
    books = assigned_books(books, hypotheses=None if combination_plan else args.hypothesis_agents,
                           interpreters=getattr(args, "interpret_agents", 1))
    resolved = {}
    for stage in ("hypothesis", "interpreter", "report"):
        for book in books.get(stage) or [""]:
            resolved[f"board/{stage}:{book}"] = load_prompt(f"board/{stage}", book)
    hypothesis_prompts = [resolved[f"board/hypothesis:{book}"]["system_prompt"] for book in books["hypothesis"]]
    if len(set(hypothesis_prompts)) != len(hypothesis_prompts):
        raise ValueError("Hypothesis agents must use distinct skill contents")
    for key, prompt in resolved.items():
        if key.startswith(("board/interpreter:", "board/report:")):
            prompt["system_prompt"] += "\n\nExperimental interpretation boundary:\n" + EVIDENCE_LIMIT
    if getattr(args, "report_only", False) and not os.environ.get("MEMSTARA_DATASET_PATH"):
        return {}
    dataset = Path(os.environ["MEMSTARA_DATASET_PATH"])
    books = {stage: names for stage, names in books.items() if stage not in ("data", "ml")}
    evaluation = validate(json.loads(args.evaluation))
    if not getattr(args, "report_only", False):
        preflight(dataset, args.y_column, evaluation)
    partition = None
    if not getattr(args, "report_only", False):
        from memstara.evaluation import validate_clean_dataset, discovery_partition, evaluation_splits
        frame = validate_clean_dataset(dataset, args.y_column, allow_missing=evaluation['engine'] == 'xgboost')
        partition = discovery_partition(frame[args.y_column], evaluation['seed'])
        evaluation_splits(frame[args.y_column], evaluation, partition=partition)
    from memstara.study_comparison import resolve_comparison
    comparison_policy = resolve_comparison(json.loads(getattr(args, "baseline_columns", "[]")), args.y_column, dataset)
    ablate_okf = bool(getattr(args, "ablate_okf", False))
    if ablate_okf:
        from memstara.pipeline.ablation import INSTRUCTIONS
        for prompt in resolved.values():
            prompt['system_prompt'] = INSTRUCTIONS + '\n\n' + prompt['system_prompt']
    digest = hashlib.sha256()
    with dataset.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    from memstara.pipeline.feature_context import freeze_feature_context
    from memstara.random_control import freeze_policy
    random_control_policy = None if getattr(args, "report_only", False) else freeze_policy(dataset, args.y_column)
    from memstara.env import configured_api_base
    from memstara.pipeline.llm import provider_policy
    from memstara.pilot_runtime import content_attempts, policy as pilot_policy
    state = {
        "schema_version": 1,
        "interpretation_recovery_task": getattr(args, "recover_interpretation_task", None),
        "pilot_policy": pilot_policy(),
        "runtime_timeouts": getattr(args, "runtime_timeouts", {}),
        "provider_request_policy": provider_policy(getattr(args, "model", "") or ""),
        "computation_policy": {"version": "deterministic_data_ml_v1", "llm_calls": 0},
        "critic_policy": {"version": "deterministic_feasibility_v1", "extra_llm_calls": 0},
        "knowledge_policy": {"mode": "no_okf" if ablate_okf else "okf", "retrieval_enabled": not ablate_okf},
        "agent_labels": dict(AGENT_LABELS),
        "combination_plan": combination_plan,
        "recovery_policy": {"version": "artifact_checked_v1", "question_attempts": content_attempts(),
                            "hypothesis_attempts": content_attempts()},
        "llm_api_base": configured_api_base(getattr(args, "provider", "")),
        "validation_partition": partition,
        "hypothesis_policy": {} if getattr(args, "report_only", False) else {
            "version": "knowledge_only_v1" if getattr(args, "pipeline_replicates", None) else "iterative_discovery_v1",
            "kind": "primary_knowledge_driven" if getattr(args, "pipeline_replicates", None) else "iterative_discovery",
            "question_contract": "fixed_target_v1",
            "prior_ml_feedback": not bool(getattr(args, "pipeline_replicates", None)),
            "validation_status": "exploratory_not_independently_validated",
            "refinement": ("disabled" if getattr(args, "pipeline_replicates", None)
                           else "prior_iteration_evidence_with_explicit_lineage"),
        },
        "pipeline_replicates": getattr(args, "pipeline_replicates", None),
        "mode": "report_only" if getattr(args, "report_only", False) else "pipeline",
        "run_tag": args.run_tag,
        "pipeline_id": getattr(args, "pipeline_id", ""),
        "pipeline_name": getattr(args, "pipeline_name", ""),
        "y_column": args.y_column,
        "question": args.question,
        "skill": getattr(args, "skill", ""),
        "provider": getattr(args, "provider", None),
        "model": getattr(args, "model", None),
        "hypotheses": args.hypothesis_agents,
        "interpreters": getattr(args, "interpret_agents", 1),
        "interpretation_mode": "single_per_hypothesis",
        "role_policy": {} if getattr(args, "report_only", False) else {
                        "version": "hypothesis_specialties_v1", "skill_per_hypothesis": 1,
                        "hypothesis_specialists": len(books["hypothesis"]),
                        "interpretation_agents": 1, "explanation_agents": 1,
                        "comparison_scope": "descriptive_hypothesis_outcomes", "evidence_limit": EVIDENCE_LIMIT},
        "books": books,
        "prompts": resolved,
        "evaluation": evaluation,
        "comparison_policy": comparison_policy,
        "random_control_policy": random_control_policy,
        "input_contract": "clean single dataset; column selection only; fixed binary target",
        "missing_value_policy": "native_xgboost" if evaluation["engine"] == "xgboost" else "reject",
        "explainability_review": "Review required; provisional specification",
        "dataset_sha256": digest.hexdigest(),
        **({"feature_context": freeze_feature_context(dataset, args.y_column)}
           if not getattr(args, "report_only", False) else {}),
        "knowledge_path": None if ablate_okf else os.environ.get("AGENTIC_OKF_BUNDLE_DIR"),
        "trials": args.trials,
        "waves": args.waves,
        "continuous": getattr(args, "continuous", False),
    }
    knowledge = Path(os.environ.get("AGENTIC_OKF_BUNDLE_DIR", "/nonexistent"))
    state["knowledge_hashes"] = (
        {
            str(p.relative_to(knowledge)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(knowledge.rglob("*.md"))
            if p.is_file()
        }
        if knowledge.is_dir() and not ablate_okf
        else {}
    )
    state["config_hash"] = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    location = run_dir / "config.json"
    if location.exists():
        if json.loads(location.read_text()) != state:
            raise ValueError(
                "This run directory already contains a different configuration; choose a new run directory"
            )
    else:
        with location.open("x", encoding="utf-8") as stream:
            json.dump(state, stream, indent=2)
    os.environ["MEMSTARA_RUN_CONFIG"] = str(location.resolve())
    os.environ["MEMSTARA_OUTCOME_COLUMN"] = args.y_column
    return state
