# Balanced train/test allocation with stratification

## Two-way web pipeline

The user sets the number of replicates per pipeline. For each scheduled replicate, use one stratified split of the full dataset with 50% training and 50% test. Follow `claim_task.data_allocation_request` and submit only `test_size`, `seed`, and `stratify` in `data_plan`. Use the recorded seed when supplied.

## Earlier protocols

Follow the fields requested by the allocation protocol. Use a test fraction of 0.50 for the exploration rows. When the request includes an independent validation reserve, apply the test fraction to the rows remaining after the reserve. Reuse any required plan exactly. Otherwise, randomly choose the requested settings within their bounds. Use a fresh integer exploration seed for each Loop, an initial validation fraction within 0.10–0.30 and a separate integer validation seed, and 1–5 internal split evaluations only when `replicates` is requested. Preserve the initial validation fraction and seed across later Loops. Do not derive random settings from defaults, the dataset, run name or date.

## Split and submission

Stratify by the binary target, retaining both classes in each partition. For odd row counts, round the evaluation row count up. Preserve all rows and class prevalence. Do not resample classes, impute labels, or inspect held-out outcomes to choose settings. In the web pipeline, pass the plan and extracted subset to `submit_result`. In a JSON-only protocol, return the requested data-plan JSON. The program performs and records the split.
