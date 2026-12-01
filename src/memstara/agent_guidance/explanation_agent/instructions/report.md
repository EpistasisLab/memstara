---
goal: Execute the selected Explanation skill and return its complete output.
---

{{playbook}}

<!-- Transport only: report content and format belong to the selected skill. -->
Return the complete Markdown output through final_answer({"answer": "<complete report>"}).
The application saves that output with its input record.


<!-- conditional-instructions -->

## Explanation length

### the_previous_narrative_contained_words_revise

````text
The previous narrative contained {actual_words} words. Revise it to approximately {target_words} words ({minimum_words}–{maximum_words} words). Preserve the supplied findings, uncertainty, limitations and evidence references. Do not invent facts or cut sentences. Return the complete revised output in the originally required format.
````

### explanation_report_length_aim_for_approximately

````text
Explanation report length: aim for approximately {words} words in the final human-readable Explanation narrative for this execution. This is a writing target, not an exact-count requirement. Prioritize the main findings, uncertainty and limitations. Preserve required tool calls, structured records and evidence references; this target does not limit their size. Do not truncate sentences to meet the target.
````

## Final validation

### this_is_the_one_time_reserve

````text
This is the one-time reserve estimate for this hypothesis task. The same reserve is scored separately for each completed hypothesis task; do not use reserve outcomes to tune settings or choose hypotheses.
````

### use_each_task_train_test_evaluation

````text
Use each task train/test evaluation. No reserve scoring or final refit.
````

## Path reporting

### path_provenance_disclosure_use_the_supplied

````text
PATH PROVENANCE DISCLOSURE: Use the supplied path_provenance record, not filenames or your own inference, to describe origins. When disclosure_required is true, identify the supplied predicted/mixed source and path IDs and affected features where attribution is resolved. State that the hypothesis is derived in part from link-predicted OKF relationships and requires independent validation. Novelty is relative to the recorded KG, not proof of literature-wide originality or causality. Keep mapping similarity, prediction confidence and ML performance distinct. Unknown or unresolved attribution must remain explicit. For not_applicable do not introduce graph content. Preserve your required sections and original analysis.
````

### for_each_relevant_concept_distinguish_no

````text
For each relevant concept distinguish no paths offered, explicitly none reviewed, used paths, documented exclusions and unconfirmed review. Explain exclusions only from the recorded reasons. Excluded paths are not evidence of use or novelty.
````

## Report inputs

### input_for_the_selected_explanation_skill

````text
Input for the selected Explanation skill:
````

## Specialist explanation

### specialist_explanation_input_for_the_selected_explanation_skill

````text
Input for the selected Explanation skill:
````

### no_okf_condition_no_external_knowledge

````text
NO-OKF CONDITION: No external knowledge was retrieved or supplied. Explain only the supplied analysis and Interpretation results. General model knowledge must be identified as unverified. Do not invent citations or claim database evidence. This condition overrides the skill's retrieval and source-citation requirements.
````

## Board

### previous_narrative

````text
Previous narrative:
````

### the_knowledge_bundle_is_confined_to

````text
The knowledge bundle is confined to {skill} for this run. okf_search and okf_read return that branch and nothing else, so use them to check a claim against what that branch says — and say plainly that the reading was that branch, not the whole corpus.
````

### write_the_report_for_run_call

````text
Write the report for run '{run_tag}'. Call read_results with that run_tag.{skill_note}
````

### write_an_interim_report_for_run

````text
Write an interim report for run '{run_tag}'. Call read_results with that run_tag. {seeded_total} trials were requested across {waves_run} rounds. Exploration is ongoing. Identify missing and failed results explicitly. Rank useful hypotheses by evidence and limitations; interpretations are not independent experiments.
````

### final_independent_validation

````text
final independent validation:
````

### two_way_train_test_policy_report

````text
Two-way train/test policy: report each task's saved test metrics. There is no independent validation reserve and no final refit. Do not describe these test results as independent validation. Training-only CV may choose settings; test results must not tune them.
````

### final_independent_validation_record_computed_once

````text
Final independent-validation record, computed once after every exploration Loop:
````

### this_record_was_withheld_from_all

````text
. This record was withheld from all Loops. Describe its scope accurately; if its status is not completed, say independent validation metrics are unavailable. Do not tune or select candidates using this same reserve.
````

### write_the_report_for_run_call_2

````text
Write the report for run '{run_tag}'. Call read_results with that run_tag. {seeded_total} trials were seeded across {waves_run} wave(s)
````

### of_requested_some_scheduled_loops_did

````text
(of {waves} requested; some scheduled Loops did not seed an analysis)
````

### state_how_many_of_those_produced

````text
. State how many of those {seeded_total} produced a result.{lost_note}
````

### skipped_question_generation_loops_not_completed

````text
Skipped question-generation Loops (not completed analyses):
````

### each_result_may_contain_several_interpretations

````text
Each result may contain several interpretations of ONE ML evaluation. Compare all interpreter perspectives, including disagreement and unavailable interpretations. Do not count interpretations as independent hypotheses or repeated ML experiments.
````

### unfinished_trials_report_these_explicitly

````text
Unfinished trials (report these explicitly):
````

## Proposal

### synthesize_the_proposal_conditional_meaning_limitations

````text
Synthesize the proposal, conditional meaning, limitations and next empirical testing steps.
````
