# Agent guidance developer guide

Start with the folder for the role you are working on. Each role's `instructions/` directory describes its procedure. Where present, `skills/` contains methods for that role, including older skills. The skill catalog determines which skills an experiment can select.

| Role | Instructions | Skills and references |
|---|---|---|
| Hypothesis generation | [instructions](hypothesis_agent/instructions/) | [skills](hypothesis_agent/skills/) |
| Concept evidence review | [instructions](concept_evidence_review/instructions/) | — |
| Data preparation | [instructions](data_agent/instructions/) | [skills](data_agent/skills/) |
| ML training and evaluation | [instructions](ml_agent/instructions/) | [skills](ml_agent/skills/) · [references](ml_agent/references/) |
| Result interpretation | [instructions](interpreter_agent/instructions/) | [skills](interpreter_agent/skills/) |
| Report writing | [instructions](explanation_agent/instructions/) | [skills](explanation_agent/skills/) |

The data, ML, and interpreter agents use the same [instructions for claiming and submitting tasks](shared/).

## Instructions, skills and references

| Location | Why a file belongs here | Example |
|---|---|---|
| `instructions/` | The controller selects a procedure for the stage or execution mode. Every skill used in that mode follows its input, tool and submission rules. | During HIV exploration, read OKF material and register proposed concepts with their evidence. |
| `skills/` | The run assigns a perspective or method to the role. Changing that choice changes how the role carries out its task. | The psychiatric and substance-use skill emphasizes diagnoses and comorbidities. The immunology and medication skill emphasizes immune measurements and drug interactions. |
| `references/` | The loader supplies background material for the agent to consult. | ML tool documentation. |
| `shared/` | Multiple roles include the same procedural text in their prompts. | Data, ML and Interpretation share the task-claim procedure. |

### Where should a new rule go?

Keep the stage and execution mode fixed, then imagine switching skills. A rule that every eligible skill must follow belongs in `instructions/`. A judgment or method that depends on the chosen skill belongs in `skills/`. The controller supplies the scheduled skill when it builds the stage prompt.

- **Same stage, different skill.** Switching from psychiatric and substance-use exploration to immunology and medication keeps `blind_exploration.md` in place. Both skills follow the same registration procedure. The selected skill guides which relationships to investigate in the material.
- **Same skill, different stage.** In Experiment 36, Pipeline 1, Rep 1, the psychiatric and substance-use skill guided both exploration (7 concepts) and final selection (8 of 20 unique candidates). The controller ran the matcher between those stages. The final review instructions define when selection begins and which names are eligible. The skill’s **Selecting features** section guides which eligible names best represent the domain concepts. It takes effect when the candidate list arrives.

English Markdown supplies runtime text. Korean translations and Word review copies are for readers.

### Why each role separates instructions and skills

| Role | Instructions: shared procedure | Skills: selected method or perspective | Reason for the split |
|---|---|---|---|
| Hypothesis | Register concepts during exploration. Select columns from matcher candidates during final review. | Psychiatric skills emphasize diagnoses and comorbidities. Immunology and medication skills emphasize immune measurements and drug interactions. | Domains share the registration and selection procedure. The same domain perspective applies across both stages of a run. |
| Concept evidence review | Judge each concept against the supplied excerpts and return a status, reason and quotations. | No selectable skill. | Every originating hypothesis skill receives the same evidence assessment. |
| Data | Claim the saved columns and submit one split plan per replicate in a two-way run. | Choose a 70/30, 50/50 or user-defined train/test ratio. | Changing the allocation preserves the selected columns and submission fields. |
| ML | Train the designated model on the prepared split and record its evaluation and results. | Explicit model skills choose allowed settings. An empty ML choice uses server-fixed logistic regression. | Experiments vary the estimator and who sets its parameters while keeping a common handoff to interpretation. |
| Interpretation | Read the saved ML results and submit the full interpretation in the interpretation field. | SHAP explains feature contributions. LIME explains behavior around individual predictions. | Either method must attach its output to the same task. |
| Explanation | Return the complete report through final_answer using the supplied results and evidence. | Explain the results from an HIV and sexual health perspective or an addiction, psychiatric and social perspective. | The clinical lens can change while the report delivery procedure stays the same. |

**Why a shared folder?** Data, ML and Interpretation all include `shared/_claim_preamble.md` in their stage instructions. Each claims a blackboard task with the assigned run_tag and worker, stops on a null task_id, and submits its result under the same worker identity. A single source keeps those ownership rules consistent across all three roles.

## Runtime files by role

The last column describes Experiment 36, Pipeline 1, Rep 1. Other choices remain available under the conditions shown. Check the run’s `loop_1_flavors.json` for its selected skill IDs and `config.json` for its saved prompts.

### Hypothesis · `hypothesis_agent/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [instructions/blind_exploration.md](hypothesis_agent/instructions/blind_exploration.md) | When the run uses OKF, read source material and register concepts with evidence before seeing matched columns. | Used |
| [instructions/blind_exploration_no_knowledge.md](hypothesis_agent/instructions/blind_exploration_no_knowledge.md) | In model-knowledge-only exploration, register concepts from general knowledge without OKF retrieval. | Other mode |
| [instructions/final_feature_review.md](hypothesis_agent/instructions/final_feature_review.md) | After matching, choose only from the supplied unique names, using the same domain skill. | Used |
| [skills/hiv/addiction-psychiatric-substance-use-v2-AI.md](hypothesis_agent/skills/hiv/addiction-psychiatric-substance-use-v2-AI.md) | In HIV designs this is the first corpus default when the hypothesis choice is empty. Focus on psychiatric and substance-use concepts. | Selected |
| [skills/hiv/addiction-sdoh-v2-AI.md](hypothesis_agent/skills/hiv/addiction-sdoh-v2-AI.md) | Select to investigate housing, social support or access to care and identify proxy measurements. | Other choice |
| [skills/hiv/hiv-all-domains-v2-AI.md](hypothesis_agent/skills/hiv/hiv-all-domains-v2-AI.md) | Select to follow evidence across any HIV predictor domain, including a single domain if appropriate. | Other choice |
| [skills/hiv/hiv-immunology-medication-v2-AI.md](hypothesis_agent/skills/hiv/hiv-immunology-medication-v2-AI.md) | Select to investigate immune measurements, treatment indications, adverse effects and drug interactions. | Other choice |
| [skills/hiv/originals/](hypothesis_agent/skills/hiv/originals/) | Preserved source copies. Skill discovery skips this folder. | Archive |
| [skills/hiv/archived_skills/](hypothesis_agent/skills/hiv/archived_skills/) | Earlier HIV skills, including not_used/. Hidden from the new HIV menu. | Historical |
| [skills/heart_failure/](hypothesis_agent/skills/heart_failure/) | Four current heart-failure perspectives. The older heart-failure-all is retired. | Other corpus |
| [skills/not_used/](hypothesis_agent/skills/not_used/) | Includes the active general default hypothesis_general.md. hypothesis_research and random_features are disabled for new designs. | General default / historical |

### Concept evidence review · `concept_evidence_review/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [instructions/concept_evidence_review.md](concept_evidence_review/instructions/concept_evidence_review.md) | At evidence review, assess concepts against supplied excerpts without tools or a selected skill. Return status, reason and quotations as advisory findings. | 7 reviews |

### Data · `data_agent/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [instructions/data.md](data_agent/instructions/data.md) | For a Data task, claim the saved predictors and request server extraction. Submit the requested plan with the task ID. | Used |
| [instructions/_two_way_data.md](data_agent/instructions/_two_way_data.md) | Added automatically for two-way allocation. Submit test_size, seed and stratify once per scheduled replicate. The backend performs the split. | Used |
| [skills/data_training_heavy.md](data_agent/skills/data_training_heavy.md) | Select for a stratified 70/30 train/test split on the full dataset under the two-way policy. | Selected |
| [skills/data_balanced_stratified.md](data_agent/skills/data_balanced_stratified.md) | Select for equally sized training and test partitions while preserving target prevalence. | Other choice |
| [skills/data_manual_split.md](data_agent/skills/data_manual_split.md) | An empty Data choice in the combination builder defaults to this skill. Apply the saved test fraction and recorded seed exactly. | Other choice |

### ML · `ml_agent/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [instructions/ml.md](ml_agent/instructions/ml.md) | Every ML task uses the saved partition. Request the model configuration, train the selected model and submit the measured results. | Used |
| [instructions/_ml_common.md](ml_agent/instructions/_ml_common.md) | Automatically appended for the explicit logistic regression and XGBoost skills. Preserve the split, tune on training rows and retain returned metrics. | Used |
| [skills/ml_logistic_regression.md](ml_agent/skills/ml_logistic_regression.md) | When explicitly selected, the agent chooses allowed logistic regression settings (e.g. C and solver) and explains its choices. | Selected |
| [skills/ml_xgboost.md](ml_agent/skills/ml_xgboost.md) | When selected, fit XGBoost only. Choose permitted tree count, depth and learning rate using get_ml_configuration. | Other choice |
| [skills/ml_default_logistic_regression.md](ml_agent/skills/ml_default_logistic_regression.md) | Hidden from the menu. An empty ML choice automatically uses server-fixed logistic regression. Call train_and_score without ml_plan or parameter tuning. | Other choice |
| [references/scikit_learn.md](ml_agent/references/scikit_learn.md) | Use the bundled reference when no external reference path is configured. If the selected path is missing, the loader omits the reference. | External: ML Knowledge (1).md |

### Interpretation · `interpreter_agent/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [instructions/interpreter.md](interpreter_agent/instructions/interpreter.md) | For each interpretation task, apply the selected method and submit its complete Markdown in the interpretation field. | Used |
| [skills/SHAP-Interpretation.md](interpreter_agent/skills/SHAP-Interpretation.md) | Selected by shared-shap or assigned for an empty Interpretation choice. Explain model predictions using available SHAP contributions. | Selected |
| [skills/LIME-Interpretation.md](interpreter_agent/skills/LIME-Interpretation.md) | Select shared-lime to explain local feature contributions for individual predictions using available LIME results. | Other choice |
| [skills/not_used/](interpreter_agent/skills/not_used/) | Six earlier interpretation skills disabled for new runs. | Historical |

### Explanation · `explanation_agent/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [instructions/report.md](explanation_agent/instructions/report.md) | Every report uses the selected expert skill. Return the complete Markdown through final_answer so the application can save it. | Used |
| [skills/hiv/HIV-Expert-Explanation.md](explanation_agent/skills/hiv/HIV-Expert-Explanation.md) | Select shared-hiv, also the HIV design default. Interpret model results and their limitations for a clinician in HIV medicine and sexual health. | Selected |
| [skills/hiv/Addiction-Expert-Explanation.md](explanation_agent/skills/hiv/Addiction-Expert-Explanation.md) | Select shared-addiction to discuss the same upstream results from addiction medicine, psychiatry and social determinants of health. | Other choice |
| [skills/heart_failure/](explanation_agent/skills/heart_failure/) | Registered historical specialist files and aliases. Disabled for new Explanation runs. | Historical |
| [skills/not_used/](explanation_agent/skills/not_used/) | Nine earlier report skills disabled for new runs. | Historical |

### Shared · `shared/`

| File or folder | Purpose and selection rule | Experiment 36 P1 · Rep 1 |
|---|---|---|
| [_claim_preamble.md](shared/_claim_preamble.md) | Automatically inserted into Data, ML and Interpretation. Claim the task for the specified run and submit under the same worker identity. | All three stages |

## Where to make a change

| What you want to change | Where to start | What it affects |
|---|---|---|
| A skill's research perspective or model-specific procedure | The role's `skills/` directory | Runs that select the skill. For example, the logistic regression procedure lives in [ml_logistic_regression.md](ml_agent/skills/ml_logistic_regression.md). |
| A stage's procedure or submission instructions | The role's `instructions/` directory | Calls that use the template. The role tables show when each template applies. |
| Tool documentation for the ML agent | [ML references](ml_agent/references/) | ML calls configured to use that reference. The hypothesis stage retrieves clinical evidence separately through OKF. |
| The hypothesis matcher's score threshold or candidate limit per concept | [Experiment policy](../pipeline/experiment_policy.py) and [matching code](../pipeline/blind_matching.py) | Settings saved for new experiments and candidates returned by the matcher. The [final review code](../pipeline/final_feature_review.py) builds the input for final selection. |

## Follow one ML call

For a new experiment using logistic regression, the prompt takes shape in three steps.

1. **Select the template.** The stage key `board/ml` resolves to `ml_agent/instructions/ml.md`. Its `goal` sets the agent's objective, and its body provides the base system instructions. [ML template](ml_agent/instructions/ml.md)
2. **Assemble the prompt.** `load_prompt("board/ml", "ml_logistic_regression")` replaces `{{playbook}}` with the selected skill and `{{_claim_preamble}}` with the task claim and submission instructions. This ML skill also receives `_ml_common.md` and the configured reference text. See `BOARD_FOLDERS` and `prompt_file()` for the mapping from stage keys to files. [Prompt loader](../pipeline/prompts.py)
3. **Save the prompt for the run.** When the experiment configuration is finalized, the assembled prompt is saved in the run directory's `config.json`. For this example, look up `prompts["board/ml:ml_logistic_regression"]["system_prompt"]`. To investigate a past run, use its saved configuration and check the call record for the input actually sent. [Snapshot code](../pipeline/snapshot.py)

## Proposing and registering predictor concepts

In `matcher_no_feedback`, the hypothesis agent proposes predictor concepts for the fixed target and supplies its rationale. The controller registers the proposals. New runs use `register_concepts(proposals)`. Runs whose configuration was frozen earlier, such as experiment 29, use the older tool name `propose_questions(questions)` for the same operation.

## Feature selection

1. **Candidate retrieval.** For each concept, new `matcher_no_feedback` experiments keep up to five eligible columns with the highest cosine similarity scores at or above 0.85. See the [experiment policy](../pipeline/experiment_policy.py) for the settings and the [matcher](../pipeline/blind_matching.py) for their application.
2. **Final selection.** The final review code merges column names matched across concepts, removes duplicates, and supplies the candidates in dataset order. The input fields are `objective`, `target`, `hypothesis_skill`, and `candidates`. The hypothesis agent applies its original skill and final selection instructions to choose the columns it needs. The number selected can vary. [Final review code](../pipeline/final_feature_review.py) · [Selection instructions](hypothesis_agent/instructions/final_feature_review.md)

## ML references

The [scikit-learn reference](<ml_agent/references/scikit_learn.md>) covers preprocessing, cross-validation, tuning, and evaluation metrics. When assembling an ML prompt, the loader appends the configured reference if the file exists. An experiment using the No Knowledge hypothesis skill can still use this reference in its ML stage. Training follows the experiment's saved evaluation plan and selected ML skill.

The [document loader](../control/catalog.py) selects one reference path in order of precedence. It uses the explicit path in `MEMSTARA_ML_REFERENCE_PATH`, then `ml-reference.md` under `MEMSTARA_SHARED_SKILLS_DIR` if that directory is configured, then the repository default. If the file at the selected path is missing, the prompt omits the reference. To use a different reference, change the configured path or the loader. [Prompt assembly](../pipeline/prompts.py)

## Checking a change

Run these commands from the repository root in the development Python environment. The first checks template assembly and hypothesis skill visibility. The second prints the assembled logistic regression system prompt so you can inspect the edited text in context.

```bash
python -m pytest -q tests/test_prompt_files.py tests/test_hypothesis_skill_visibility.py
python -c 'from memstara.pipeline.prompts import load_prompt; print(load_prompt("board/ml", "ml_logistic_regression")["system_prompt"])'
```
