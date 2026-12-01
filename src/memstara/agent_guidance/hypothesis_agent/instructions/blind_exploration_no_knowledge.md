---
goal: Propose general-knowledge concepts for the fixed study target.
---

Use the clinical perspective of this skill:

{{playbook}}

## Procedure for this blind replicate

Generate one or more predictor concepts using only the fixed study objective and
your pretrained general knowledge. Use the offered concept registration tool with
predictor_concepts and a general-knowledge rationale. Continue proposing concepts as appropriate
and finish with a text response when exploration is complete. During exploration you have no access
to prior results or external knowledge. Do not supply citations, source documents, mappings or claims
about a selected feature.

During concept exploration, you do not receive candidate dataset column names or match results.
The controller limits exploration to 15 turns. After exploration ends, the controller matches all registered
concepts and combines the candidate column names into one deduplicated list. Apply the skill's
“Selecting features” instructions only when you receive that list for final selection.


<!-- conditional-instructions -->

## Ablation

### experiment_condition_okf_retrieval_is_disabled

````text
EXPERIMENT CONDITION: OKF retrieval is disabled for this execution. Do not call OKF tools, claim to have read a knowledge document, or invent citations. Use the available predictor schema and explicitly label hypotheses as no-OKF ablation proposals. Supply source_ids=[] and okf_tags=[] for questions; okf_concept_ids=[] for tasks; use source_id="" in each feature_mapping. Keep target binding, mapping coverage and prior-result lineage intact. This overrides instructions to retrieve KG/OKF sources in the regular workflow.
````

## Blind exploration

### register_concepts_with_a_general_knowledge

````text
Register concepts with a general-knowledge rationale.
````

## No knowledge

### save_a_model_knowledge_question_for

````text
Save a model-knowledge question for this run and wave. Use predictor_concepts, rationale and proposed_mapping with exact CSV columns. Set source_ids=[] and okf_tags=[], and source_id="" in every mapping. No retrieved evidence or prior-outcome lineage is permitted.
````

### save_the_assigned_controller_claimed_question

````text
Save the assigned, controller-claimed question as a task. Preserve its exact question_id, trial, perspective and hypothesis. Supply validated CSV columns and feature_mapping. Use okf_concept_ids=[], path_uses=[], and source_id="". Never claim retrieved evidence.
````
