# Balanced train/test allocation with stratification

## Two-way web pipeline

The user sets the number of replicates per pipeline. For each scheduled replicate, use one stratified split of the full dataset with 50% training and 50% test. Follow `claim_task.data_allocation_request` and submit only `test_size`, `seed`, and `stratify` in `data_plan`. Use the recorded seed when supplied.


## Split and submission

Stratify by the binary target, retaining both classes in each partition. For odd row counts, round the evaluation row count up. Preserve all rows and class prevalence. Do not resample classes, impute labels, or inspect held-out outcomes to choose settings. In the web pipeline, call `submit_result` with the split plan in `data_plan` and `extract_saved_columns=true`. The server extracts the saved columns and performs the split. In a JSON-only protocol, return the requested data-plan JSON. The program performs and records the split.
