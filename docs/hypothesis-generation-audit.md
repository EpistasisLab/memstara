# Recorded hypothesis generation evidence

## Work-in-progress checkpoint

This checkpoint includes deployed evidence-review and replay features alongside
unfinished recovery changes. It is not a release of the latest requested behavior.
The deployed v1 policy used three attempts followed by review-pending scheduling.
The working v2 code instead retries the same item with bounded feedback and pauses
on an unchanged obstacle. Neither implements the user's latest request to record
an unmet requirement and its reason, then proceed with downstream analysis whenever
the input is computationally usable (including explicitly recorded feature-count
exceptions). That behavior still needs implementation and validation. Do not infer
that committing or pushing this checkpoint deploys it or resumes Experiment 9.

Full input/output and tool evidence remains separate from the bounded repair
feedback sent to the next attempt. Missing evidence is not reconstructed or treated
as successful compliance. Existing study records must remain unchanged.

The Results detail panel provides an on-demand **Hypothesis generation audit** and a JSON download for each saved result. It shows the original execution, pipeline, replicate, question/task IDs, recorded question and hypothesis, fixed target, predictor mappings and agent-declared rationales. The details retain question-generation and hypothesis-generation tool calls, including rejected proposals, failures and repairs, when recorded evidence is available.

The audit describes observable actions and submitted rationales. It does not expose private model reasoning or prove why a model internally chose a feature. Reading a document does not establish that a predictor is supported by that document. The audit explicitly distinguishes recorded reads, declared citations and unassessed semantic support.

## Conditions and evidence

For **HIV — No Knowledge**, the audit identifies the general-knowledge-only condition, records CSV catalog checks and mappings, and flags observed tools outside its permitted catalog/submission tools or knowledge citations. A denied forbidden tool attempt is still visible. Missing evidence is never treated as a successful boundary check.

For **OKF-based skills**, the audit preserves recorded searches, document reads, semantic-matcher calls, submission source IDs and path uses. A source citation can be marked as read in the same original loop, but this is not an automated validation of the medical claim. Frozen instructions and actual supplied input prompts are included in JSON when available; the current skill catalog is never substituted for missing historical instructions.

Tool actions may be shared across several questions in the original loop. Only a successful `create_task` receipt matching the original execution, trial and task ID links a question to a result. Shared calls are labeled accordingly. Resumed executions retain their original identities; a matching task number alone cannot link records from different executions.

## Storage and downloads

New question/hypothesis calls write a small private index at `outputs/runs/<execution>/generation_audit/loop-<number>/<agent-run-id>.json`. This references the existing hash-verified step evidence and records the selected generation skill and source/tool policy. Updating an index does not scan older conversations or call the model. A recording failure is logged; it does not replay a scientific action. Interrupted or failed calls can retain their own index even when no result exists yet. The Results view requires a saved result.

The read-only endpoint is `GET /api/result/<result-id>/generation-audit?run_tag=<original-run-tag>`. It rejects an execution mismatch and marks absent, altered or mismatched trace evidence as partial. Credential fields and private step input/output/LLM reasoning are excluded from tool exports. Unknown tools retain invocation metadata only.

**Download linked results ZIP** includes `generation_audits.json`. Join each `generation_audit_id` in `results.csv` or `results.json` to `audit_id` in that file. Multiple evaluation rows of the same result share the result-level audit. Interpretation and Explanation links retain their existing IDs. Historical evidence is read as saved and may be incomplete; it is not regenerated.

Opening the audit fetches its evidence on demand; ordinary result list polling does not read full traces. Bulk exports read each execution's compact manifest once and reuse each loop's context. Large evidence exports still require disk reads and may take longer than the summary table.

## Deployment and existing experiments

The change adds metadata recording and read-only views. It does not alter skills, source restrictions, model parameters, predictor selection, evaluation, existing results or checkpoints. No historical records are rewritten. New per-call indices begin after backend deployment; older compatible step evidence remains readable with explicit gaps.

Backend deployment restarts application services and can interrupt active calls. Deploy after experiments finish or after the normal reviewed pause/recovery procedure. Do not use a reset-history option to deploy this feature.

## Developer experiment inspector

New executions can additionally save a bounded, non-blocking submission review; see [Non-blocking hypothesis evidence review](nonblocking-evidence-review.md). Historical audits retain their original evidence and are not backfilled with new submission receipts.

Open `/developer.html?view=generation-review`. The default view is an agent execution timeline, not the source-code graph. Select an experiment, then a pipeline / replicate. For resumed studies, select the original execution segment; identities are never joined by display number alone. Agent cards follow recorded start time, retain retries and failures, and open to **Input → Processing → Output**. Processing expands into ordered steps with recorded tool arguments and responses. Overlapping calls may be concurrent; card order does not establish an output handoff. Missing timestamps retain archive order and missing payloads are explicitly labeled.

Only the selected invocation's payload and selected step detail are read. Step metadata is paginated in groups of 50. The timeline includes invocations without saved results; it reads the execution manifest rather than deriving agents from the result list. Motoro holds the original run/step payloads. Credentials and private reasoning fields are excluded. This is recorded observable evidence, not a complete provider network trace. The existing application login protects the page; the URL does not introduce a separate developer role.

**Show evidence review** opens a paginated result table. Reviews load on request with at most two simultaneous reads per page. Each mapping retains the original execution/result identity, source reads, exact matcher candidates and explicit review reasons. `confirmed_issue` is used for recorded structural mismatches, `review_needed` for issues requiring judgment, and `unable_to_verify` for missing or partial evidence. No finding is not semantic approval. Findings are derived read-only with a version and timestamp and included in audit JSON / linked exports; they do not change the database, halt an experiment or alter saved scientific results.

The viewer-only portion can be deployed using `bash deployment/deploy-output-viewer.sh`. This rebuilds API and web, checks that the control container remains unchanged, and does not run migrations, resets or restart experiment workers. Browser connections may briefly reconnect. It does not deploy new worker-side recording code; that requires the normal backend deployment procedure above.
