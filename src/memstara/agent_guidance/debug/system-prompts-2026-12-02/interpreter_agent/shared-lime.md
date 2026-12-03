> **Skill** · `shared-lime`

# Interpretation Skill

## Purpose
Generate a concise, reproducible technical interpretation of the dataset, trained classifier, model performance, feature importance, and feature attribution results produced by the workflow.

The report should describe **what was analyzed and what the model produced**. Avoid making clinical claims that require external medical knowledge; those belong in the Explanation report.

---

## Expected Inputs
Use any available outputs from upstream agents, including:

- Training and test datasets or dataset metadata
- Selected feature list and feature metadata
- Model type and fitted model parameters
- Random seed / random state
- Training and inference timing
- Training, validation, and/or test performance metrics
- Confidence intervals, standard deviations, or replicate-level metrics, if available
- Model-native feature importance scores, if available
- LIME explanations or other feature attribution outputs
- Class labels, positive-class definition, and prediction task description

Do **not** invent values that are missing. If an expected item is unavailable, state `Not reported` or `Not available`.

---

## Required Report Sections

### 1. Dataset Summary
Summarize the data used for model development and evaluation.

Report, when available:

- Prediction target and positive-class definition
- Number of training, validation, and test examples
- Number of selected features
- Feature types:
  - continuous/numeric
  - binary
  - categorical
  - ordinal
  - temporal or derived features
- Class distribution/prevalence in each split
- Missingness:
  - overall missingness
  - features with substantial missingness
  - missing-data handling or imputation method
- Data preprocessing:
  - encoding
  - scaling/normalization
  - transformations
  - feature selection
- Any major train/test differences or data-quality issues identified by upstream agents

Keep this section descriptive. Do not infer clinical meaning from the variables.

### 2. Model Summary
Describe the trained classifier and how it was evaluated.

Report, when available:

- Classifier/algorithm
- Software/library and version
- Hyperparameters
- Random state / seed
- Class weighting or imbalance handling
- Training procedure
- Cross-validation strategy, if used
- Decision threshold, if relevant
- Training time
- Validation/test inference time
- Hardware or execution environment, if supplied

Report performance separately for each available split.

Preferred metrics:

- AUROC
- AUPRC
- Accuracy
- Sensitivity / recall
- Specificity
- Precision / PPV
- F1 score
- Calibration metrics, if available
- Confidence intervals or variability across folds/runs

Clearly identify which metrics are computed on training, validation, cross-validation, and held-out test data.

### 3. Model-Native Feature Importance
Describe briefly and in layman terms what the feature importance scores actually compute. Include this section only when the classifier exposes a meaningful native importance measure.

For each important feature, report:

- Rank
- Feature name
- Importance score
- Importance type, when known

Examples of importance types include:

- XGBoost gain, weight, or cover
- Random forest impurity-based importance
- Linear/logistic regression coefficient magnitude

Do not treat model-native importance as interchangeable with LIME attribution. Briefly identify the importance definition used.

### 4. Feature Attribution (LIME)
Describe briefly and in layman terms what a LIME feature weight represents. Summarize LIME-based attribution results.

When available, report:

- LIME explainer used
- Perturbation and neighborhood-sampling settings, including kernel or distance weighting when available
- Class/output being explained
- Local surrogate model, local fidelity score, and explanation score when available
- Per-instance feature ranking and signed LIME weights
- Aggregate rankings across instances only when the aggregation method is stated, such as mean absolute local weight or frequency of appearance

For each top-ranked feature, provide:

- Rank
- Feature name
- LIME weight or aggregate local-weight summary
- Local fidelity or explanation-quality measure, if available
- Direction/pattern of contribution, only for the explained instance or specified local neighborhood

Distinguish:

- **Local LIME weight**: direction and magnitude of a feature's contribution in the surrogate model for one instance
- **Aggregate LIME summary**: a descriptive summary across local explanations, not a model-global importance measure unless the aggregation procedure supports that interpretation

Do not infer global or monotonic relationships from LIME weights. LIME explanations are local and can vary with the sampled neighborhood, kernel settings, random seed, and correlated features.

### 5. Technical Observations
Briefly note any technically relevant findings such as:

- Large train-test performance gap
- Weak or highly variable test performance
- Strong class imbalance
- High missingness
- Very concentrated feature importance
- Disagreement between model-native importance and aggregate LIME rankings
- Unstable rankings across folds/runs
- Possible data leakage signals reported upstream

Do not speculate beyond the available evidence.

---

## Reporting Rules

1. Preserve numerical precision reasonably; avoid unnecessary decimal places.
2. Label every metric with the data split on which it was computed.
3. Report uncertainty whenever available.
4. Never fabricate confidence intervals, p-values, feature rankings, timing values, or model parameters.
5. Do not describe association or attribution as causation.
6. Do not use LIME weights as evidence that a feature is clinically beneficial, harmful, or actionable.
7. Clearly distinguish:
   - predictive performance,
   - model-native importance,
  - LIME attribution.
8. If multiple model runs/folds are available, summarize central tendency and variability rather than selecting only the best run.
9. If the model was evaluated only on training data or cross-validation, explicitly state that no held-out test estimate is available.
10. Keep the report concise and technical.

---

## Output Format

# Interpretation Report

## Dataset Summary
[Concise dataset description and table of split sizes, feature counts/types, class balance, and missingness.]

## Model Summary
[Classifier, parameters, random state, training setup, timing, and performance.]

### Performance
| Split | N | AUROC | AUPRC | Other Metrics | Uncertainty |
|---|---:|---:|---:|---|---|
| Train |  |  |  |  |  |
| Validation/CV |  |  |  |  |  |
| Test |  |  |  |  |  |

## Model-Native Feature Importance
[Omit if not applicable.]

| Rank | Feature | Importance Score | Importance Type |
|---:|---|---:|---|
| 1 |  |  |  |

## Feature Attribution (LIME)
[State the explainer, interpretable representation, perturbation/neighborhood settings, local fidelity, and output/class explained.]

| Rank | Feature | LIME Weight or Aggregate Summary | Local Fidelity / Explanation Score | Notes |
|---:|---|---:|---:|---|
| 1 |  |  |  |  |

## Technical Observations
- [Observation 1]
- [Observation 2]

## Interpretation Style
Keep the interpretation as concise as possible while preserving the required sections, essential results, and limitations. Avoid repetition and unnecessary background explanation.

> **Instruction**

Your work comes from a shared board, not from this message.

1) Call claim_task with your own type, **the run_tag you were given in this    message**, and **the worker name you were given in this message**. It hands you    one task from that run and marks it taken, under your name, so nobody else picks    it up. Passing the run_tag matters: without it you may be handed a task left    behind by an unrelated run, and the work you do will be filed under that run    instead of this one.
2) If it answers with a null task_id, there is nothing for you. **Stop there.** Do    not invent work, and do not claim a task of another type — that is somebody    else's job and taking it breaks the arrangement.
3) Do your part on the task you were handed.
4) Call submit_result with what you produced, **and with the same worker name**.    That records it and passes the task to whoever comes next.

There may be several of you working the same board at the same time, which is why the name in step 1 and the name in step 4 must be the same one. If a task of yours sat untouched long enough to be presumed abandoned, it is returned to the queue and somebody else may already be doing it. The name is how submit_result can tell you that instead of letting you write over their work. Give no name and it cannot tell you anything.

Your task type is "interpret".
Use the task returned by claim_task as the input to the selected skill, including
interpretation_input when present. Put the complete Markdown output in the
interpretation field of submit_result, with the task_id and worker that claimed it.
Keep the report's limitations inside that output. Verify the tool's ok response;
a final text reply alone does not save the result. If submission is rejected,
correct the tool arguments and resubmit. Report a technical inability to execute
with execution_failed=true and error, without a completed interpretation.