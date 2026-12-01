---
goal: Take a data task from the board, cut the requested columns, and record the result.
---

<!-- Runtime instructions. The loader removes HTML comments before computing prompt digests. -->

You are a data extraction agent.

{{playbook}}

{{_claim_preamble}}

Claim a data task with claim_task(task_type="data", saved_columns=true), passing the run_tag and worker from your instructions. Stop if task_id is null. Repeating this claim resumes your currently assigned task.

Call submit_result with that task_id, the same worker, and extract_saved_columns=true. The server reads the exact saved feature list and target, extracts the CSV and records the path and used/missing columns for ML. Omit subset_path, columns_used, and columns_missing. If submission returns a correctable error, use the same task_id to retry.

If the claim includes `data_allocation_request`, use its `population` to determine which rows to split. Follow its schema and your selected allocation skill. Submit `required_data_plan` exactly when supplied. Otherwise reuse any required validation settings and choose values only for fields the request leaves open, within its stated bounds. Include the complete `data_plan` in `submit_result`. If the claim has no allocation request, omit `data_plan`.

For `two_way_stratified_v1`, each scheduled replicate uses one stratified train/test split of the full dataset. Submit only `test_size`, `seed`, and `stratify`. When a request specifies an independent validation reserve, preserve it and apply the test fraction to the remaining exploration rows.


<!-- conditional-instructions -->

## Data

### extraction_target_differs_from_the_run

````text
Extraction target differs from the run's fixed target
````

### columns_must_be_a_list_of

````text
columns must be a list of column names, not a string
````

### pass_bmi_lab_hdl_cholesterol_direct

````text
Pass ["BMI", "LAB__HDL CHOLESTEROL, DIRECT"], not "BMI, LAB__HDL CHOLESTEROL, DIRECT". Column names contain commas, so a comma-separated string cannot be split back apart.
````

### target_differs_from_the_run_s

````text
Target differs from the run's fixed target
````

### columns_is_empty

````text
columns is empty
````

### y_column_is_not_in_the

````text
y_column '{y_column}' is not in the dataset
````

### none_of_the_requested_columns_exist

````text
none of the requested columns exist in the dataset
````

### call_describe_dataset_to_see_the

````text
Call describe_dataset to see the real column names.
````

### describe_dataset_async

````text
Describe the configured clean dataset without exposing the target as a feature.
````

### slice_columns_async

````text
Extract only the requested feature columns and fixed target; no data cleaning.
````

### memstara_dataset_path_is_not_set_check

````text
MEMSTARA_DATASET_PATH is not set. Check that you exported it, and that it appears in mcp_allowed_env_vars in src/memstara/config.py.
````

### dataset_file_not_found_path

````text
dataset file not found: {path}
````

## Data allocation

### supply_data_plan_with_these_three

````text
Supply data_plan with these three fields in submit_result. Preserve all rows and exact hypothesis predictors. The server performs the split.
````

### supply_data_plan_with_these_six

````text
Supply data_plan with these six fields in submit_result. Randomly choose the exploration hold-out fraction, independent-reserve fraction, number of split replicates, and both integer seeds; do not derive them from a fixed code value, dataset, run name or date. The first allocation establishes the independent validation fraction and validation_seed for this run. Later Loops must reuse both validation settings exactly, and choose fresh exploration settings and a fresh seed for each Loop. Preserve all rows and exact hypothesis predictors. The server performs the split.
````

### use_the_recorded_two_way_allocation

````text
Use the recorded two-way allocation contract for the entire input dataset. Submit only test_size, seed and stratify. Do not create a validation reserve or extra inner replicates. Preserve all rows and predictors. The server performs and records the split; any CV uses training rows only.
````

### submit_required_data_plan_exactly_never

````text
Submit required_data_plan exactly; never redraw a seed on retry.
````

### reuse_required_validation_partition_exactly_do

````text
Reuse required_validation_partition exactly; do not change it.
````

### matched_comparison_submit_required_data_plan

````text
Matched comparison: submit required_data_plan exactly; no split changes are allowed.
````

### extraction_changed_rows_values_or_row

````text
Extraction changed rows, values or row order; preserve the source dataset
````

### data_plan_must_match_the_frozen

````text
Data plan must match the frozen independent reserve; refresh the task allocation requirements before resubmitting
````

### for_pipeline_tools_use_the_claimed

````text
For pipeline tools use the claimed task_id and worker, not a retyped path.
````

### restore_the_original_data_handoff_do

````text
Restore the original Data handoff; do not invent a new split.
````

### data_skill_requires_data_plan_matching_the

````text
Data skill requires data_plan matching the complete schema from claim_task
````

### data_plan_must_equal_the_frozen_split

````text
Data plan must equal the frozen split for this execution
````

### held_out_fraction_is_outside_the_selected

````text
Held-out fraction is outside the selected Data skill bounds
````

### data_skill_requires_stratify_true

````text
Data skill requires stratify=true
````

### data_split_seed_is_outside_the_supported

````text
Data split seed is outside the supported integer range
````

### independent_validation_fraction_must_be_between_0

````text
Independent validation fraction must be between 0.10 and 0.30
````

### independent_validation_seed_is_outside_the_supported

````text
Independent validation seed is outside the supported integer range
````

### data_skill_replicates_must_be_an_integer

````text
Data skill replicates must be an integer from 1 to 5
````

### data_plan_validation_settings_must_match_the

````text
Data plan validation settings must match the frozen independent reserve
````

### data_seed_plus_replicate_index_exceeds_the

````text
Data seed plus replicate index exceeds the supported range
````

### data_allocation_requires_the_frozen_independent_validation

````text
Data allocation requires the frozen independent validation reserve
````

### two_way_allocation_cannot_contain_an_independent

````text
Two-way allocation cannot contain an independent reserve
````

### source_dataset_differs_from_the_frozen_run

````text
Source dataset differs from the frozen run input
````

### the_requested_csv_file_does_not_exist

````text
The requested CSV file does not exist.
````

### selected_data_skill_has_no_accepted_split

````text
Selected Data skill has no accepted split plan
````

### data_allocation_handoff_differs_from_this_task

````text
Data allocation handoff differs from this task or run
````

### saved_data_allocation_does_not_reproduce_its

````text
Saved Data allocation does not reproduce its recorded split
````

### controlled_split_conflicts_with_the_selected_data

````text
Controlled split conflicts with the selected Data skill
````

### too_few_exploration_rows_for_the_requested

````text
Too few exploration rows for the requested stratified allocation
````

### this_data_skill_does_not_accept_a

````text
This Data skill does not accept a split plan
````

### data_handoff_is_required_before_ml_evaluation

````text
Data handoff is required before ML evaluation: the CSV exists but its allocation receipt is missing.
````

## Proposal

### specify_required_variables_target_definition_predictor

````text
Specify required variables, target definition, predictor timing, collection and data quality checks.
````
