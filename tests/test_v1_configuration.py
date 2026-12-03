# This test imports local code from ../src/memstara/evaluation.py and
# ../src/memstara/comparisons.py.
# Cases include "user skill is versioned and role scoped" and "frozen review names preserve
# historical config hash".
# Some cases replace StandardScaler.fit with test doubles; follow those substitutions when
# interpreting the assertions.
"""User-facing V1 contracts, immutable skills and executable evaluation policies."""

import asyncio
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from memstara.control import catalog
from memstara.control.request import build_argv
from memstara.evaluation import score, validate, DataQualityError
from memstara.mcp_servers.ml import train_and_score, train_and_score_async
from memstara.pipeline.prompts import load_prompt
from memstara.pipeline.snapshot import freeze


@pytest.fixture
def clean_data(tmp_path, monkeypatch):
    # Register restoration even when the variable was initially absent: freeze()
    # writes it directly and must not leak a plan into subsequent ML tests.
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", "")
    monkeypatch.setenv("MEMSTARA_ML_ENGINE", "xgboost")
    monkeypatch.setenv("MEMSTARA_OUTPUT_DIR", str(tmp_path))
    rng = np.random.default_rng(12)
    x = rng.normal(size=100)
    frame = pd.DataFrame(
        {
            "x": x,
            "noise": rng.normal(size=100),
            "kind": [0, 1] * 50,
            "extra": rng.normal(size=100),
            "outcome": (x + rng.normal(size=100) * 0.5 > 0).astype(int),
        }
    )
    path = tmp_path / "dataset.csv"
    frame.to_csv(path, index=False)
    monkeypatch.setenv("MEMSTARA_DATASET_PATH", str(path))
    return path


def test_user_skill_is_versioned_and_role_scoped(clean_data):
    first = catalog.register({"stage": "hypothesis", "name": "custom", "content": "# Custom\nUse anatomy."})
    changed = catalog.register({"stage": "hypothesis", "name": "custom", "content": "# Custom\nUse drugs."})
    assert first["id"] != changed["id"]
    assert "Use anatomy." in load_prompt("board/hypothesis", first["id"])["system_prompt"]
    with pytest.raises(ValueError, match="ML Agent role"):
        catalog.validate_selection({"playbook_ml": first["id"]})
    renamed = catalog.register({"stage": "hypothesis", "name": "other", "content": "# Custom\nUse anatomy."})
    with pytest.raises(ValueError, match="different skill"):
        catalog.validate_selection({"hypothesis_agents": 2, "playbook_hypothesis": f"{first['id']},{renamed['id']}"})


@pytest.mark.parametrize("mode", ["legacy", "matcher_no_feedback"])
def test_question_writer_snapshot_follows_execution_mode(clean_data, tmp_path, mode):
    args = SimpleNamespace(
        run_tag="question-routing", question="Predict the outcome", hypothesis_agents=1,
        y_column="outcome", evaluation="{}", trials=1, waves=1, hypothesis_mode=mode,
    )
    books = {"hypothesis": ["addiction-psychiatric"]}
    if mode == "legacy":
        with pytest.raises(ValueError, match="legacy dataset question writer is retired"):
            freeze(args, tmp_path, books)
        return
    state = freeze(args, tmp_path, books)
    prompts = state["prompts"]
    assert "board/question:addiction-psychiatric" not in prompts
    assert ("board/hypothesis_exploration:addiction-psychiatric" in prompts) == (mode == "matcher_no_feedback")
    assert "board/concept_evidence_review:" not in prompts
    args.resume = True
    assert freeze(args, tmp_path, books) == state


@pytest.mark.parametrize("historical", [False, True])
def test_llm_only_dataset_question_routing_survives_resume(clean_data, tmp_path, historical):
    from memstara.pipeline.no_knowledge import scope
    from memstara.pipeline.stage_contracts import hypothesis_mode, new_hypothesis_mode

    mode = new_hypothesis_mode("llm_only", "dataset")
    assert mode == "matcher_no_feedback"
    args = SimpleNamespace(run_tag="llm-only", question="Predict outcome", hypothesis_agents=1,
                           y_column="outcome", evaluation="{}", trials=1, waves=1,
                           ablate_okf=True, hypothesis_mode="legacy" if historical else mode)
    books = {"hypothesis": ["hypothesis_general"]}
    if historical:
        with pytest.raises(ValueError, match="legacy dataset question writer is retired"):
            freeze(args, tmp_path, books)
        return
    state = freeze(args, tmp_path, books)
    assert hypothesis_mode(state, 0) == mode
    assert scope(state, 0)["no_knowledge_condition"]
    prompts = state["prompts"]
    assert not any(key.startswith("board/question:") for key in prompts)
    prompt = prompts["board/hypothesis_exploration:hypothesis_general"]
    assert "pretrained general knowledge" in prompt["system_prompt"]
    assert prompt["skill_body"] in prompt["system_prompt"]
    assert "Use the available predictor schema" not in prompt["system_prompt"]
    args.resume = True
    assert freeze(args, tmp_path, books) == state


def test_snapshot_freezes_prompt_and_forces_model_and_seed(clean_data, tmp_path, monkeypatch):
    args = SimpleNamespace(
        run_tag="test",
        question="Predict the outcome",
        hypothesis_agents=1,
        y_column="outcome",
        evaluation=json.dumps({"engine": "logistic_regression", "seed": 7}),
        trials=1,
        waves=1,
    )
    snapshot = freeze(args, tmp_path, {"hypothesis": ["treatment-toxicity"]})
    assert 'concept_evidence_review_policy' not in snapshot
    assert snapshot['selection_search_policy'] == 'cosine_ranked_unique_combinations_v1'
    assert 'board/concept_evidence_review:' not in snapshot['prompts']
    assert not any(key.startswith("board/hypothesis:") for key in snapshot["prompts"])
    monkeypatch.setattr(catalog.prompts, "AGENT_GUIDANCE_DIR", tmp_path / "no-longer-present")
    assert (
        load_prompt("board/hypothesis", "treatment-toxicity", include_skill_body=True)
        == snapshot["prompts"]["board/hypothesis_exploration:treatment-toxicity"]
    )
    args.resume = True
    assert freeze(args, tmp_path, {"hypothesis": ["treatment-toxicity"]}) == snapshot
    from memstara.comparisons import write_context
    from memstara.data_allocation import prepare, request
    task = {"task_id": 1, "trial": 0, "columns": ["x", "noise", "kind", "extra"],
            "y_column": "outcome", "evaluation": {}}
    required = request(snapshot, 0)['required_data_plan']
    allocation = prepare(required, task, snapshot, clean_data)
    write_context(clean_data, task, snapshot, data_allocation=allocation)
    result = json.loads(train_and_score(str(clean_data), "outcome", seed=999))
    assert "error" not in result, result
    assert result["seed"] == required['seed'] == snapshot['seed_schedule']['seeds'][0][0]
    assert result["model"] == "logistic_regression"
    assert "fixed target" in json.loads(train_and_score(str(clean_data), "x"))["error"]


@pytest.mark.parametrize("engine", ["xgboost", "random_forest", "logistic_regression"])
def test_model_cv_replicates_and_explanations_are_computed(clean_data, engine):
    result = score(clean_data, "outcome", {"engine": engine, "folds": 2, "replicates": 2, "search_trials": 2})
    assert 0 <= result["auc"] <= 1
    json.dumps(result, allow_nan=False)
    replicas = result["evaluation"]["replicates"]
    assert len(replicas) == 2 and all(r["cv_auc"] is not None for r in replicas)
    assert replicas[0]["split_id"] != replicas[1]["split_id"]
    assert result["explanation"]["partial_dependence"]
    if engine == "xgboost":
        assert result["explanation"]["shap"]["mean_absolute"]
    assert result["explanation"]["clinical_threshold"] is None


def test_feature_subsets_share_split_and_do_not_fit_encoders_on_holdout(clean_data, tmp_path):
    other = tmp_path / "other.csv"
    pd.read_csv(clean_data).drop(columns=["noise"]).to_csv(other, index=False)
    a = score(clean_data, "outcome", {"engine": "logistic_regression"})
    b = score(other, "outcome", {"engine": "logistic_regression"})
    assert a["evaluation"]["replicates"][0]["split_id"] == b["evaluation"]["replicates"][0]["split_id"]


def test_mcp_training_is_concurrent_and_writes_separate_artifacts(clean_data, tmp_path):
    second = tmp_path / "second.csv"
    second.write_bytes(clean_data.read_bytes())

    async def run():
        return await asyncio.gather(
            train_and_score_async(str(clean_data), "outcome"), train_and_score_async(str(second), "outcome")
        )

    a, b = [json.loads(x) for x in asyncio.run(run())]
    assert "error" not in a and "error" not in b
    intervals = [(x["evaluation"]["started_at"], x["evaluation"]["duration_seconds"]) for x in (a, b)]
    assert max(t for t, _ in intervals) < min(t + d for t, d in intervals)
    assert clean_data.with_suffix(".evaluation.json").exists() and second.with_suffix(".evaluation.json").exists()


def test_governance_request_rejects_unsupported_or_unsafe_options(monkeypatch):
    for role in ('QUESTION', 'HYPOTHESIS', 'DATA', 'ML', 'INTERPRETATION', 'EXPLANATION'):
        monkeypatch.setenv(f'MEMSTARA_{role}_PROVIDER', "openai")
        monkeypatch.setenv(f'MEMSTARA_{role}_MODEL', "test-deployment")
    for plan in ({"folds": 1}, {"seed": True}, {"replicates": 0}, {"search_trials": 11}, {"test_size": float("nan")}):
        with pytest.raises(ValueError):
            validate(plan)
    argv = build_argv({"evaluation": {"engine": "random_forest"}, "question": "What predicts the target?"}, [])
    assert json.loads(argv[argv.index("--evaluation") + 1])["engine"] == "random_forest"
    assert argv[argv.index("--question") + 1] == "What predicts the target?"


def test_governance_skill_carries_executable_defaults(clean_data):
    skill = catalog.register(
        {
            "stage": "ml",
            "name": "cv",
            "content": '<!-- evaluation: {"folds": 5, "replicates": 2} -->\n# Governance\nUse cross-validation.',
        }
    )
    assert skill["evaluation"] == {"folds": 5, "replicates": 2}
    assert "<!--" not in skill["content"]
    with pytest.raises(ValueError):
        catalog.register({"stage": "ml", "name": "bad", "content": '<!-- evaluation: {"folds": 1} -->\nInvalid folds'})


@pytest.mark.parametrize("engine", ["xgboost", "random_forest", "logistic_regression"])
def test_missing_infinite_categorical_and_empty_features_are_handled(clean_data, engine):
    frame = pd.read_csv(clean_data)
    frame.loc[:20, "x"] = np.nan
    frame.loc[21, "noise"] = np.inf
    frame.loc[:15, "kind"] = np.nan
    frame["empty"] = np.nan
    frame.to_csv(clean_data, index=False)
    original = clean_data.read_bytes()
    with pytest.raises(DataQualityError, match="A predictor has no observed values"):
        score(clean_data, "outcome", {"engine": engine, "folds": 2})
    assert clean_data.read_bytes() == original


def test_missing_labels_produce_measured_failure_not_fake_auc(clean_data):
    frame = pd.read_csv(clean_data)
    frame.loc[0, "outcome"] = np.nan
    frame.to_csv(clean_data, index=False)
    result = json.loads(train_and_score(str(clean_data), "outcome"))
    assert result["status"] == "failed"
    assert "cannot be imputed" in result["error"]
    assert "auc" not in result
    assert json.loads(clean_data.with_suffix(".evaluation.json").read_text()) == result


def test_tiny_minority_disables_cv_search_explicitly(clean_data):
    frame = pd.read_csv(clean_data).iloc[:8].copy()
    frame["outcome"] = [0] * 6 + [1] * 2
    frame.to_csv(clean_data, index=False)
    result = score(clean_data, "outcome", {"engine": "logistic_regression", "test_size": .5,
                                          "folds": 5, "search_trials": 3})
    rep = result["evaluation"]["replicates"][0]
    assert rep["cv_folds"] == 0 and rep["cv_auc"] is None
    assert any("CV folds reduced" in w for w in result["data_quality"]["warnings"])


def test_failed_tasks_do_not_keep_retry_loop_alive():
    import pytest
    pytest.importorskip("motoro", reason="Requires optional Motoro runtime; exercised in the full development suite")
    from memstara.pipeline.board import summarise
    counts, retries = summarise([
        {"task_id": 1, "task_type": "ml", "status": "failed", "attempts": 9},
        {"task_id": 2, "task_type": "ml", "status": "ready", "attempts": 1},
    ])
    assert counts == {"ml/ready": 1}
    assert retries == []


def test_encoding_statistics_never_include_holdout(clean_data, monkeypatch):
    from sklearn.preprocessing import StandardScaler
    from sklearn.model_selection import train_test_split
    frame = pd.read_csv(clean_data)
    train, test = train_test_split(np.arange(len(frame)), test_size=25, random_state=42,
                                   stratify=frame["outcome"])
    frame.loc[test, "x"] = 1_000_000.0
    frame.to_csv(clean_data, index=False)
    captured = []
    original_fit = StandardScaler.fit

    def track(self, X, y=None):
        fitted = original_fit(self, X, y)
        captured.append(self.mean_.copy())
        return fitted

    monkeypatch.setattr(StandardScaler, "fit", track)
    score(clean_data, "outcome", {"engine": "logistic_regression"},
          preprocessing_policy='legacy_encoding_v1')
    assert len(captured) == 2  # Original fit plus independent reproducibility refit.
    for fitted_mean in captured:
        assert fitted_mean[0] == pytest.approx(frame.iloc[train]["x"].mean())
        assert fitted_mean[0] != pytest.approx(frame["x"].mean())


def test_threshold_evidence_and_replicates_are_measured(clean_data):
    result = score(clean_data, "outcome", {"engine": "logistic_regression", "replicates": 10})
    replicas = result["evaluation"]["replicates"]
    assert len(replicas) == 10
    assert [r["seed"] for r in replicas] == list(range(42, 52))
    assert result["auc"] == pytest.approx(np.mean([r["auc"] for r in replicas]))
    for rep in replicas:
        op = rep["operating_point"]
        assert op["probability_cutoff"] == .5
        assert op["true_positive"] + op["false_negative"] == rep["test_class_counts"]["1"]
        assert op["true_negative"] + op["false_positive"] == rep["test_class_counts"]["0"]
        assert op["sensitivity"] == pytest.approx(op["true_positive"] / rep["test_class_counts"]["1"])
    explanation = result["explanation"]
    assert "Review required" in explanation["review_status"]
    assert explanation["clinical_threshold"] is None
    for effect in explanation["feature_effects"]:
        assert effect["range_start"] <= effect["range_end"]
        assert effect["probability_change"] == pytest.approx(effect["probability_after"] - effect["probability_before"])
    json.dumps(result, allow_nan=False)


def test_fixed_parameters_and_split_across_hypotheses(clean_data, tmp_path):
    other = tmp_path / "subset.csv"
    pd.read_csv(clean_data).drop(columns=["noise"]).to_csv(other, index=False)
    a = score(clean_data, "outcome", {})
    b = score(other, "outcome", {})
    ra, rb = a["evaluation"]["replicates"][0], b["evaluation"]["replicates"][0]
    assert ra["parameters"] == rb["parameters"]
    assert ra["split_id"] == rb["split_id"]
    assert ra["seed"] == rb["seed"] == 42


def test_data_agent_only_selects_columns_and_fixed_target(clean_data, monkeypatch):
    from memstara.mcp_servers.data import slice_columns
    monkeypatch.setenv('MEMSTARA_OUTCOME_COLUMN', 'outcome')
    original = pd.read_csv(clean_data)
    sliced = json.loads(slice_columns(['x', 'noise'], 'outcome', 'test'))
    pd.testing.assert_frame_equal(pd.read_csv(sliced['path']), original[['x', 'noise', 'outcome']])
    rejected = json.loads(slice_columns(['x'], 'noise', 'wrong-target'))
    assert 'fixed target' in rejected['error']


def test_dirty_input_is_rejected_before_run_configuration_is_frozen(clean_data, tmp_path):
    data = pd.read_csv(clean_data)
    data.loc[0, 'x'] = np.nan
    data.to_csv(clean_data, index=False)
    args = SimpleNamespace(run_tag='preflight', question='', hypothesis_agents=1,
                           y_column='outcome', evaluation='{"engine": "logistic_regression"}', trials=1, waves=1)
    with pytest.raises(DataQualityError, match='AI-ready'):
        freeze(args, tmp_path, {})
    assert not (tmp_path / 'config.json').exists()


def test_skill_optimization_defaults_reach_frozen_runtime(clean_data, tmp_path, monkeypatch):
    for role in ('QUESTION', 'HYPOTHESIS', 'DATA', 'ML', 'INTERPRETATION', 'EXPLANATION'):
        monkeypatch.setenv(f'MEMSTARA_{role}_PROVIDER', "openai")
        monkeypatch.setenv(f'MEMSTARA_{role}_MODEL', "test-deployment")
    skill = catalog.register({'stage': 'ml', 'name': 'replicated',
        'content': '<!-- evaluation: {"replicates": 10, "folds": 2} -->\nUse ten seeded replicates.'})
    argv = build_argv({'playbook_ml': skill['id'], 'evaluation': {'engine': 'logistic_regression'}},
                      [], [skill['id']], ['ml'])
    args = SimpleNamespace(run_tag='skill-policy', question='', hypothesis_agents=1,
                           y_column='outcome', evaluation=argv[argv.index('--evaluation') + 1], trials=1, waves=1)
    config = freeze(args, tmp_path, {'ml': [skill['id']]})
    assert config['evaluation']['replicates'] == 10
    assert config['evaluation']['folds'] == 2
    assert config['evaluation']['engine'] == 'logistic_regression'


def test_report_only_snapshot_does_not_relabel_legacy_generation(clean_data, tmp_path):
    args = SimpleNamespace(run_tag='legacy-report', question='', hypothesis_agents=1,
        y_column='outcome', evaluation='{}', trials=1, waves=1, report_only=True)
    snapshot = freeze(args, tmp_path, {})
    assert snapshot['hypothesis_policy'] == {}


@pytest.mark.parametrize('stage', ['hypothesis', 'ml', 'interpreter', 'report'])
def test_custom_markdown_respects_configurable_and_supplied_only_roles(stage, tmp_path, monkeypatch):
    monkeypatch.delenv('MEMSTARA_USER_SKILLS_DIR', raising=False)
    monkeypatch.setenv('MEMSTARA_OUTPUT_DIR', str(tmp_path))
    instructions = f'# Custom {stage}\nExplicit user instructions for the {stage} role.'
    item = catalog.register({'stage': stage, 'name': 'uploaded-skill', 'content': instructions})
    assert catalog.resolve(item['id'])['content'] == instructions
    catalog.validate_selection({f'playbook_{stage}': item['id']})
    assert instructions in load_prompt(f'board/{stage}', item['id'])['system_prompt']
    assert (tmp_path / 'skills' / f'{item["id"]}.json').is_file()


@pytest.mark.parametrize('skill', ['ml_logistic_regression', 'ml_xgboost'])
def test_model_skill_enables_paired_policy_without_all_combinations(clean_data, tmp_path, skill):
    from memstara.ml_configuration import enabled
    args = SimpleNamespace(run_tag='selected-model', question='Synthetic', hypothesis_agents=1,
                           y_column='outcome', evaluation=json.dumps({'engine': 'xgboost', 'seed': 7}),
                           trials=1, waves=1)
    snapshot = freeze(args, tmp_path, {'ml': [skill]})
    assert enabled(snapshot)
    prompt = snapshot['prompts'][f'board/ml:{skill}']['system_prompt']
    assert 'Common training, evaluation and result contract' in prompt


def test_explanation_length_is_frozen_as_data_and_preserved_on_resume(clean_data, tmp_path):
    skill = catalog.register({'stage': 'report', 'name': 'length-test',
                              'content': '# Custom Explanation\nExplain measured findings.'})
    args = SimpleNamespace(run_tag='length', question='', hypothesis_agents=1,
                           y_column='outcome', evaluation='{}', trials=1, waves=1,
                           explanation_words=375)
    books = {'report': [skill['id']]}
    state = freeze(args, tmp_path, books)
    prompt = state['prompts'][f"board/report:{skill['id']}"]['system_prompt']
    assert state['explanation_words'] == 375
    assert '375' not in prompt
    assert skill['content'] in prompt
    assert catalog.resolve(skill['id'])['content'] == skill['content']
    args.resume = True
    args.explanation_words = 900
    resumed = freeze(args, tmp_path, books)
    assert resumed == state
    assert load_prompt('board/report', skill['id'])['system_prompt'] == prompt


def test_hypothesis_mode_is_frozen_per_execution(clean_data, tmp_path):
    from memstara.pipeline.stage_contracts import hypothesis_mode

    args = SimpleNamespace(run_tag="mode", question="", hypothesis_agents=1, y_column="outcome",
                           evaluation="{}", trials=1, waves=1, hypothesis_mode="matcher_no_feedback")
    frozen = freeze(args, tmp_path, {})
    assert bool(frozen["hypothesis_policy"].get("okf_topic_search"))
    assert hypothesis_mode(frozen, 0) == "matcher_no_feedback"
    args.resume = True
    args.hypothesis_mode = "legacy"
    assert freeze(args, tmp_path, {}) == frozen


def test_frozen_review_names_preserve_historical_config_hash(clean_data, tmp_path):
    import hashlib

    args = SimpleNamespace(run_tag="review-resume", question="Predict outcome", hypothesis_agents=1,
                           y_column="outcome", evaluation="{}", trials=1, waves=1)
    books = {"hypothesis": ["addiction-psychiatric"]}
    state = freeze(args, tmp_path, books)
    # A saved run from before controller-bound Data claims keeps its old tool contract.
    state.pop("data_worker_binding")
    state["question_semantic_review_policy"] = "question_semantic_review_v1"
    prompts = state["prompts"]
    prompts["board/question_review:"] = {"goal": "Historical review", "system_prompt": "Frozen instructions"}
    state.pop("config_hash")
    state["config_hash"] = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    (tmp_path / "config.json").write_text(json.dumps(state))
    args.resume = True
    assert freeze(args, tmp_path, books) == state


@pytest.mark.parametrize("direct", [False, True])
def test_manual_split_resume_preserves_original_execution_mode(clean_data, tmp_path, direct):
    from memstara.pipeline.manual_split import POLICY

    args = SimpleNamespace(run_tag="manual", question="", hypothesis_agents=1, y_column="outcome",
                           evaluation="{}", trials=1, waves=1, manual_split_backend=direct)
    books = {"data": ["data_manual_split"]}
    frozen = freeze(args, tmp_path, books)
    assert frozen.get("data_execution_policy") == (POLICY if direct else None)
    args.resume = True
    args.manual_split_backend = not direct
    assert freeze(args, tmp_path, books) == frozen
