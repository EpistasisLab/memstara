# Shared MCP tools


<!-- conditional-instructions -->

## Blackboard

### freeze_one_candidate_for_this_execution

````text
Freeze one candidate for this execution only
````

### submit_with_the_review_limitation_recorded

````text
Submit with the review limitation recorded; do not retry the review.
````

### this_tool_is_scoped_to_its

````text
This tool is scoped to its pipeline run
````

### task_target_or_run_differs_from

````text
Task target or run differs from the immutable run configuration
````

### the_target_must_not_be_included

````text
The target must not be included as a feature
````

### columns_and_okf_concept_ids_must

````text
columns and okf_concept_ids must be lists, not strings
````

### pass_bmi_lab_hdl_cholesterol_direct

````text
Pass ["BMI", "LAB__HDL CHOLESTEROL, DIRECT"], not "BMI, LAB__HDL CHOLESTEROL, DIRECT". Column names contain commas, so a comma-separated string cannot be split back apart.
````

### the_controller_creates_this_replicate_s

````text
The controller creates this replicate's task from its completed matches
````

### critic_audit_unavailable_no_training_task

````text
Critic audit unavailable; no training task created
````

### pre_training_critic_rejected_this_candidate

````text
Pre-training critic rejected this candidate
````

### a_new_fixed_target_question_is

````text
A new fixed-target question is required before creating a task
````

### the_question_must_belong_to_and

````text
The question must belong to and be claimed by this run
````

### trial_already_belongs_to_another_question

````text
Trial already belongs to another question
````

### full_catalog_lookup_is_not_enabled

````text
Full catalog lookup is not enabled for this execution
````

### use_up_to_12_nonempty_queries

````text
Use up to 12 nonempty queries, a nonnegative offset, and limit 1–40
````

### context_payload_unavailable_or_invalid_selection

````text
Context payload unavailable or invalid selection
````

### use_the_original_context_reference_and

````text
Use the original context_reference and exact JSON pointers from its index. Use a nonnegative offset and limit 1..12000. Do not guess field names or read a response envelope as evidence.
````

### saved_column_claims_require_a_data

````text
Saved-column claims require a data worker and run tag
````

### specialist_interpretation_input_rejected

````text
Specialist Interpretation input rejected
````

### run_scope_and_worker_are_required

````text
Run scope and worker are required
````

### no_unfinished_interpretation_owned_by_this

````text
No unfinished interpretation owned by this run
````

### worker_does_not_own_this_task

````text
Worker does not own this task
````

### interpretation_recovery_limit_reached

````text
Interpretation recovery limit reached
````

### no_unfinished_data_handoff_owned_by

````text
No unfinished data handoff owned by this run
````

### data_handoff_recovery_limit_reached

````text
Data handoff recovery limit reached
````

### ambiguous_error_field_task_state_was

````text
Ambiguous error field; task state was not changed.
````

### if_successful_omit_error_or_pass

````text
If successful, omit error or pass error="" and resubmit the complete result. If execution failed, provide the actual failure description in error.
````

### failure_was_not_confirmed_task_state

````text
Failure was not confirmed; task state was not changed.
````

### for_completed_analysis_move_caveats_to

````text
For completed analysis, move caveats to limitations, omit error and resubmit the interpretation. Inconsistent SHAP signs, sample size and missing reference scales are limitations, not execution failures. Only a genuine technical inability to execute may set execution_failed=true, with error and no result text.
````

### a_confirmed_technical_failure_requires_an

````text
A confirmed technical failure requires an actual error description.
````

### columns_used_and_columns_missing_must

````text
columns_used and columns_missing must be lists, not strings
````

### pass_slice_columns_own_columns_used

````text
Pass slice_columns' own columns_used / columns_missing arrays through unchanged. Many column names contain a comma.
````

### task_belongs_to_another_pipeline_run

````text
Task belongs to another pipeline run
````

### no_task

````text
no task {task_id}
````

### saved_column_extraction_requires_a_worker

````text
Saved-column extraction requires a worker and no supplied result
````

### expected_a_data_task

````text
Expected a data task
````

### only_the_assigned_data_worker_may

````text
Only the assigned data worker may extract this task
````

### only_the_assigned_interpreter_may_submit

````text
Only the assigned interpreter may submit this branch.
````

### task_is_not_in_progress_claim

````text
task {task_id} is '{status}', not in_progress — claim it first
````

### task_is_held_by_not_it

````text
task {task_id} is held by '{claimed_by}', not '{worker}' — it was reclaimed and taken by somebody else while you worked. Do not resubmit; claim a new task.
````

### reporting_failure_requires_the_current_worker

````text
Reporting failure requires the current worker identity
````

### question_contract_rejected

````text
Question contract rejected: {exc}
````

### comparison_inputs_rejected

````text
Comparison inputs rejected: {exc}
````

### interpretation_must_contain_a_nonempty_evidence

````text
Interpretation must contain a nonempty evidence-based write-up
````

### train_the_claimed_subset_before_submitting

````text
Train the claimed subset before submitting its ML result
````

### the_measured_target_differs_from_the

````text
The measured target differs from the claimed task
````

### the_measured_artifact_belongs_to_another

````text
The measured artifact belongs to another run configuration
````

### the_subset_changed_after_training_evaluate

````text
The subset changed after training; evaluate it again
````

### measured_data_allocation_differs_from_the

````text
Measured Data allocation differs from the accepted plan
````

### match_trace_is_not_valid_json

````text
match_trace is not valid JSON: {e}
````

### match_trace_must_be_a_json

````text
match_trace must be a JSON array
````

### board_storage_read_unavailable

````text
Board storage read unavailable
````

### result_storage_read_unavailable

````text
Result storage read unavailable
````

### submit_grounded_questions_local_duplicates_are

````text
Submit grounded questions; local duplicates are checked on submission.
````

### a_new_knowledge_only_run_is

````text
A new knowledge-only run is required
````

### questions_is_not_valid_json

````text
questions is not valid JSON: {e}
````

### questions_must_be_a_json_array

````text
questions must be a JSON array
````

### submit_one_or_more_proposals

````text
Submit one or more proposals
````

### concept_registration_unavailable_retry_the_same

````text
Concept registration unavailable; retry the same submission
````

### reassess_the_fixed_contract_and_permitted

````text
Reassess the fixed contract and permitted evidence, then submit a concrete supported proposal. An empty list does not establish corpus exhaustion or predictor leakage. If support remains insufficient, report the precise limitation.
````

### retry_when_the_mapping_service_is

````text
Retry when the mapping service is available; do not infer missing data.
````

### choose_a_different_knowledge_supported_predictor

````text
Choose a different knowledge-supported predictor combination; rewording the same question will not resolve a duplicate.
````

### freeze_hybrid_candidate

````text
Freeze one isolated model-knowledge candidate before graph retrieval.

    Use predictor_concepts, rationale, source_ids=[], okf_tags=[] and exact
    proposed_mapping rows with source_id="". This does not create a training task.
    
````

### review_candidate

````text
Non-blocking local check before question/task submission; no model or retrieval.

    One preview per phase (question or hypothesis) and trial. For a question use
    origin_wave * trials. Returns reasons for at most one correction pass. Never
    changes the candidate or authorizes a source-policy exception.
    
````

### create_task

````text
Put a new task on the board. The hypothesis stage uses this.

    Args:
        run_tag: which pipeline run this belongs to.
        trial: trial number within that run.
        perspective: the angle this trial was asked to take.
        hypothesis: one sentence on why these columns should predict the outcome.
        columns: a JSON list of column names, spelled exactly as the matcher spelled
            them. Not a comma-joined string: 158 of this cohort's 1,393 column names
            contain a comma inside the name (`LAB__HDL CHOLESTEROL, DIRECT`), so a
            joined string cannot be split back apart.
        y_column: the outcome column these are meant to predict, spelled as the dataset
            spells it. Recorded on the task so every later stage reads it from the board
            rather than being told separately.
        okf_concept_ids: a JSON list of the knowledge-source concept ids relied on.
        feature_mapping: For each selected column, supply concept (exact assigned predictor),
            column, source_id (one of okf_concept_ids), and clinical rationale.
            Every assigned concept and selected column must be covered for new runs.
            With selection_search_policy, also copy retrieval_id and matcher_query
            from the matcher result; rationale explains selection and alternative choices.
        path_uses: Actual paths used, each with source_id, path_id and rationale.
            Copy IDs from okf_read knowledge_provenance.paths. Never invent IDs.
            Optional for literature, random or no-knowledge workflows.
            For explicit per-feature attribution, also record column and concept on each
            used path, or evidence_path_id on its feature mapping. This records use only;
            do not prefer predicted paths or invent a link to complete attribution.
        question_id: which question bank row this trial came from, if the driver gave
            you one. 0 means none — the run used the built-in perspective list instead.
            Recorded so a finished result can be traced back to what was asked, not
            just what was answered.

    Returns:
        JSON with the new task_id. The row starts as ready for the data stage.
    
````

### lookup_predictor_catalog

````text
Search ALL frozen predictor names and label meanings, not a partial index.

    A row matches any literal query (case insensitive). Try clinical synonyms or
    diagnosis codes separately. Empty queries browse the full catalog. Follow
    next_offset for all matches. This exposes metadata only, never outcomes or rows.
    
````

### read_context_payload

````text
Read omitted evidence from this execution using its opaque context_reference.

    Use JSON pointer paths from the index to select fields; page long content using
    next_offset, keeping the same reference and pointer. limit must be 1..12000.
    JSON objects stored inside text fields can be traversed directly, for example
    /interpretation_input/models. This never reruns a tool or changes a task. Only references issued
    in this execution are readable. Do not guess omitted evidence.
    
````

### claim_task

````text
Take one waiting task of your type, so nobody else can take it.

    Args:
        saved_columns: for a named data worker, return a compact task reference and
            resume its existing claim. Use submit_result(extract_saved_columns=True).
        task_type: one of "data", "ml", "interpret" — the stage you are.
        run_tag: the run you are working. Pass the one you were told to work and you
            will only ever be handed tasks from it. Leaving it empty takes the oldest
            waiting task of your type from *any* run — which is how a task abandoned
            by some earlier, unrelated run ends up being done, and paid for, by this
            one. Do not leave it empty when you were given a run tag.
        worker: who you are — the name you were given in your instructions. It is
            written onto the task and is what ``submit_result`` compares against, so
            pass the **same** string to both. When two workers of one type are running
            it is the only thing that tells them apart: leave it empty and the board
            records the task as held by nobody, and a result submitted late, after the
            task was handed to somebody else, is no longer refused.

    Returns:
        JSON with the task and everything earlier stages left on it, including
        ``y_column`` — the outcome to predict, carried on the task so no stage has to be
        told it separately, and ``claimed_by``, the identity it was recorded under.
        When the board has nothing waiting for you it returns
        ``{"task_id": null}`` — that means
        there is no work for you right now, so stop. Do not invent a task and do not
        take one of another type.
    
````

### recover_interpretation

````text
Controller-only recovery after a worker has returned; never replays data/ML.

    Not granted to any agent role. One retry per task, scoped to its current owner
    and run. No recovery of completed, failed, unowned or actively running calls.
    The controller is responsible for verifying the agent call has returned.
    
````

### recover_data_handoff

````text
Controller-only recovery after a worker has returned; never infers a saved result from prose.

    Not granted to any agent role. At most five retries per task, scoped to its current owner
    and run. No recovery of completed, failed, unowned or actively running calls.
    The controller is responsible for verifying the agent call has returned.
    
````

### submit_result

````text
Save a successful result. Put scientific caveats in limitations, not error.

    With extract_saved_columns=true, extract the owned data task directly and
    advance it to ML. Supply task_id, worker and any requested data_plan.

    error reports a technical inability to execute, never uncertain findings,
    changing SHAP directions, small samples, absent reference scales or low AUC.
    A genuine terminal failure requires execution_failed=true and no result text.
    
````

### count_waiting

````text
How many tasks are waiting, and how many are being worked on.

    Args:
        task_type: restrict to one stage; "" counts every stage.
        run_tag: restrict to one run; "" counts the whole board — including tasks left
            behind by runs that ended, which is almost never the number you want.

    Returns:
        JSON with counts per stage.
    
````

### attach_match_trace

````text
Record what the matcher was asked and what it offered back, for one task.

    The driver program calls this, not an agent. The matcher runs as a tool inside the
    hypothesis agent's turn, so every call it made is already in that run's trace with
    its arguments and its full result; the driver lifts them from there and files them
    against the task the agent created in the same turn.

    The two alternatives were both worse. Passing this through ``create_task`` would
    ask the agent to hand-copy hundreds of candidate rows into a tool argument with
    nothing to check the copy against — another place for it to invent things. Letting
    the matcher write here itself would give it board access, and the matcher is
    deliberately ignorant of the board so it can be reused by a pipeline that has none.

    Args:
        task_id: which task the trace belongs to.
        match_trace: JSON array of calls, each ``{"tool", "arguments", "result"}``.
            An empty array is accepted and means the agent matched nothing.

    Returns:
        ``{"ok": true, "task_id": N, "calls": M}``, or ``{"error": ...}`` if the JSON
        does not parse or no such task exists.
    
````

### read_board

````text
Every task of a run, finished or not. The reporting stage uses this.

    Args:
        run_tag: which run; "" reads the whole board.
        trial_start: inclusive trial bound for current-loop scheduling.
        trial_end: exclusive trial bound for current-loop scheduling.
        feedback_before_trial: return only the latest 12 terminal tasks before this
            trial, matching the iterative-discovery feedback contract.

    Returns:
        JSON list of tasks with what each stage left on them, including the ones that
        did not finish and why.
    
````

### read_results

````text
Every finished result of a run. The reporting stage reads this.
````

### read_question_catalog

````text
Duplicate avoidance for primary generation: current-run knowledge text only.

    No performance, importance, prior rationale or historical mixed-policy questions
    are exposed. Missing policy fails closed rather than reading the legacy bank.
    
````

### read_questions

````text
What this project has already thought to ask. Read this before proposing more.

    The question bank spans runs. That is the point of reading it: without it every run
    starts from nothing and re-proposes the questions the last run already worked
    through, which looks like progress and is not.

    Args:
        status: "open" for questions still worth using, "exhausted" for ones retired,
            or "" for both. Cleared memory is excluded; historical evidence keeps its question IDs.
        limit: how many to return, newest first. The default is high enough to be the
            whole open bank in practice — a caller that sees only the newest slice
            proposes against a partial memory and re-asks what fell off the end, which
            is the failure this tool exists to prevent. ``record_question_outcomes``
            retires used-up questions, so the open list does not grow without bound.

    Returns:
        JSON list. Each entry carries the question ``text``, the ``okf_tags`` it was
        grounded in, the ``rationale`` for asking it, and how it has done so far —
        ``times_used`` and ``best_auc``. The last two are empty until a question has
        been through a wave. ``claimed_run`` and ``claimed_by`` say whether some run is
        working it right now; both empty means nobody is.

        **A claimed question is still listed here.** This tool answers "what has this
        project thought to ask", which does not stop being true while somebody is asking
        it. Hiding claimed rows would make the bank look emptier than it is to the
        curator, which is exactly how it would propose a duplicate of the question
        another worker has in hand.
    
````

### claim_question

````text
Take one open question out of the bank, so no other agent sets out from it.

    The hypothesis stage's equivalent of ``claim_task``. The other three stages take work
    off the board; this stage **creates** the work, and what it needs to not collide over
    is the question it starts from. With two hypothesis agents seeding one wave, both
    would otherwise reach for the newest question in the bank and the wave would spend
    twice to investigate one thing.

    Args:
        run_tag: the run you are working. It is recorded as the holder, because the
            driver gives a whole run's questions back at once when its wave has finished
            seeding.
        worker: who you are — the name you were given in your instructions. Recorded
            beside the run so a person reading the bank can see which of that run's
            workers took which question.
        stale_after: seconds a claim may stand before it is treated as abandoned and the
            question may be taken again. This is what keeps a run that died mid-wave from
            removing its questions from the bank for good.

    Returns:
        JSON with ``question_id``, the question ``text``, and the ``okf_tags`` it is
        grounded in — pass the id and the text on to ``create_task``. When the bank has
        nothing open left it returns ``{"question_id": null}``: there is nothing to ask,
        so stop. Do not invent a question, and do not re-use one you were not handed.
    
````

### propose_questions

````text
Add questions to the bank. Duplicates are dropped, not rejected.

    Each question needs ``okf_tags``: which branches of the knowledge source it is
    grounded in. This is enforced rather than encouraged. A question no corpus branch
    can answer still gets answered by the hypothesis agent — with citations it had to
    invent, because being unable to find support is not an outcome the stage has. The
    tag requirement is where that becomes impossible instead of merely discouraged.

    Args:
        questions: Array of objects (a JSON-encoded array is also accepted).
            This required outer argument contains every proposal. Put rationale,
            predictor_concepts, proposed_mapping, source_ids, okf_tags and (for
            source-first OKF questions) concept_origins inside
            each proposal, not at the top level of the tool arguments. Keep
            rationale concise and complete the entire array before commentary.
            Supply predictor_concepts (concrete phenotype/measurement names),
            source_ids (exact document IDs from the permitted OKF reader), okf_tags (array of corpus tags), and rationale.
            Under okf_source_first_v1, concept_origins is required inside EACH question:
            one object per predictor_concept, in the same order, with concept,
            packet_id, source_id and evidence_quote copied from okf_browse.
            Do not put origins beside the outer questions array or inside rationale.
            No Knowledge questions omit concept_origins and use no OKF sources.
            Omit text and target:
            the server binds both to the fixed run outcome. For follow-up questions,
            also supply parent_task_ids from the provided feedback and learning_goal
            explaining what the new experiment tests. Never use graph edge types as
            predictor concepts. Check available tags with okf_list_domains.
        origin_run: which run proposed these. The driver fills this in.
        origin_wave: which wave within that run.

    Returns:
        ``{"added": [...], "duplicates": [...], "skipped": [...], "rejected": [...]}``.
        ``duplicates`` are word-for-word repeats. ``skipped`` are questions on the same
        tags whose wording is a reword of one already banked; each carries
        ``duplicate_of`` and ``similarity`` so the caller can see *which* question it
        collided with and go somewhere else instead of guessing. Neither is an error —
        both mean the generator converged on something already known, which is worth
        seeing. ``rejected`` is questions dropped for having no tags, with the reason.
    
````

### record_question_outcomes

````text
Fold a finished run's scores back into the question bank, and retire used-up ones.
````

### no_knowledge_tasks_must_not_contain_source

````text
No-knowledge tasks must not contain source IDs or knowledge paths
````

### context_retrieval_is_not_enabled_for_this

````text
Context retrieval is not enabled for this execution
````

### task_iteration_does_not_match_the_assigned

````text
Task iteration does not match the assigned question
````

### question_and_hypothesis_must_match_the_fixed

````text
Question and hypothesis must match the fixed-target contract exactly
````

### okf_ablation_tasks_must_not_claim_knowledge

````text
OKF ablation tasks must not claim knowledge source IDs
````

### grounded_feature_columns_and_knowledge_concept_ids

````text
Grounded feature columns and knowledge concept IDs are required
````

### task_no_longer_matches_its_fixed_target

````text
Task no longer matches its fixed-target question
````

## Context payloads

### this_is_an_index_not_the

````text
This is an index, not the full evidence. Use read_context_payload with this reference and a JSON pointer to inspect omitted fields before relying on them. Never infer missing values or rerun a completed tool merely to recover its output.
````

### use_a_nonnegative_offset_and_a

````text
Use a nonnegative offset and a limit from 1 to 12000
````

### use_a_json_pointer_starting_with

````text
Use a JSON pointer starting with /
````

### use_exact_field_pointers_from_this

````text
Use exact field pointers from this index to read only needed evidence. For another page, keep reference and pointer unchanged and use next_offset.
````

### previously_retrieved_page_omitted_from_this

````text
Previously retrieved page omitted from this request's context. Read the SAME reference, pointer and offset again only if needed; do not rerun the source tool.
````

### context_store_must_not_be_a_symlink

````text
Context store must not be a symlink
````

### context_payload_must_not_be_a_symlink

````text
Context payload must not be a symlink
````

### invalid_context_reference

````text
Invalid context reference
````

### context_symlinks_are_not_allowed

````text
Context symlinks are not allowed
````

### context_payload_integrity_check_failed

````text
Context payload integrity check failed
````

### invalid_array_index

````text
Invalid array index
````

## Matcher

### supply_1_40_nonempty_concepts_at

````text
Supply 1–40 nonempty concepts, at most 1000 characters each
````

### use_top_k_1_100_and

````text
Use top_k 1–100 and a nonnegative offset
````

### concept_batch_is_too_large_for

````text
Concept batch is too large for an inline CSV response; use fewer or shorter queries
````

### describe_matcher

````text
Report what the matcher is holding: entry counts, the floor, the artifacts.

    Operational tool — not exposed to the agents. Use it to confirm the cache was
    built against the cohort you think it was.
    
````

### match_concepts

````text
Find CSV candidates for each concept by cosine similarity, with no cutoff.

    This tool reads CSV catalog metadata only, never OKF or patient values. It is
    available in both OKF-based and No Knowledge hypothesis-mapping conditions.
    No code/name bonuses, medication identity filters or categorical expansion.
    Scores are similarity, not verified meaning or biomedical evidence.

    Args:
        concepts: 1–40 concepts; batch them in one encoder pass.
        top_k: Maximum page size, 1–100 (default configured 8). Long responses
            shorten pages automatically; follow each returned next_offset.
        offset: Zero-based offset; use returned next_offset for lower-ranked candidates.
        threshold: Deprecated; ignored. No score threshold excludes a candidate.
        feature_type: Deprecated; ignored. All eligible catalog types are searched.

    Returns:
        results with concept, candidates (feature_name, feature_type,
        similarity_score, absolute rank), next_offset and retrieval_id for new
        executions. Copy retrieval_id and the exact concept used for this search
        as matcher_query into each selected feature_mapping. Preserve the assigned
        question concept separately. Candidates are not automatic final selections.
    
````

### match_concept

````text
Search one CSV concept. Same no-cutoff ranking and pagination as match_concepts.

    Copy retrieval_id and matcher_query into the final mapping. Use next_offset
    to inspect lower-ranked alternatives. No OKF or patient rows are accessed.
    Legacy threshold and feature_type are ignored.
    
````

## Okf

### use_only_listed_filters_put_topics

````text
Use only listed filters. Put topics such as HIV in queries; omit filters for no additional restriction.
````

### offset_must_be_a_nonnegative_integer

````text
offset must be a nonnegative integer
````

### queries_must_not_be_empty

````text
queries must not be empty
````

### no_domain

````text
no domain {domain!r}
````

### unknown_filter_value_search_was_not

````text
Unknown filter value; search was not executed.
````

### choose_an_available_value_or_explicitly

````text
Choose an available value or explicitly omit the filter. Put topics such as HIV in queries. No filter was changed automatically.
````

### no_document_matches

````text
no document matches {filters!r}
````

### refs_must_not_be_empty

````text
refs must not be empty
````

### no_document_answers_to_that_reference

````text
no document answers to that reference
````

### outside_which_this_run_is_confined

````text
outside {locked_filters}, which this run is confined to
````

### no_section

````text
no section {section!r}
````

### missing_execution_or_invalid_collection

````text
Missing execution or invalid collection
````

### invalid_random_read_position

````text
Invalid random read position
````

### random_reading_is_unavailable_for_this

````text
Random reading is unavailable for this condition
````

### collection_differs_from_the_frozen_sampling

````text
Collection differs from the frozen sampling policy
````

### the_sampling_policy_fixes_the_draw

````text
The sampling policy fixes the draw size
````

### specify_count_1_to_5_only

````text
Specify count (1 to 5) only on a subsequent draw
````

### provide_a_nonempty_list_of_nonempty

````text
Provide a nonempty list of nonempty search topics
````

### supply_a_nonempty_endpoint_phrase

````text
Supply a nonempty endpoint phrase
````

### source_first_browsing_requires_an_execution

````text
Source-first browsing requires an execution configuration
````

### origin_wave_offset_and_text_offset

````text
origin_wave, offset and text_offset must be nonnegative integers
````

### source_first_okf_browsing_is_not

````text
Source-first OKF browsing is not enabled for this condition
````

### unknown_discovery_collection

````text
Unknown discovery collection
````

### source_specific_reading_requires_a_source

````text
Source-specific reading requires a source ID and the typed reading policy
````

### use_an_existing_domain_slug

````text
Use an existing domain slug
````

### direct_source_lookup_is_unavailable_for

````text
Direct source lookup is unavailable for this execution
````

### use_text_offset_to_continue_reading

````text
Use text_offset to continue reading one source_id
````

### source_id_not_found_in_the

````text
Source ID not found in the permitted documents
````

### select_a_valid_row_id_returned

````text
Select a valid row ID returned for this source and collection
````

### use_a_path_id_to_read

````text
Use a path_id to read a table row
````

### no_narrative_passage_here_select_a

````text
No narrative passage here; select a row ID or another passage
````

### search_knowledge_document_metadata_using_topic

````text
Search knowledge document metadata using topic words in queries (comma-separated). Use okf_list_domains first. Optional filters select ONLY the corpus categories listed in this schema; omit filters for no additional restriction. The retired fields argument accepts only an empty string; use filters instead. HIV can be a query word without being a category. Never guess category values. All supplied filters must match the same document; run confinement is always enforced. k limits results per query (maximum 20); domain and tags optionally narrow further. After a rejected request, correct it using the returned choices; do not repeat the same invalid request. Existing agent step limits still apply.
````

### okf_list_domains

````text
List the bundle's domains and how many documents each holds.

    Call this first. It is the cheapest possible picture of what the knowledge source
    covers, before a single search is spent finding out.

    Returns:
        JSON with domains (slug, title, documents), total, and — if any file was passed
        over — skipped, naming each one and why. A non-empty skipped list means the
        bundle holds files this surface did not read; report it rather than assuming the
        total is the whole bundle.
    
````

### okf_search

````text
Search the bundle by what its authors said each document is about.

    Titles, tags, descriptions and journals are searched. **Bodies are not.** A hit
    therefore means the bundle says this document is about your query — not that the
    word appears somewhere inside it. Search by idea, not by column name — a column
    name lives in the body or in the data, never in the title of a paper.

    The score is the sum of (the field's weight) x (the worth of the word that
    matched). It carries no absolute meaning and is used **only to order the results
    within one search.**

    Args:
        queries: comma-separated; each is searched separately and results are merged.
            e.g. "adherence to therapy, viral load monitoring"
        k: results per query. Default 8, raised to at most 20.
        domain: restrict to one domain slug; "" = all. See okf_list_domains.
        tags: comma-separated; keep only documents carrying ANY of these tags.
        filters: Structured branch choices from okf_list_domains.filter_options.
            Omit for no additional restriction. Never infer a category from a topic.
        fields: Legacy front matter equalities, `key=value` separated by commas — e.g.
            "terminus_kind=sud" or "mechanism_family=treatment-toxicity,terminus_kind=sud".
            **ALL of them must hold**, which is what names one branch of the bundle.
            Use this and not `tags` to ask for a branch: this bundle's `terminus_kind`
            field says `psychiatric` on 212 documents and only 81 of them carry the
            matching tag, so the same question asked through `tags` quietly shows a
            third of the answer. Which keys exist is a property of the bundle, not of
            this tool; okf_list_domains and okf_read show what a document carries.
            A run may be confined to one branch from outside, in which case this
            argument may narrow further within it and an attempt to leave it is
            answered with an error naming the branch.

    Returns:
        JSON with one entry per query: its hits as catalogue rows (id, title, domain,
        tags, journal, published, strength, n, pmid) with a score, ordered best first.
        Open the promising ones with okf_read.
    
````

### okf_read

````text
Read OKF documents and persist failed references in this run's source audit.

    refs: comma-separated document IDs or paths returned by search.
    section: exact heading, empty for full text, or "auto" for KG Instances /
        literature Bottom line (full text if neither exists). The response lists
        actual headings; copy them exactly for subsequent evidence reads.
    max_chars: 0 means no truncation. Truncation is explicitly marked.
    The read journal records reference/status metadata. New evidence-review runs
    also keep bounded returned excerpts in a private index for quote checks.
    Relation labels describe graph edges, not clinical predictors.
    
````

### okf_read_random

````text
Draw a replayable batch of distinct source units, with no query or relevance ranking.
````

### okf_source_overview

````text
Provide a bounded, source-balanced reading before the first model search.
````

### okf_search_literature

````text
Find published-study evidence documents in the permitted OKF corpus.
````

### okf_search_addiction_kb

````text
Find AddictionKB documents outside its link-prediction collection.
````

### okf_search_link_predictions

````text
Find predicted endpoint rows and topic-matched documents in the predictions collection.
````

### okf_search_prediction_edges

````text
Find a literal topic phrase in either endpoint of a Predicted Edges row.
````

### okf_browse

````text
Read a page in catalog order or open a permitted document by its full source_id.

    domain: exact slug from okf_list_domains, or empty for all permitted domains.
    offset: document page offset (next_offset is returned); two documents per page.
    text_offset: character offset within each document for reading later source text.
    origin_wave: controller-supplied zero-based Pipeline/Replicate position.
    Cite returned packet_id and exact source text in concept_origins at submission.
    
````

### okf_read_literature_passage

````text
Read a bounded passage of a literature review at a search hit.
````

### okf_read_graph_path

````text
Read one identified existing-graph path, or a narrative passage when no row is specified.
````

### okf_read_predicted_edge

````text
Read one identified predicted edge, or prediction-document prose when no row is specified.
````

### lock_var_raw_r_is_not_a

````text
{_LOCK_VAR}={raw!r} is not a filter: {e}
````

### filter_key_r_requires_a_non_empty

````text
filter {key!r} requires a non-empty string
````

### conflicting_legacy_and_structured_filter_for_key

````text
conflicting legacy and structured filter for {key!r}
````

### incomplete_audit_write

````text
incomplete audit write
````
