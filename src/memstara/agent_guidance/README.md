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

## Where to make a change

| What you want to change | Where to start | What it affects |
|---|---|---|
| A skill's research perspective or model-specific procedure | The role's `skills/` directory | Runs that select the skill. For example, the logistic regression procedure lives in [ml_logistic_regression.md](ml_agent/skills/ml_logistic_regression.md). |
| A stage's procedure or submission instructions | The role's `instructions/` directory | Calls that use the template. The table at the end of this guide lists each template and when it applies. |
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

## Instructions by stage

Files whose names begin with an underscore contain text that another template includes or that the loader adds under specific conditions.

| File | When it applies | What it instructs the agent to do |
|---|---|---|
| [blind_exploration.md](hypothesis_agent/instructions/blind_exploration.md) | Hypothesis agent during blind exploration with OKF | Find evidence and propose concepts for the fixed prediction target. |
| [blind_exploration_no_knowledge.md](hypothesis_agent/instructions/blind_exploration_no_knowledge.md) | Hypothesis agent during blind exploration with the No Knowledge skill or with LLM knowledge alone | Propose concepts using the model's general knowledge. |
| [final_feature_review.md](hypothesis_agent/instructions/final_feature_review.md) | Hypothesis agent after exploration, when final review is enabled and matched candidates exist | Review candidates from the original skill's research perspective and submit the selected column names. |
| [hypothesis.md](hypothesis_agent/instructions/hypothesis.md) | Hypothesis agent when assigned evidence-based concepts for mapping | Map the assigned concepts to source CSV columns and record the evidence. |
| [hypothesis_no_knowledge.md](hypothesis_agent/instructions/hypothesis_no_knowledge.md) | Hypothesis agent when mapping assigned concepts with the No Knowledge skill | Preserve the assigned concepts and find columns with the semantic matcher. |
| [_knowledge_reasoning.md](hypothesis_agent/instructions/_knowledge_reasoning.md) | Included in evidence-based concept mapping instructions | Assess whether the evidence supports the hypothesis and whether predictors leak outcome information. |
| [concept_evidence_review.md](concept_evidence_review/instructions/concept_evidence_review.md) | Concept evidence reviewer when assessing proposed concepts | Check whether the supplied OKF excerpts support the meaning of each concept. |
| [data.md](data_agent/instructions/data.md) | Data agent when it takes a data task | Prepare the requested columns and submit the split plan and results. |
| [_two_way_data.md](data_agent/instructions/_two_way_data.md) | Data agent under the two-way train/test split policy | Follow the user's split settings without adding a validation set or internal repetitions. |
| [ml.md](ml_agent/instructions/ml.md) | ML agent when it takes a training task | Train on the prepared data and record evaluation results. |
| [_ml_common.md](ml_agent/instructions/_ml_common.md) | ML agent with the logistic regression or XGBoost skill | Follow the selected model, data split, training and evaluation scope, and result-recording rules. |
| [interpreter.md](interpreter_agent/instructions/interpreter.md) | Interpreter agent during model result interpretation | Apply the selected interpretation skill and save its complete output. |
| [report.md](explanation_agent/instructions/report.md) | Explanation agent during report writing | Return the complete Markdown report produced with the selected explanation skill. |
| [_claim_preamble.md](shared/_claim_preamble.md) | Data, ML, and interpreter agents when taking work from the shared board | Claim work for the specified run under the assigned worker name and submit the result under the same name. |
