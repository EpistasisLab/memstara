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
