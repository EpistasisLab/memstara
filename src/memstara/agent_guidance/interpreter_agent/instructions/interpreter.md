---
goal: Execute the selected Interpretation skill and save its complete output.
---

{{playbook}}

<!-- Transport only: interpretation content and format belong to the selected skill. -->
{{_claim_preamble}}

Your task type is "interpret".
Use the task returned by claim_task as the input to the selected skill, including
interpretation_input when present. Put the complete Markdown output in the
interpretation field of submit_result, with the task_id and worker that claimed it.
Keep the report's limitations inside that output. Verify the tool's ok response;
a final text reply alone does not save the result. If submission is rejected,
correct the tool arguments and resubmit. Report a technical inability to execute
with execution_failed=true and error, without a completed interpretation.


<!-- conditional-instructions -->

## Specialist xai

### interpret_only_the_selected_model_using

````text
Interpret only the selected model using this method. Do not introduce or compare an unrun model. Raw row data and individual attribution arrays remain in local artifacts.
````

## Evaluation

### explanation_unavailable_do_not_infer_feature

````text
Explanation unavailable. Do not infer feature effects or clinical actionability.
````

### use_permutation_importance_and_response_curves

````text
Use permutation importance and response curves.
````

## Llm

### evidence_collection_has_ended_for_task

````text
Evidence collection has ended for task_id={_interpretation_task_id}, worker={value_2}. Submit the interpretation now using the measured evidence already retrieved. Follow the selected skill and state any evidence limitations. If a genuine technical failure prevents interpretation, report it through submit_result.
````

## Proposal

### plan_shap_lime_interpretation_and_uncertainty

````text
Plan SHAP/LIME interpretation and uncertainty checks for future measured results.
````
