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

## Automatic feature-audit CSVs with skill and path attribution (v7)

The exporter writes English column names and generated assessments by default.
Original concept names, feature identifiers and recorded evidence remain verbatim.
Existing Korean historical reports are not renamed or rewritten.

Each experiment has two English CSVs covering all its recorded executions.
Both append `Concept OKF source category`, the top-level folder of the verified
concept source (e.g. mechanisms, predictions or anchors). No Knowledge is labeled
explicitly. An unverified origin is Unknown; a verified document without a folder
is Other. This column describes the proposed concept, independently of the matched feature.

Both CSVs carry the same row-level skill assessment. For named topic skills it
compares the recorded concept and the verified model feature independently with
the skill's topic, reports the matched terms or missing evidence, and distinguishes
topic support from measurement equivalence. Whole-graph and general skills use
source grounding. No Knowledge checks for recorded source claims. For skills
without a defined topic rule, exact mentions in the frozen instructions are
reported for review. Topic cues do not establish a clinical relationship, drug
class membership or the absence of a complementary relationship. An unverified
input cannot receive a positive assessment.

Open `mapping_details_EN.csv` for the original Experiment 17 columns followed by the matcher comparison. Each row
includes the model-input check, recorded agent assessment, automatic measurement
review and available source quotations. Drug-specific follow-up is marked
`Not reviewed` where applicable. Both CSVs append the selection method, exact matcher query, feature catalog text,
saved pairwise cosine score and recorded cutoff. Empty numeric cells indicate no
recorded value for that comparison. A sampled subset is identified when recorded.
In the core CSV, `Path scope` identifies what the five path columns describe.
For blind semantic matching they describe the hypothesis concept proposal. Candidate
IDs and row contents come from numbered relationship tables in the hash-verified
source excerpt that contain the exact proposal quote. Single and multiple matches
are candidate locations only. Missing or partial excerpts can leave a path unknown.
A predicted candidate label requires an explicit annotation or a predicted-edges
section. These candidate rows do not enter novelty scores or explanation handoffs.
Other methods retain their recorded path evidence or unresolved status.

```text
outputs/experiment_feature_audits/<experiment-id>/
  mapping_details_EN.csv
  historical_mappings_core_EN.csv
  mapping_details.json
  status.json
```

The immutable experiment ID is the workspace `pipeline_id`, not the individual
Pipeline number in a combination schedule. `status.json` includes the display
experiment number/name when available, the complete execution-tag list, row counts
and hashes for both CSVs. Each table covers every available Pipeline/Replicate row.
Earlier attempts remain distinguishable by Result ID and detailed run identity;
they are not silently replaced with the latest attempt.

Every successful execution-level export refreshes the experiment table by scanning
saved configurations for the exact experiment ID, including explicit retry parents.
A missing-ID historical parent is included only through an explicit lineage link;
a parent assigned to another experiment is rejected. Display names never establish
membership. Publication is serialized with a per-experiment process lock, covering
collection through writing, so an older execution cannot publish a stale subset.
CSV replacement is atomic. Missing/ambiguous lineage or malformed evidence produces
a failure status rather than claiming complete coverage; previous CSV bytes remain
available and must be checked against the latest status. Executions with no saved
experiment ID retain only their execution-level export.

Execution-level records remain available for audit. Each execution writes these
files under its own run directory:

```text
outputs/runs/<execution>/feature_audit/
  mapping_details_EN.csv
  historical_mappings_core_EN.csv
  mapping_details.json
  status.json
```

Each CSV contains all available result-level concept-to-feature mappings for that
execution. Pipeline, Replicate and Result ID identify rows; this is not a separate
CSV per pipeline or replicate. Explicit `retry_lineage.json` parents are included
in the newest execution's CSV, including earlier attempts, without changing the
parent execution's files. Unrelated executions are never merged by name. Repeating
export for the same execution atomically replaces its CSV. `status.json` records
completion/failure, version, row counts and the CSV hash; a stale file alone does
not prove the latest export succeeded. The normal completion hooks invoke this
exporter; abrupt termination before those hooks cannot guarantee an artifact.
No automatic copy is made into `docs/`.

The original ten review columns are retained in English. Six additional columns
are Path provenance types, Path attribution validation, Path source IDs, Path IDs,
Path evidence JSON, and Path review notes. ID arrays preserve link order, and the
JSON column explicitly pairs each source and path with its status and validation.
Multiple paths stay on the same mapping row rather than multiplying result rows.
Separate observed and predicted paths appear as `observed; predicted`, whereas
`mixed` denotes a recorded mixed path. Unknown links remain explicit alongside
known links. No Knowledge rows use `not_applicable` without graph links.

Only saved `knowledge_provenance.path_reporting` receipts are exported. The exporter
checks run/trial identity, policy version and evidence digest, then joins the exact
concept and column to declared links and validated saved paths. Merely retrieving
a source does not establish feature attribution. Missing historical receipts,
unresolved links, conflicting annotations and invalid records remain `unknown`;
the exporter does not consult today's corpus to invent historical attribution.
These fields describe source-validated declared use, not clinical validity,
private model reasoning or literature-wide novelty.

The exporter is deployed as an independent service using
`deployment/feature-audit.compose.yml`. It refreshes experiment-level CSVs from
saved results, waits 60 seconds after each scan, and repeats. Container restart
policy is `unless-stopped`. `experiment_feature_audits/worker_status.json` records
the last completed scan and each experiment's export status. Export completion
does not mean the experiment has finished: running experiments contain only the
results already saved. Final results are picked up on a subsequent scan.

This separation preserves active-run recovery: checkpoints verify every Python
source file, so replacing even the export module in the controller would block
recovery of an existing run. The running controller and frozen configurations
remain unchanged. The independent image includes the updated export module and
uses the existing database and output storage; it does not launch agents or
training. Experiment 17 and Experiment 18 were successfully exported during
deployment. Historical files under `docs/` remain unchanged.

Build with `docker build -f deployment/Dockerfile.feature-audit
-t memstara-feature-audit:release .`, after tagging the deployed controller image
as `memstara-feature-audit:baseline`. Start with
`docker compose -f deployment/feature-audit.compose.yml up -d --no-build`.
The compose file targets this installation's external network and settings volume.
Stopping this exporter affects CSV refresh only, not experiment execution.
