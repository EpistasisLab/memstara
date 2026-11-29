# Agent inputs, tool calls and outputs

This document answers three questions for each pipeline role: **What does it receive? What tools does it use? What does it pass to the next stage?**

The overall sequence is **Hypothesis generation and feature mapping → Data preparation → Model training and evaluation → Interpretation → Explanation.**

The tools below describe implemented roles, not calls that must occur in every execution. Available tools depend on the selected skill, knowledge condition and saved run policies. Historical executions must be checked against their own logs.

## 1. Hypothesis Agent — 가설생성 에이전트

### Predictor concepts and final selection in matcher runs

The hypothesis agent proposes predictor concepts and a rationale using the permitted knowledge. It submits concept proposals through `register_concepts` with a `proposals` array. Earlier frozen matcher runs, including Experiment 29, use the historical tool name `propose_questions` and the field `questions` for this same action. The controller constructs fixed-target question text and stores its `question_id`. No separate question writer is called in this mode.

The agent requests matching through `submit_to_matcher`. The controller runs the matcher and pools distinct candidate columns. After exploration the hypothesis agent reviews the candidates under its original skill and submits original column names with `submit_final_features`. The controller creates a Data task when a selection is accepted and nonempty. A separate question writer and assigned-question mapping belong to the legacy workflow. One model turn can register multiple concepts or perform another action, such as retrieving evidence.

## 2. Data Agent — 데이터 에이전트

### Input — What does it receive?

The saved task supplies exact predictor names, the outcome column, access to the dataset and applicable preparation settings. This agent prepares the requested data; it does not generate a new hypothesis or choose replacement predictors.

### Tool calls — What does it do?

- `claim_task` obtains the data-preparation task.
- `describe_dataset` provides dataset information when needed.
- `slice_columns` extracts exactly the requested predictors and outcome. The agent must not add, drop or rename predictors based on its own judgment.
- `submit_result` records the extracted file, columns used and any missing columns.

If the task includes a data-allocation request, the agent also submits an allowed data plan while preserving frozen settings. The backend records the stratified split before model training. The agent itself does not manually split, reorder, resample or preprocess the CSV.

### Output — What reaches the ML Agent?

A prepared data subset and its saved preparation record: file location, available or missing columns and applicable allocation decisions. Missing requested columns must be reported rather than silently replaced.

## 3. ML Agent — 머신러닝 에이전트

### Input — What does it receive?

The prepared task, selected predictors and outcome, model instructions, and applicable training and evaluation settings. Frozen settings and data splits must be respected.

### Tool calls — Who actually trains the model?

- `claim_task` obtains the training task.
- `get_ml_configuration` retrieves applicable settings and permitted configuration choices.
- `train_and_score` asks the ML backend to fit and evaluate the model. The backend performs the numerical computation; the language-model agent does not calculate scores by writing an answer.
- `submit_result` saves the returned scores, model information and other required results.

Where a configuration proposal is required, the agent chooses within allowed settings. It must not change the predictor set or tune settings using test-set performance. Configuration validation errors may require correction; they are different from successful training results.

### Output — What reaches the Interpretation Agent?

Trained-model artifacts, saved evaluation results and available feature-importance information. Submitted values must come from the computation tool, not estimates or invented numbers.

## 4. Interpretation Agent — interpretation 에이전트

### Input — What does it receive?

Saved model results and the interpretation inputs required by the selected skill. These may include numerical attribution evidence prepared by the backend, such as SHAP or LIME results when configured.

### Tool calls — How is an interpretation saved?

- `claim_task` obtains the interpretation task and supplied evidence.
- The agent applies its selected skill to explain the results and available attribution evidence, including their limitations.
- `submit_result` saves the complete interpretation. The agent checks that submission was accepted; a final conversational reply alone does not save it.

The base agent tool set does not contain a separate SHAP or LIME tool call. Those calculations are handled by the specialist backend when required. Some runs additionally provide `read_context_payload` to read larger supplied inputs.

### Output — What reaches the Explanation Agent?

A saved interpretation of the model results, with associated attribution artifacts when available. Predictive importance should not be presented as proof that a variable causes the outcome.

## 5. Explanation / exploration — Final-stage naming

The original outline calls this role “exploration.” The implemented final reporting role is **Explanation**, described below. The separate exploration controller schedules additional pipeline rounds and handles waiting or pausing; it is not a separate scientific report-writing agent.

### Input — What does the Explanation Agent receive?

The saved analysis and interpretation, selected explanation skill and knowledge sources permitted for the execution. These inputs allow it to explain the tested hypothesis and results together.

### Tool calls — How is the final explanation assembled?

- `read_results` can retrieve saved results.
- `okf_search` and `okf_read` can retrieve supporting knowledge when OKF access is permitted. They are unavailable under a no-external-knowledge policy.
- The agent returns the complete report through `final_answer`. The application saves the report with its input record.

Some evidence is supplied directly in the input, so an additional retrieval call is not always needed. This stage explains existing results; it does not retrain the model.

### Output — What is the final deliverable?

A saved explanation connecting the hypothesis, selected predictors, model results and interpretation, including the limitations required by the selected skill. This is the final scientific narrative produced by the pipeline.

## Implementation references

- [Stage inputs, outputs and tool inventory](../src/memstara/pipeline/stage_contracts.py)
- [Question-generation instructions](../src/memstara/agent_guidance/hypothesis_agent/instructions/question.md)
- [Data Agent instructions](../src/memstara/agent_guidance/data_agent/instructions/data.md)
- [ML Agent instructions](../src/memstara/agent_guidance/ml_agent/instructions/ml.md)
- [Interpretation Agent instructions](../src/memstara/agent_guidance/interpreter_agent/instructions/interpreter.md)
- [Explanation Agent instructions](../src/memstara/agent_guidance/explanation_agent/instructions/report.md)
- [Backend attribution calculations](../src/memstara/specialist_xai.py)
- [Exploration round controller](../src/memstara/pipeline/exploration.py)
