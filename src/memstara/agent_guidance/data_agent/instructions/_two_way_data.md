## Two-way stratified allocation

For `two_way_stratified_v1`, each scheduled replicate uses one stratified train/test split of the entire registered dataset. Use the partition sizes specified by the selected skill. Preserve all rows without class resampling. Do not inspect held-out outcomes to choose settings.

The allocation fields for this policy are `test_size`, `seed`, and `stratify`. The backend performs the split, records row membership, and passes the allocation to ML.

This policy supersedes any playbook instructions for a separate validation reserve or additional inner ML replicates. Cross-validation, if used, stays within the training rows. There is no final reserve evaluation or final refit.
