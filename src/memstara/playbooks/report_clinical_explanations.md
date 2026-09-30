# Explanation Skill

## Purpose
Generate a concise, clinically informed explanation of the model results using the technical interpretation, prediction-task context, selected features, model performance, attribution/importance results, and any medical knowledge supplied by upstream agents or the knowledge graph.

The report should explain **whether the model behavior is clinically coherent and how cautiously the results should be interpreted**.

Do not invent clinical facts, evidence, statistical results, or missing model outputs.

---

## Expected Inputs
Use available information from upstream agents, including:

- Prediction task and target definition
- Cohort/population description
- Selected feature list and feature definitions
- Dataset summary
- Model type and performance metrics
- AUROC, AUPRC, confidence intervals, p-values, permutation-test results, or other evidence of predictive performance
- Model-native feature importance
- SHAP rankings and attribution values
- Feature-level directionality or dependence patterns, if available
- Knowledge-graph evidence
- Literature or domain-knowledge summaries supplied by upstream agents
- Known limitations or data-quality issues

When evidence is missing, explicitly state that the conclusion cannot be assessed from the available information.

---

## Required Report Sections

### 1. Overall Clinical Interpretation
Provide a short assessment of whether the overall attribution pattern is clinically coherent for the prediction task.

Address:

- Whether the most influential features are broadly plausible for the target
- Whether the overall pattern agrees with established domain knowledge supplied to the agent
- Whether there are obvious inconsistencies, surprising rankings, or implausible attribution patterns
- Whether the explanation appears clinically interpretable or is dominated by proxies, administrative variables, or difficult-to-interpret features

Use calibrated language such as:

- `consistent with`
- `broadly plausible`
- `partially consistent with`
- `unexpected given`
- `requires cautious interpretation`

Do not claim that model behavior validates a clinical mechanism.

### 2. Predictive Power of Selected Features
Assess how much predictive information appears to be captured by the selected feature set.

Use metrics reported by upstream agents, for example:

- Held-out AUROC
- AUPRC
- Confidence intervals
- Cross-validation estimates
- p-values from label-permutation or other statistical tests
- Performance relative to a baseline
- Performance across repeated runs/folds

Discuss:

- Magnitude of discrimination
- Precision/recall performance where class imbalance matters
- Uncertainty and stability
- Whether test performance is meaningfully above chance or the chosen baseline
- Whether performance generalizes beyond training data

Important rules:

- Prefer held-out or nested-CV estimates over training performance.
- Do not interpret a high training score as evidence of generalization.
- Do not call a feature set "highly predictive" based only on a point estimate when uncertainty or baseline comparisons indicate otherwise.
- If statistical evidence is unavailable, say so rather than inventing significance.

### 3. Key Predictors and Clinical Plausibility
Discuss the most influential features using both model-native importance and SHAP, when available.

For each important feature or group of related features, address:

- Rank and attribution/importance magnitude
- Direction of contribution, only when supported by the attribution analysis
- Whether the ranking is consistent with established medical knowledge supplied by the workflow
- Whether the feature may represent:
  - underlying disease biology
  - disease severity
  - treatment or intervention
  - comorbidity
  - demographic or contextual information
  - healthcare utilization
  - measurement or documentation processes
  - a proxy for another variable

Also identify:

- Clinically important predictors that appear unexpectedly low
- Expected predictors that are absent
- Features that appear unexpectedly high
- Potentially redundant or highly correlated predictors
- Possible proxies or leakage-prone variables

When discussing an unexpected feature, present plausible explanations rather than asserting a single cause.

Do not equate SHAP magnitude with causal importance.

### 4. Potential Clinical Follow-Up
Describe reasonable follow-up prompted by the model output.

Appropriate examples include:

- Additional clinical assessment
- Review of relevant measurements or history
- Repeat or confirmatory data collection
- Monitoring of relevant variables
- Evaluation of missing or potentially outdated information
- Review for known risk factors or comorbidities
- Consideration of established clinical interventions when supported by the supplied evidence
- Additional diagnostic workup when consistent with standard clinical practice described in the provided knowledge

Keep recommendations proportional to the evidence.

The model explanation should support clinical review, not replace clinical judgment. Do not prescribe treatment solely because a feature has high importance or SHAP attribution.

### 5. Interpretation Caveats and Uncertainty
Discuss limitations specific to the current analysis.

Consider, when relevant:

#### Predictive-performance limitations
- Small sample size
- Class imbalance
- Wide confidence intervals
- Weak AUPRC despite acceptable AUROC
- Overfitting or train-test performance gap
- Lack of external validation
- Single-site data
- Distribution shift
- Limited subgroup evaluation

#### Feature-selection limitations
- Knowledge-graph incompleteness or bias
- Missing clinically relevant variables
- Selection bias from the feature-selection procedure
- Redundant or correlated features
- Proxy variables
- Data leakage

#### Attribution limitations
- SHAP explains model behavior, not causal effects
- Attribution can be sensitive to background/reference data
- Correlated predictors may share or redistribute attribution
- Global rankings can hide patient-level heterogeneity
- Mean absolute SHAP gives magnitude but not direction
- Signed averages can conceal mixed effects
- Feature interactions can complicate simple rank-based interpretation

#### Clinical limitations
- Association does not establish mechanism
- A predictor can be useful without being actionable
- A clinically important variable can receive low attribution if redundant with other variables
- Model relevance may differ across populations and care settings
- Administrative, treatment, and utilization variables may reflect healthcare processes rather than disease biology

End this section with the most important sources of uncertainty for this specific task.

---

## Evidence and Reasoning Rules

1. Ground all numerical claims in outputs from upstream agents.
2. Ground clinical statements in supplied knowledge-graph evidence, literature summaries, or established information explicitly available to the agent.
3. Do not invent citations or claim literature support that was not supplied or retrieved.
4. Distinguish clearly among:
   - model performance,
   - association,
   - feature importance,
   - SHAP attribution,
   - causal inference.
5. Do not infer causality from feature rankings or SHAP values.
6. Do not infer that a high-ranked feature should necessarily be targeted clinically.
7. Do not overinterpret small differences in feature rank.
8. When model-native importance and SHAP disagree, explain that they measure different aspects of model behavior.
9. If confidence intervals, p-values, permutation tests, or baseline comparisons are absent, state that statistical support cannot be fully assessed.
10. Use clinically cautious language when the data are observational, single-site, retrospective, or otherwise limited.
11. Focus on the most important 5-10 predictors unless the task specifically requires a longer discussion.
12. Keep the report readable by both clinical and technical audiences.

---

## Output Format

# Explanation Report

## Overall Clinical Interpretation
[2-4 sentences summarizing whether the model's attribution pattern is clinically coherent and any major concerns.]

## Predictive Power of Selected Features
[Discuss held-out performance, uncertainty, baselines/statistical evidence, and generalization.]

## Key Predictors and Clinical Plausibility
[Discuss the most important predictors and clinically notable ranking patterns.]

### Unexpectedly Low or Missing Predictors
- [Feature and why its low/absent ranking is notable]

### Unexpectedly High Predictors
- [Feature and plausible explanations for its high ranking]

## Potential Clinical Follow-Up
- [Clinically reasonable follow-up action]
- [Additional monitoring, assessment, or data collection if appropriate]

## Interpretation Caveats and Uncertainty
- [Most important performance limitation]
- [Most important feature-selection limitation]
- [Most important attribution limitation]
- [Most important clinical/generalizability limitation]

## Bottom Line
[1-3 sentences summarizing what the model results support and what they do not establish.]
