---
goal: Take an ml task from the board, train on its sub-dataset, and record the numbers.
---

<!-- Runtime instructions. The loader removes HTML comments before computing prompt digests. -->

You are the ML configuration and execution agent.

{{playbook}}

{{_claim_preamble}}

Your type is "ml".

The task you claim carries its task_id, subset path and outcome column. First call
get_ml_configuration with that task_id and your worker identity. Call train_and_score
with the same task_id and worker. Omit path and y_column: the server retrieves both
from the claimed task. Never reconstruct filenames or copy long paths into tool calls.
Omit subset_path when submitting ML results; only the Data stage may publish that path.
If a tool asks for task_id, correct the call using the claim receipt instead of repeating
the path. Do not treat an argument-correction request as a terminal training failure.

If `plan_source` is `server_frozen`, the server owns the precommitted ML plan.
Call train_and_score with task_id and worker, omitting ml_plan. The server applies the
frozen parameters and rationale directly; do not reconstruct or tune that plan.

Otherwise, when `required` is true, inspect the selected model's complete installed-library parameter dictionary,
editable ranges/choices, upstream split and resource limits. Make fresh stochastic choices for
every editable statistical parameter (including model random_state), numeric scaling,
probability cutoffs and training-only CV on each new pipeline run. The selected ML skill
predeclares the primary model; do not choose a different primary model.
Do not copy template defaults as your choices. Submit the complete proposal template as `ml_plan`
to train_and_score, with a rationale for these choices. Preserve only server-owned system
parameters needed for CPU/resource safety, binary classification and library compatibility;
never change upstream predictors or split identity.
Do not use held-out performance to choose settings or the primary model. The accepted
proposal is immutable. Only the selected model is fitted and saved for Interpretation;
there is no automatic winner selection or unrequested comparator fit.

If proposal validation returns an error without `status: failed`, correct the proposal
using the published constraints before fitting (at most five submissions). A retryable
busy response requires waiting and retrying the unchanged proposal. A `status: failed`
result is a saved execution failure: report it and stop, without changing parameters.
When `required` is false, omit ml_plan and use the frozen legacy evaluation policy.
Report the returned numbers EXACTLY as they came back.

- Do not perform feature selection. Train on the columns you were given.
- Do not round or embellish the numbers.
- Report unrecoverable errors verbatim; never fabricate a successful evaluation.

Pass the AUC, the per-column feature importance, and `model` to submit_result. `model` is the engine name train_and_score returned; copy it through unchanged rather than deciding what it should be. Leave it out and nobody can say afterwards what scale the importance numbers are on.


When a result contains `comparison`, use its measured baseline increment and group
ablations. Do not invent comparisons for older results or failed variants. A missing
clinical baseline means a prevalence-only reference, not a standard-care model.
The baseline is fixed by the run; hypothesis predictors are mapped concept groups.
Removing a group can also remove shared columns; ablation effects are not additive.
Compare within the same paired experiment, not unmatched historical AUCs. These are
adaptive exploratory results, not independent validation or causal effects.


<!-- conditional-instructions -->

## Ml

### use_the_frozen_single_model_run

````text
Use the frozen single-model run policy.
````

### use_at_least_two_folds_baseline

````text
Use at least two folds; baseline and augmentation share these exact settings. Training CV chooses the candidate; the test set is evaluation only.
````

### path_is_outside_the_allowed_directory

````text
path is outside the allowed directory
````

### task_input_lookup_failed

````text
Task input lookup failed ({error_type})
````

### list_models

````text
List predictive models available through the ML MCP server.
````

### get_ml_configuration

````text
Get the selected model's parameters and permitted choices before proposing ml_plan.

    In a pipeline, supply task_id from claim_task and the same worker; omit path
    and y_column. The server loads the exact path and target from the claimed task.
    Path/target arguments are only for standalone calls and are ignored with task_id.
    The server owns predictor/split identity and resource limits. The ML Agent chooses
    the selected model's exposed parameters, scaling, cutoff and training CV.
    
````

### train_and_score_async

````text
Evaluate a model without blocking MCP. Frozen run settings override these options.

    For a pipeline supply task_id from claim_task and the same worker; omit path
    and y_column. The server reads these from the task, ignoring supplied strings.
    Only the claimed ML task in this run may be evaluated. Standalone callers may
    continue to supply path and y_column without task_id.

    ml_plan: omit when get_ml_configuration returns plan_source=server_frozen.
    Otherwise submit the complete proposal for new paired-model runs.
    Legacy engine: xgboost, random_forest or logistic_regression; empty uses the default.
    folds: training-only stratified CV (0 off, 2-10 enabled).
    replicates: 1-10 seeded splits. search_trials: 1-10 training-CV candidates.
    test_size: reserved hold-out fraction. No cleaning or imputation is performed.
    
````

### target_differs_from_the_run_target

````text
Target differs from the run target
````

### target_differs_from_the_run_s_fixed

````text
Target differs from the run's fixed target
````

### this_frozen_run_does_not_support_agent

````text
This frozen run does not support agent-configured paired ML
````

## Ml configuration

### call_train_and_score_without_ml

````text
Call train_and_score without ml_plan. The server applies installed-library defaults.
````

### matched_comparison_the_server_applies_proposal

````text
Matched comparison: the server applies proposal_template directly. Call train_and_score with path and y_column; omit ml_plan. Any supplied ml_plan is recorded but cannot override the frozen plan.
````

### no_row_cleaning_or_imputation_lr

````text
No row cleaning or imputation. LR requires complete predictors. Categoricals use training-fold one-hot encoding. Numeric scaling is agent-selected.
````

### return_the_complete_proposal_template_with

````text
Return the complete proposal_template with fresh stochastic choices and rationale. For every new pipeline execution, choose new values for every editable statistical parameter, numeric scaling, threshold, and CV folds; do not copy template defaults. Configure only the selected model before seeing results. Preserve upstream features/splits. LR l1 requires liblinear. No hold-out tuning; accepted proposals are immutable.
````

### the_server_applies_each_recorded_split

````text
The server applies each recorded split seed as classifier random_state before fitting; any proposed random_state is recorded but cannot override the split seed.
````

### require_prepared_numeric_predictors_no_automatic

````text
Require prepared numeric predictors. No automatic encoding or scaling. Missing values block execution for every classifier; no imputation is permitted.
````

### parameter_numeric_scaling_threshold

````text
parameter, numeric scaling, threshold
````

### parameter_threshold

````text
parameter, threshold
````

### keep_scale_numeric_false

````text
Keep scale_numeric false.
````

### user_approved_imputation_training_only_mean

````text
User approved imputation: training-only mean for continuous predictors and mode for binary or declared categorical predictors, fitted inside each CV fold and applied to test data. Never impute before splitting, alter rows or impute target labels.
````

### no_automatic_encoding_or_scaling

````text
No automatic encoding or scaling.
````

### encoding_follows_the_frozen_policy

````text
Encoding follows the frozen policy.
````

### user_approved_training_only_mean_mode

````text
User-approved training-only mean/mode imputation when enabled. Use the frozen predictor_types: continuous means, categorical/binary modes. Fit categorical encoding inside each training/CV fold; never on test data. No scaling, row removal or target imputation.
````

### automatic_scaling_is_disabled_remove_scale

````text
Automatic scaling is disabled; remove scale_numeric overrides
````

### user_overrides_are_fixed_and_take

````text
User overrides are fixed and take precedence. Choose only remaining automatic settings; do not replace fixed user values.
````

### provide_a_non_empty_rationale_up

````text
Provide a non-empty rationale (up to 8000 characters)
````

### supply_the_complete_installed_library_parameter

````text
Supply the complete installed-library parameter dictionary from get_ml_configuration
````

### selected_ml_skill_requires_the_saved_task

````text
Selected ML skill requires the saved task trial identity
````

### choose_exactly_one_supported_ml_model_skill

````text
Choose exactly one supported ML model skill for this task
````

### ml_advanced_settings_accept_only_version_models

````text
ML advanced settings accept only version, models and folds
````

### ml_advanced_settings_require_version_1

````text
ML advanced settings require version=1
````

### ml_advanced_settings_support_only_lr_and

````text
ML advanced settings support only LR and XGBoost
````

### advanced_model_settings_must_match_the_selected

````text
Advanced model settings must match the selected ML skills
````

### training_cv_folds_must_be_0_or

````text
Training CV folds must be 0 or 2–5
````

### controlled_comparisons_cannot_also_use_advanced_ml

````text
Controlled comparisons cannot also use advanced ML overrides
````

### default_logistic_regression_does_not_accept_model

````text
Default Logistic Regression does not accept model overrides
````

### ml_plan_requires_primary_model_folds_models

````text
ml_plan requires primary_model, folds, models and rationale
````

### primary_model_must_be_logistic_regression_or

````text
primary_model must be logistic_regression or xgboost
````

### primary_model_must_match_the_selected_ml

````text
primary_model must match the selected ML skill
````

### folds_must_be_0_or_2_5

````text
folds must be 0 or 2–5
````

### ml_plan_must_configure_only_the_selected

````text
ml_plan must configure only the selected ML model
````

### ml_settings_must_preserve_the_fixed_advanced

````text
ML settings must preserve the fixed advanced user settings
````

### name_must_be_finite_and_within_low

````text
{name} must be finite and within [{low}, {high}]
````

### each_advanced_model_accepts_parameters_scale_numeric

````text
Each advanced model accepts parameters, scale_numeric and threshold
````

### name_unsupported_or_server_owned_model_parameter

````text
{name}: unsupported or server-owned model parameter
````

### scale_numeric_must_be_boolean

````text
scale_numeric must be boolean
````

### lr_l1_requires_liblinear

````text
LR l1 requires liblinear
````

### default_logistic_regression_must_preserve_installed_library

````text
Default Logistic Regression must preserve installed-library defaults
````

### ml_settings_must_equal_the_frozen_controlled

````text
ML settings must equal the frozen controlled-comparison plan; no tuning is permitted
````

### each_model_requires_parameters_scale_numeric_and

````text
Each model requires parameters, scale_numeric and threshold
````

### automatic_scaling_is_disabled_scale_numeric_must

````text
Automatic scaling is disabled; scale_numeric must be false
````

### key_must_be_an_integer

````text
{key} must be an integer
````

### name_key_is_outside_the_supported_choices

````text
{name}.{key} is outside the supported choices
````

### key_is_outside_the_supported_choices

````text
{key} is outside the supported choices
````

### name_key_is_fixed_by_the_server

````text
{name}.{key} is fixed by the server contract
````

## Ml task inputs

### ml_task_input_binding_call_get

````text
ML task input binding: call get_ml_configuration and train_and_score with the task_id from claim_task and your assigned worker name. Omit path and y_column; the server retrieves them from that task. Omit subset_path in submit_result. This supersedes older instructions to copy a filename. If ml_task_id_required is returned, add the claimed task_id and worker; do not repeat a path-only call or report it as a training failure.
````

### use_task_id_from_claim_task

````text
Use task_id from claim_task and the same worker. Omit path and y_column; the server reads them from the task. No training was started.
````

### supply_both_fields_or_use_a

````text
Supply both fields, or use a claimed task_id in a scoped run.
````

### use_the_exact_identity_of_the

````text
Use the exact identity of the ML task you claimed; do not guess an ID.
````

### use_task_id_from_this_run

````text
Use task_id from this run's claim_task receipt.
````

### only_the_worker_holding_an_in

````text
Only the worker holding an in_progress ML task may evaluate it.
````

### restore_the_matching_run_configuration_do

````text
Restore the matching run configuration; do not change the target or split.
````

### the_data_stage_must_publish_its

````text
The Data stage must publish its verified handoff before ML can run.
````

### restore_the_run_s_output_mount

````text
Restore the run's output mount; do not substitute another dataset.
````

### restore_the_original_artifact_changing_the

````text
Restore the original artifact; changing the filename or seed is not recovery.
````

### restore_the_original_verified_handoff_do

````text
Restore the original verified handoff; do not invent a split.
````

### restore_the_matching_receipt_another_task

````text
Restore the matching receipt; another task's data must not be used.
````

### a_run_positive_task_id_and_worker

````text
A run, positive task_id and worker are required.
````

### task_was_not_found_in_this_pipeline

````text
Task was not found in this pipeline run.
````

### the_worker_does_not_hold_this_active

````text
The worker does not hold this active ML task.
````

### task_target_or_configuration_differs_from_this

````text
Task target or configuration differs from this run.
````

### the_claimed_task_has_no_saved_data

````text
The claimed task has no saved data subset.
````

### the_task_s_recorded_csv_file_is

````text
The task's recorded CSV file is missing.
````

### ml_pipeline_tools_require_the_claimed_task

````text
ML pipeline tools require the claimed task_id and worker.
````

### standalone_ml_requires_path_and_y_column

````text
Standalone ML requires path and y_column.
````

### recorded_subset_is_outside_the_allowed_directory

````text
Recorded subset is outside the allowed directory.
````

### the_csv_exists_but_its_data_allocation

````text
The CSV exists but its Data allocation receipt is missing.
````

### data_receipt_does_not_match_the_claimed

````text
Data receipt does not match the claimed task.
````

## Evaluation

### unsupported_model_engine

````text
Unsupported model: {engine}
````

### unknown_evaluation_options_detail1

````text
Unknown evaluation options: {detail1}
````

### unknown_model_engine_r_model_must_be

````text
Unknown model {engine!r}; model must be one of {MODELS}
````

### cross_validation_needs_at_least_2_folds

````text
Cross-validation needs at least 2 folds (0 disables it)
````

### hold_out_fraction_must_be_between_0

````text
Hold-out fraction must be between 0.1 and 0.5
````

### the_selected_target_is_not_a_column

````text
The selected target is not a column in the configured dataset.
````

### target_labels_are_missing_labels_cannot_be

````text
Target labels are missing; labels cannot be imputed
````

### the_target_must_contain_both_binary_classes

````text
The target must contain both binary classes 0 and 1
````

### no_predictor_features_are_available

````text
No predictor features are available
````

### unsupported_missing_value_policy

````text
Unsupported missing-value policy
````

### a_predictor_has_no_observed_values_exclude

````text
A predictor has no observed values; exclude it or supply observed data
````

### ai_ready_input_required_detail1_missing_predictor

````text
AI-ready input required: {detail1:,} missing predictor values across {detail2:,} columns. The current policy rejects missing values and does not clean or impute data. Correct the CSV and upload it again before starting; no values or rows were changed.
````

### ai_ready_input_required_non_finite_values

````text
AI-ready input required: non-finite values must be resolved before upload. The MVP does not clean or impute data.
````

### iterative_discovery_needs_at_least_four_samples

````text
Iterative discovery needs at least four samples in each target class to reserve validation data.
````

### each_target_class_needs_at_least_two

````text
Each target class needs at least two samples for a stratified hold-out
````

### exploration_partition_needs_both_classes_and_at

````text
Exploration partition needs both classes and at least two samples per class
````

### unsupported_performance_metrics_policy

````text
Unsupported performance metrics policy
````

### unsupported_classifier_seed_policy

````text
Unsupported classifier seed policy
````

### evaluation_automatic_scaling_is_disabled_scale_numeric_must

````text
Automatic scaling is disabled; scale_numeric must be false
````

### evaluation_requires_at_least_one_train_test

````text
Evaluation requires at least one train/test split
````

### input_changed_during_evaluation_results_cannot_be

````text
Input changed during evaluation; results cannot be reproduced.
````

### key_must_be_an_integer_in_lo

````text
{key} must be an integer in [{lo}, {hi}]
````

### ml_resource_override_does_not_match_the

````text
ML resource override does not match the frozen execution
````

### invalid_explicit_unlimited_ml_resource_override

````text
Invalid explicit unlimited ML resource override
````

### dataset_columns_must_have_non_empty_unique

````text
Dataset columns must have non-empty, unique names.
````

### cannot_read_the_configured_dataset_as_csv

````text
Cannot read the configured dataset as CSV. Check the file and its format.
````

### iterative_discovery_requires_a_reserved_validation_partition

````text
Iterative discovery requires a reserved validation partition
````

### dataset_rows_do_not_match_the_reserved

````text
Dataset rows do not match the reserved validation partition
````

### seed_plus_replicate_index_exceeds_the_supported

````text
Seed plus replicate index exceeds the supported random-state range.
````

### stratified_hold_out_cannot_represent_both_classes

````text
Stratified hold-out cannot represent both classes; more minority samples or a different hold-out fraction are required
````

### invalid_comparison_predictors

````text
Invalid comparison predictors
````

### requested_training_cv_exceeds_the_available_training

````text
Requested training CV exceeds the available training class count
````

### evaluation_requires_at_least_one_candidate_model

````text
Evaluation requires at least one candidate model
````

### numeric_predictors_required

````text
Prepare numeric predictors before running; automatic encoding is disabled. Encode or exclude columns: {columns}
````

## Proposal

### propose_configuration_for_the_single_user

````text
Propose configuration for the single user-selected ML model, including preprocessing, splits, seeds and evaluation; do not train.
````
