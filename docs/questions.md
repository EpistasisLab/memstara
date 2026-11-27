# Agent inputs, tool calls and outputs

This document answers three questions for each pipeline role: **What does it receive? What tools does it use? What does it pass to the next stage?**

The overall sequence is **Hypothesis generation and feature mapping → Data preparation → Model training and evaluation → Interpretation → Explanation.**

The tools below describe implemented roles, not calls that must occur in every execution. Available tools depend on the selected skill, knowledge condition and saved run policies. Historical executions must be checked against their own logs.

## 1. Hypothesis Agent — 가설생성 에이전트

### Input — What does it receive?

This role has two separate stages:

- **Question and concept generation:** the prediction target, study rules, selected hypothesis skill and permitted knowledge. Under the dataset-blind question policy, it does not receive the variable catalog, patient data or semantic-matcher results. An OKF-based agent derives concepts from retrieved OKF evidence; a No Knowledge agent uses its own pretrained knowledge without retrieving external knowledge.
- **Feature mapping:** the saved question and concepts, mapping rules and permitted evidence. This stage can use the semantic matcher and permitted catalog tools to find actual variables corresponding to the concepts.

For example, the agent may first propose “baseline CD4 count.” Mapping subsequently checks which available measurement represents that concept. A similar variable name alone does not establish that its measurement timing matches the concept.

### Tool calls — Who calls the semantic matcher, and when?

- In question generation, permitted OKF tools such as `okf_search` and `okf_read` retrieve evidence, and `propose_questions` submits the conceptual question. The isolated dataset-blind question stage cannot call the matcher.
- In feature mapping, the **Hypothesis Agent requests** `match_concepts` or `match_concept` inside its ReAct execution. The execution framework dispatches the request to the semantic-matcher service.
- The matcher returns candidate variables to the **Hypothesis Agent**, which reviews and selects them. Candidates do not go directly from the matcher to the Data Agent.
- Mapping tools also include `describe_dataset`, `claim_question` and `create_task`. Where enabled, `lookup_predictor_catalog` supplies catalog information and `review_candidate` reviews a proposed selection.
- `create_task` submits the selected original column names and mapping rationales. Rejection may lead to correction and resubmission, subject to execution limits and run policy.

A ReAct iteration is an execution turn, not a fixed unit of one concept. One matcher request can contain several concepts; other turns may retrieve evidence, review candidates or submit a result. Iteration count therefore does not equal concept count or predictor count.

### Output — What reaches the Data Agent?

Question generation produces a saved conceptual question. Feature mapping produces an accepted task containing the selected original predictor columns, outcome and mapping rationales, with associated review records.

The Data Agent receives that saved task. Acceptance does not necessarily resolve every scientific concern: a policy may retain review findings while permitting execution to continue. A final text answer alone does not prove that a valid task was saved.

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
- [Question-generation instructions](../src/memstara/agent_guidance/common_instructions/board/hypothesis_agent/question.md)
- [Data Agent instructions](../src/memstara/agent_guidance/common_instructions/board/data_agent/data.md)
- [ML Agent instructions](../src/memstara/agent_guidance/common_instructions/board/ml_agent/ml.md)
- [Interpretation Agent instructions](../src/memstara/agent_guidance/common_instructions/board/interpreter_agent/interpreter.md)
- [Explanation Agent instructions](../src/memstara/agent_guidance/common_instructions/board/explanation_agent/report.md)
- [Backend attribution calculations](../src/memstara/specialist_xai.py)
- [Exploration round controller](../src/memstara/pipeline/exploration.py)
