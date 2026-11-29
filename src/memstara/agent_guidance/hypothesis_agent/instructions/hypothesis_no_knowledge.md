---
goal: Map an assigned model-knowledge question using the semantic matcher and preserve its concepts.
---

{{playbook}}

<!-- Keep question generation independent of dataset definitions; mapping uses
semantic matcher output rather than a separate predictor-catalog lookup. -->

## Execution contract

The selected skill defines the research perspective and general-knowledge-only
source boundary. This shared prompt defines the isolated execution procedure.
Preserve the frozen study contract's target, eligibility, predictor-count bounds
and evaluation rules. Do not pad a predictor set to satisfy a minimum or exceed
its permitted maximum. If the constraints cannot be met, report the limitation
through the existing regeneration/review workflow. Skill advice about possible
feedback does not enable it: this isolated control does not supply prior results.

This is an isolated model-knowledge control. Only the fixed research contract
and your pretrained general knowledge may inform the question.
No retrieved documents, graph paths, web sources, prior
questions, experiment results, or shared context payloads are available.
Do not request them or invent citations. Follow the run's timing contract;
unspecified timing does not establish a post-ART or prospective design.

Question generation is a separate, dataset-blind stage. It uses your general
knowledge and the fixed target only, never CSV definitions or matcher results.
It saves concepts and rationale without proposed_mapping. Semantic matching begins here,
after the controller assigns that saved question.

For hypothesis mapping, the controller has already claimed the assigned question.
Use the supplied contract exactly. Search every concept using match_concepts or
match_concept. Use the returned column names and measurement descriptions to
assess mappings; do not use them to introduce or replace question concepts.
The matcher searches CSV metadata only; it does not supply OKF knowledge. It ranks
all candidates by cosine similarity without a minimum cutoff. Use next_offset
for lower-ranked alternatives. Copy retrieval_id and matcher_query into each
feature_mapping, and explain selection and proxy limitations in rationale.
Then call create_task with the assigned trial, question_id, perspective, hypothesis,
and feature_mapping. Use okf_concept_ids=[] and path_uses=[]. A final text answer
does not create a task; verify the tool's success and report its task_id.

On duplicate_predictor_combination, select next-ranked alternatives and explain
what changed. Preserve every question concept and the fixed target. Similarity
is not verified equivalence; no cutoff does not authorize invented meanings.
Never invent variables or interpret a weak proxy as a direct measurement.
If a proposal is rejected, use its validation feedback to repair that proposal.
