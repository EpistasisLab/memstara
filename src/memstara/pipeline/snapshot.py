# To trace how this module is used, follow its import in preparation.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_specialist_xai.py and
# ../../../tests/test_data_allocation.py.
"""Freeze a run before provisioning agents; the MCP children read the same policy."""

import hashlib
import json
import os
from pathlib import Path

from memstara.evaluation import validate, preflight
from memstara.agent_labels import AGENT_LABELS
from memstara.pipeline.prompts import load_prompt


# The run configuration captures resolved choices here so later workers can use the same
# experiment settings.
# For a worked input to freeze(), see test_snapshot_freezes_policy_with_run_hash in
# ../../../tests/test_study_comparison.py.
def freeze(args, run_dir: Path, books: dict) -> dict:
    os.environ.pop("MEMSTARA_RUN_CONFIG", None)
    from memstara.preprocessing_policy import VERSION, TYPED, requires_numeric

    previous = None
    if getattr(args, "resume", False) and (run_dir / "config.json").exists():
        previous = json.loads((run_dir / "config.json").read_text())
    from memstara.explanation_length import frozen_words

    explanation_words = frozen_words(args, previous)
    from memstara.data_allocation import TWO_WAY_VERSION

    # Historical resumes and explicitly frozen comparison protocols retain their
    # original partition contract. New ordinary MVP runs use the entire cohort.
    two_way = (
        previous.get("partition_policy") == TWO_WAY_VERSION
        if previous is not None
        else not bool(json.loads(getattr(args, "controlled_comparison", "{}") or "{}"))
    )
    research_config = (getattr(args, "research_profile", None) or {}).get("configuration", {})
    preprocessing = (
        previous.get("preprocessing_policy", "legacy_encoding_v1")
        if previous is not None
        else TYPED
        if "predictor_types" in research_config
        else VERSION
    )
    prepared_input = requires_numeric({"preprocessing_policy": preprocessing})
    missing_policy = research_config.get("missing_policy", "reject")
    if missing_policy not in ("reject", "impute_train_v1"):
        raise ValueError("Unsupported missing-value policy")
    combination_plan = json.loads(getattr(args, "combination_plan", "") or "null")
    if combination_plan:
        books = {stage: [s["id"] for s in entries] for stage, entries in combination_plan["skills"].items()}
    from memstara.pipeline.runtime import provider_policy

    resolved = {}
    from memstara.pipeline.question_isolation import VERSION as question_input_version
    use_isolated_question_inputs = previous is None or previous.get("question_input_policy") == question_input_version
    from memstara.pipeline.archived_concept_assessment import frozen_layout
    # Keep an existing snapshot byte-compatible when resuming an archived run.
    semantic_review = frozen_layout(previous or {})
    if semantic_review:
        key = semantic_review.prompt + ":"
        resolved[key] = dict(previous["prompts"][key])
    # Preserve historical snapshot hashes on resume. New runs freeze only the
    # exploration prompt used by the hypothesis worker below.
    if previous:
        resolved.update({k: v for k, v in previous["prompts"].items() if k.startswith("board/hypothesis:")})
    for stage in ("data", "ml", "interpreter", "report"):
        for book in books.get(stage) or [""]:
            key = f"board/{stage}:{book}"
            stored = (previous or {}).get("prompts", {}).get(key)
            resolved[key] = dict(stored) if stored else load_prompt(f"board/{stage}", book)
    retry_policy = json.loads(getattr(args, "retry_experiment_policy", "") or "{}") if previous is None else {}
    frozen_policy = (previous or retry_policy).get("hypothesis_policy", {})
    matcher_mode = getattr(args, "hypothesis_mode", "matcher_no_feedback")
    if previous is not None or retry_policy:
        matcher_mode = frozen_policy.get("mode", "legacy")
        if not getattr(args, "report_only", False):
            from memstara.pipeline.stage_contracts import require_dataset_exploration

            require_dataset_exploration(frozen_policy)
    elif matcher_mode != "matcher_no_feedback" and not getattr(args, "report_only", False):
        raise ValueError("The legacy dataset question writer is retired. Start a new dataset experiment.")
    ablate_okf = bool(getattr(args, "ablate_okf", False))
    llm_only_exploration = (
        frozen_policy.get("llm_only_exploration", False) if previous or retry_policy
        else ablate_okf and matcher_mode == "matcher_no_feedback"
    )
    if matcher_mode == "matcher_no_feedback":
        for book in books.get("hypothesis") or [""]:
            # Both knowledge conditions use the same stage key. The selected instruction
            # determines what the model sees when it starts exploring.
            key = f"board/hypothesis_exploration:{book}"
            if previous is None:
                template = "board/exploration_instruction_no_knowledge" if llm_only_exploration else "board/exploration_instruction"
                resolved[key] = load_prompt(template, book, include_skill_body=True)
            elif key in previous["prompts"]:
                resolved[key] = dict(previous["prompts"][key])
    if two_way and previous is None:
        from memstara.paths import AGENT_GUIDANCE_DIR
        from memstara.pipeline.prompts import prompt_file

        contract = (AGENT_GUIDANCE_DIR / prompt_file("board/_two_way_data")).read_text()
        for key, prompt in resolved.items():
            if key.startswith("board/data:"):
                prompt["system_prompt"] += "\n\n" + contract
    if getattr(args, "report_only", False) and not os.environ.get("MEMSTARA_DATASET_PATH"):
        return {}
    dataset = Path(os.environ["MEMSTARA_DATASET_PATH"])
    from memstara.control.catalog import resolve
    from memstara.skill_bases import validate as validate_base

    bindings = dict(previous.get("skill_bindings", {})) if previous is not None else {}
    if previous is None:
        for stage in ("data", "ml"):
            for name in books.get(stage, []):
                base = resolve(name).get("base_skill")
                if base is not None:
                    bindings[name] = validate_base(stage, base)
    ml_books = books.get("ml") or []
    skill_policy = resolve(ml_books[0]).get("evaluation", {}) if ml_books else {}
    # Skills supply model defaults; registered consent controls imputation.
    evaluation = validate({**skill_policy, **json.loads(args.evaluation)})
    allow_missing = False
    if not getattr(args, "report_only", False):
        preflight(
            dataset,
            args.y_column,
            evaluation,
            allow_missing=allow_missing,
            missing_policy=missing_policy,
            require_numeric=prepared_input,
        )
    partition = None
    if not getattr(args, "report_only", False):
        from memstara.evaluation import validate_clean_dataset, discovery_partition, evaluation_splits

        frame = validate_clean_dataset(
            dataset,
            args.y_column,
            allow_missing=allow_missing,
            missing_policy=missing_policy,
            require_numeric=prepared_input,
        )
        if not two_way:
            partition = discovery_partition(frame[args.y_column], evaluation["seed"])
        evaluation_splits(frame[args.y_column], evaluation, partition=partition)
        if two_way:
            import math
            from memstara.evaluation import DataQualityError

            # Check the most restrictive requested allocation before paid calls.
            for skill in books.get("data") or ["data_training_heavy"]:
                fraction = 0.5 if bindings.get(skill, skill) == "data_balanced_stratified" else 0.3
                splits = evaluation_splits(
                    frame[args.y_column], {**evaluation, "test_size": fraction, "replicates": 1}, partition={}
                )
                if any(len(test) != math.ceil(len(frame) * fraction) for _, _, test in splits):
                    raise DataQualityError("Too few rows for the selected Data skill train/test ratio")
    from memstara.study_comparison import resolve_comparison

    comparison_policy = resolve_comparison(json.loads(getattr(args, "baseline_columns", "[]")), args.y_column, dataset)
    digest = hashlib.sha256()
    with dataset.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    from memstara.pipeline.feature_context import freeze_feature_context, minimum_predictors
    minimum = minimum_predictors(matcher_mode)
    from memstara.stage_models import for_stage

    state = {
        "preprocessing_policy": preprocessing,
        "classifier_seed_policy": "split_seed_v1",
        "pause_policy": "fresh_request_and_ml_restart_v2",
        "pause_recovery_policy": "durable_paused_agents_v1",
        "schema_version": 1,
        **({"explanation_words": explanation_words} if explanation_words is not None else {}),
        "critic_policy": {"version": "deterministic_feasibility_v1", "extra_llm_calls": 0},
        "knowledge_policy": {"mode": "no_okf" if ablate_okf else "okf", "retrieval_enabled": not ablate_okf},
        "agent_labels": dict(AGENT_LABELS),
        "combination_plan": combination_plan,
        "recovery_policy": {"version": "artifact_checked_v1", "question_attempts": 2, "hypothesis_attempts": 2},
        "llm_api_base": (
            for_stage(args.stage_models, "hypothesis").get("api_base") if getattr(args, "stage_models", None) else None
        ),
        "validation_partition": partition,
        "hypothesis_policy": {}
        if getattr(args, "report_only", False)
        else {
            "version": "knowledge_only_v1",
            "kind": "independent_combination",
            "combination_questions": "independent_combination_questions_v1",
            "question_contract": "fixed_target_v1",
            "prior_ml_feedback": False,
            "validation_status": "exploratory_not_independently_validated",
            "refinement": "none",
        },
        "data_mode": "dataset",
        "knowledge_mode": "llm_only" if ablate_okf else "okf",
        "mode": "report_only" if getattr(args, "report_only", False) else "pipeline",
        "run_tag": args.run_tag,
        "pipeline_id": getattr(args, "pipeline_id", ""),
        "pipeline_name": getattr(args, "pipeline_name", ""),
        "y_column": args.y_column,
        "question": (previous.get("question") if previous is not None else
                     args.question or getattr(args, "research_objective", "")),
        "skill": getattr(args, "skill", ""),
        "provider": getattr(args, "provider", None),
        "model": getattr(args, "model", None),
        "runtime_timeouts": getattr(args, "runtime_timeouts", {}),
        "provider_request_policy": provider_policy(getattr(args, "model", "") or ""),
        "hypotheses": args.hypothesis_agents,
        "interpreters": getattr(args, "interpret_agents", 1),
        "interpretation_mode": "all_per_hypothesis",
        "books": books,
        "prompts": resolved,
        "evaluation": evaluation,
        "comparison_policy": comparison_policy,
        "input_contract": "clean single dataset; column selection only; fixed binary target",
        "missing_value_policy": missing_policy,
        "explainability_review": "Review required; provisional specification",
        "dataset_sha256": digest.hexdigest(),
        **(
            {
                "feature_context": freeze_feature_context(
                    dataset,
                    args.y_column,
                    require_complete=True,
                    minimum=minimum,
                    missing_policy=missing_policy,
                    require_numeric=prepared_input,
                )
            }
            if not getattr(args, "report_only", False)
            else {}
        ),
        "knowledge_path": None if ablate_okf else os.environ.get("AGENTIC_OKF_BUNDLE_DIR"),
        "trials": args.trials,
        "waves": args.waves,
        "continuous": getattr(args, "continuous", False),
    }
    from memstara.pipeline.selection_search import frozen_policy as selection_search_policy
    search_policy = selection_search_policy(previous)
    if search_policy:
        state["selection_search_policy"] = search_policy
    from memstara.pipeline.okf_concept_origin import frozen_policy as concept_origin_policy
    origin_policy = concept_origin_policy(previous)
    if origin_policy:
        state['question_concept_origin_policy'] = origin_policy
    if previous is None:
        from memstara.control.catalog import reference_knowledge
        state["ml_reference_documents"] = [
            {key: document[key] for key in ("source", "hash", "content")} for document in reference_knowledge()
        ]
    elif "ml_reference_documents" in previous:
        state["ml_reference_documents"] = previous["ml_reference_documents"]
    if bindings:
        state["skill_bindings"] = bindings
    if use_isolated_question_inputs:
        state["question_input_policy"] = question_input_version
    if semantic_review:
        state[semantic_review.policy_key] = semantic_review.version
    from memstara.pipeline.context_payloads import VERSION as context_version

    if previous is None:
        state["context_payload_policy"] = context_version
    elif "context_payload_policy" in previous:
        state["context_payload_policy"] = previous["context_payload_policy"]
    if previous is None:
        from memstara.pipeline.continuation_review import VERSION as continuation_version
        state["continuation_review_policy"] = continuation_version
        state["question_feasibility_policy"] = "explicit_columns_v1"
    elif "question_feasibility_policy" in previous:
        state["question_feasibility_policy"] = previous["question_feasibility_policy"]
    if previous is not None and "continuation_review_policy" in previous:
        state["continuation_review_policy"] = previous["continuation_review_policy"]
    if previous is None:
        from memstara.pipeline.repair_pause import DEFAULT
        state['repair_pause_policy'] = dict(DEFAULT)
    elif 'repair_pause_policy' in previous:
        state['repair_pause_policy'] = previous['repair_pause_policy']
    if previous is None:
        from memstara.pipeline.evidence_review import VERSION as evidence_version
        state["evidence_review_policy"] = evidence_version
    elif "evidence_review_policy" in previous:
        state["evidence_review_policy"] = previous["evidence_review_policy"]
    if previous is None:
        from memstara.pipeline.no_knowledge import VERSION as isolation_version

        state["no_knowledge_isolation"] = isolation_version
    elif "no_knowledge_isolation" in previous:
        state["no_knowledge_isolation"] = previous["no_knowledge_isolation"]
    if getattr(args, "research_profile", None):
        state["research_profile"] = args.research_profile
        state["missing_value_policy"] = missing_policy
    # New records include partition-specific metrics; saved runs keep their contract.
    from memstara.performance_metrics import VERSION as metrics_version

    if previous is None:
        state["metrics_policy"] = metrics_version
    elif "metrics_policy" in previous:
        state["metrics_policy"] = previous["metrics_policy"]
    from memstara.ml_configuration import validate_overrides

    ml_skills = [item["id"] for item in combination_plan["skills"]["ml"]] if combination_plan else books.get("ml", [])
    overrides = validate_overrides(
        json.loads(getattr(args, "ml_overrides", "{}")), ml_skills, replicates=evaluation["replicates"]
    )
    if prepared_input and any(settings.get("scale_numeric") for settings in overrides.get("models", {}).values()):
        raise ValueError("Automatic scaling is disabled for new runs; remove scale_numeric overrides")
    if overrides:
        state["ml_overrides"] = overrides
    if combination_plan and not getattr(args, "report_only", False):
        from memstara.pipeline.feature_selection import freeze as freeze_selection

        state["feature_selection_policy"] = freeze_selection(state, minimum=minimum)
        state["feature_reproduction"] = {"version": 1, "directory": "feature_reproduction"}
        from memstara.ml_configuration import policy

        state["ml_configuration_policy"] = policy()
    if getattr(args, "stage_models", None):
        from memstara.stage_models import snapshot_profiles

        prior_path = run_dir / "config.json"
        prior_profiles = json.loads(prior_path.read_text()).get("stage_models") if prior_path.exists() else None
        state["stage_models"] = snapshot_profiles(args.stage_models, prior_profiles)
    configurable_models = ("ml_logistic_regression", "ml_xgboost", "ml_default_logistic_regression")
    if any(bindings.get(book, book) in configurable_models for book in books.get("ml", [])):
        from memstara.ml_configuration import policy

        state["ml_configuration_policy"] = policy()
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
    from memstara.data_allocation import SKILLS, VERSION as allocation_version

    if two_way:
        state["partition_policy"] = TWO_WAY_VERSION
        allocation_version = TWO_WAY_VERSION
    if two_way or any(book in SKILLS for book in books.get("data", [])):
        state["data_allocation_policy"] = {"version": allocation_version}
    if not getattr(args, "report_only", False):
        from memstara.specialist_xai import freeze as freeze_xai

        specialist = freeze_xai(books, resolved)
        if specialist:
            state["specialist_xai_policy"] = specialist
            from memstara.ml_configuration import policy

            state.setdefault("ml_configuration_policy", policy())
    if getattr(args, "model_connection_id", ""):
        state["model_connection_id"] = args.model_connection_id
    from memstara.specialist_explanation import freeze as freeze_explanation
    from memstara.corpus_skills import corpus_profile

    # A specialist's writing skill must not switch a Heart Failure/general
    # dataset to an unrelated expert corpus. Explicit source bindings remain opt-in.
    has_expert_sources = bool(
        os.environ.get("MEMSTARA_EXPLANATION_SOURCES") or os.environ.get("MEMSTARA_EXPLANATION_SOURCES_JSON")
    )
    scoped_expert = has_expert_sources or corpus_profile(getattr(args, "research_profile", None)) == "hiv"
    from memstara.specialist_explanation import SKILLS as bound_expert_skills

    # A mixed perspective plan uses the same per-result handoff for every report;
    # it must not force unrelated perspectives into a specialty database binding.
    bound_only = bool(books.get("report")) and set(books["report"]).issubset(bound_expert_skills)
    explanation = freeze_explanation(books, resolved) if not ablate_okf and scoped_expert and bound_only else None
    if explanation:
        state["specialist_explanation_policy"] = explanation
    from memstara.controlled_comparison import freeze as freeze_controls

    controls = freeze_controls(getattr(args, "controlled_comparison", "{}"), state)
    if controls:
        if prepared_input and any(
            settings.get("scale_numeric") for settings in controls["ml_plan"].get("models", {}).values()
        ):
            raise ValueError("Automatic scaling is disabled for new runs; update the comparison plan")
        if overrides:
            raise ValueError("Controlled comparisons cannot also use advanced ML overrides")
        state["controlled_comparison"] = controls
    if state.get("data_allocation_policy") and not controls and not two_way:
        # A normal run lets the first Data Agent seed the independent reserve.
        # Controlled comparisons retain their precommitted server split.
        state["validation_partition_policy"] = "data_agent_seed_v1"
        state["validation_partition"] = None
    # Resume retains the original scientific/configuration identity. Resource-only
    # recovery changes are separately validated and recorded by active_plan().
    if getattr(args, "resume", False) and (run_dir / "config.json").exists():
        original = json.loads((run_dir / "config.json").read_text())
        state["hypothesis_policy"] = original.get("hypothesis_policy", {})
        state["preprocessing_policy"] = original.get("preprocessing_policy", "legacy_encoding_v1")
        if "preprocessing_policy" not in original:
            state.pop("preprocessing_policy", None)
        if "classifier_seed_policy" in original:
            state["classifier_seed_policy"] = original["classifier_seed_policy"]
        else:
            state.pop("classifier_seed_policy", None)
        if "pause_recovery_policy" in original:
            state["pause_recovery_policy"] = original["pause_recovery_policy"]
        else:
            state.pop("pause_recovery_policy", None)
        if "pause_policy" in original:
            state["pause_policy"] = original["pause_policy"]
        else:
            state.pop("pause_policy", None)
        if "ml_configuration_policy" in original:
            state["ml_configuration_policy"] = original["ml_configuration_policy"]
        for key in (
            "partition_policy",
            "data_allocation_policy",
            "validation_partition_policy",
            "validation_partition",
        ):
            if key in original:
                state[key] = original[key]
            else:
                state.pop(key, None)
    from memstara.pipeline.experiment_policy import freeze as freeze_experiment

    freeze_experiment(state, args, previous)
    # Preserve the explicit-worker contract of already provisioned historical runs.
    if previous is None or previous.get("data_worker_binding") == "controller_v1":
        state["data_worker_binding"] = "controller_v1"
    from memstara.seed_schedule import freeze as freeze_seeds

    freeze_seeds(state, args, previous)
    from memstara.pipeline.manual_split import POLICY as manual_split_policy

    direct_manual = (previous.get("data_execution_policy") == manual_split_policy if previous is not None
                     else getattr(args, "manual_split_backend", False))
    if direct_manual and not getattr(args, "report_only", False):
        if not two_way or books.get("data") != ["data_manual_split"] or not state.get("seed_schedule"):
            raise ValueError("Direct manual split requires an explicit manual skill and a frozen two-way split")
        state["data_execution_policy"] = manual_split_policy
    if state.get("seed_schedule") and not getattr(args, "report_only", False):
        from memstara.data_allocation import request as allocation_request
        from memstara.seed_schedule import task_seed

        total = combination_plan["total_loops"] if combination_plan else args.waves * args.trials
        checked = set()
        for trial in range(total):
            allocation = allocation_request(state, trial)
            if not allocation or not allocation.get("required_data_plan"):
                raise ValueError("The selected Data skill must support the recorded split contract")
            fraction, seed = allocation["minimum_test_size"], task_seed(state, trial)
            if (fraction, seed) not in checked:
                evaluation_splits(
                    frame[args.y_column],
                    {**evaluation, "test_size": fraction, "seed": seed, "replicates": 1},
                    partition={},
                )
                checked.add((fraction, seed))
    from memstara.pipeline.retry_selection import from_arguments

    retry_loops = from_arguments(args, args.waves)
    if getattr(args, "retry_skill_updates", ""):
        state["retry_skill_updates"] = {
            "source_run_tag": args.retry_source_run,
            "first_loop": args.start_loop,
            "changes": json.loads(args.retry_skill_updates),
        }
    if retry_loops:
        state["retry_selection"] = {"source_run_tag": args.retry_source_run, "loops": retry_loops}
    from memstara.pipeline.hybrid import freeze_policy as freeze_hybrid

    freeze_hybrid(state, previous)
    from memstara.path_reporting import freeze as freeze_path_reporting

    freeze_path_reporting(state, previous)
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
        from memstara.operational import save_source

        save_source(run_dir)
    if state.get("feature_selection_policy"):
        from memstara.feature_reproduction import archive

        archive(state, dataset, knowledge, run_dir)
    os.environ["MEMSTARA_RUN_CONFIG"] = str(location.resolve())
    os.environ["MEMSTARA_OUTCOME_COLUMN"] = args.y_column
    return state
