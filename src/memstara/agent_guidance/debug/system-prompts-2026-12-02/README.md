# System prompts by agent

This directory contains debugging copies from December 2, 2026. Each prompt file contains the English `system_prompt` body assembled for a new run with the indicated role and skill. The request can also carry a separate `goal`, user messages, and tool definitions.

Each section starts with an **Instruction** or **Skill** label. **Instruction (continued)** marks where the role instructions resume after the skill. These labels appear only in the debugging copies.

## Role folders

| Agent | Folder | Purpose |
| --- | --- | --- |
| Hypothesis Agent | [hypothesis_agent](hypothesis_agent/) | Propose predictor concepts for detectable HIV after ART initiation, then select dataset columns that can test the hypothesis. |
| Hypothesis Agent | [hypothesis_agent/concept-evidence-review](hypothesis_agent/concept-evidence-review/) | As part of the Hypothesis Agent’s work, a dedicated reviewer uses a fixed instruction to check whether the supplied OKF excerpts support each proposed concept. |
| Data Agent | [data_agent](data_agent/) | Request the selected columns and submit the settings the backend uses to split the rows into training and test sets. |
| ML Agent | [ml_agent](ml_agent/) | Configure the selected model, run training and evaluation, and record the measured results. |
| Interpreter Agent | [interpreter_agent](interpreter_agent/) | Use SHAP or LIME to interpret which features contributed to the trained model’s predictions. |
| Explanation Agent | [explanation_agent](explanation_agent/) | Write the final report from the results and supporting evidence using the selected domain skill. |

## Find the HIV hypothesis prompt

Start with the folder for the exploration mode selected for the run.

- `okf-exploration/` uses OKF sources such as papers and knowledge graphs to propose predictor concepts and register supporting sources and quotations.
- `model-knowledge-exploration/` uses the study objective, selected skill, and the model’s pretrained knowledge to propose predictor concepts and give a rationale.

**After exploration, open `final-feature-review/`.** When the matcher finds dataset columns for the proposed concepts, the agent selects the columns that can test the hypothesis. Both exploration modes use the same final review prompt for a given skill. The candidate columns can differ because the two modes can propose different concepts.

| HIV skill | OKF exploration | Model-knowledge exploration | Final feature review |
| --- | --- | --- | --- |
| All predictor domains | [OKF prompt](hypothesis_agent/okf-exploration/hiv-all-domains-v2-AI.md) | [Model-knowledge prompt](hypothesis_agent/model-knowledge-exploration/hiv-all-domains-v2-AI.md) | [Review prompt](hypothesis_agent/final-feature-review/hiv-all-domains-v2-AI.md) |
| Immunology and medication | [OKF prompt](hypothesis_agent/okf-exploration/hiv-immunology-medication-v2-AI.md) | [Model-knowledge prompt](hypothesis_agent/model-knowledge-exploration/hiv-immunology-medication-v2-AI.md) | [Review prompt](hypothesis_agent/final-feature-review/hiv-immunology-medication-v2-AI.md) |
| Psychiatric disorders and substance use | [OKF prompt](hypothesis_agent/okf-exploration/addiction-psychiatric-substance-use-v2-AI.md) | [Model-knowledge prompt](hypothesis_agent/model-knowledge-exploration/addiction-psychiatric-substance-use-v2-AI.md) | [Review prompt](hypothesis_agent/final-feature-review/addiction-psychiatric-substance-use-v2-AI.md) |
| Social determinants of health | [OKF prompt](hypothesis_agent/okf-exploration/sdoh-v2-AI.md) | [Model-knowledge prompt](hypothesis_agent/model-knowledge-exploration/sdoh-v2-AI.md) | [Review prompt](hypothesis_agent/final-feature-review/sdoh-v2-AI.md) |

Concept evidence review uses the same fixed instruction across HIV skills. A dedicated reviewer receives it when the pipeline assesses OKF evidence. [Concept evidence review instruction](hypothesis_agent/concept-evidence-review/concept_evidence_review.md)

## Prompts for the other roles

Open the file that matches the run settings. The data prompts use one stratified train/test split of the full dataset per replicate.

| Role | Setting | Prompt file |
| --- | --- | --- |
| Data split | 50% training, 50% test | [data_balanced_stratified.md](data_agent/data_balanced_stratified.md) |
| Data split | 70% training, 30% test | [data_training_heavy.md](data_agent/data_training_heavy.md) |
| Data split | User-selected test fraction | [data_manual_split.md](data_agent/data_manual_split.md) |
| Model training | Logistic regression | [ml_logistic_regression.md](ml_agent/ml_logistic_regression.md) |
| Model training | XGBoost | [ml_xgboost.md](ml_agent/ml_xgboost.md) |
| Model training | Default logistic regression when no ML skill is selected | [ml_default_logistic_regression.md](ml_agent/ml_default_logistic_regression.md) |
| Model interpretation | SHAP | [shared-shap.md](interpreter_agent/shared-shap.md) |
| Model interpretation | LIME | [shared-lime.md](interpreter_agent/shared-lime.md) |
| Final report | Addiction | [shared-addiction.md](explanation_agent/shared-addiction.md) |
| Final report | HIV | [shared-hiv.md](explanation_agent/shared-hiv.md) |
