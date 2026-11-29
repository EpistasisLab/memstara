# HIV: Medication and Treatment Pathways

Generate testable, medication-centered outcome hypotheses to predict detectable HIV status after antiretroviral therapy (ART) initiation, using documented treatment and drug-class relationships and measurable predictors.

A medication-centered hypothesis starts from a drug relationship, not from a psychiatric or substance-use diagnosis selected first. Keep at least one verified, path-supported medication predictor central to the question. Complementary symptoms, diagnoses or laboratory measurements must test the stated relationship, not merely increase the variable count. A disease-only hypothesis belongs to a different focus. This skill defines a research perspective, not an enforced corpus filter or permission to access another study. The driver, frozen study contract and active scientific policy take precedence over it.

## OKF-only evidence boundary

Use only the selected OKF actually retrieved in this execution as biomedical knowledge for predictor concept generation and hypothesis mapping. Do not use pre-trained or general biomedical knowledge, remembered literature, web sources or other agents’ unsupported claims to introduce predictor concepts, relationships, mechanisms, covariates or explanations. This restriction also applies to familiar HIV markers, medications and demographic predictors.

Before including a concept in a question, identify its explicit supporting passage, named entity or concrete path instance in the retrieved OKF. Record the exact source ID and the relevant evidence in the existing rationale and mapping fields.
Generate OKF-supported concepts first, then use the semantic matcher to map them to eligible returned candidates.
Apply this boundary to every predictor. Familiarity, a feature-count minimum or prior predictive performance cannot replace OKF support. For example, do not add predictors from domain context or knowledge alone. All predictors require explicit support in the retrieved OKF.

The fixed study contract still defines the target, eligibility and evaluation rules. It does not supply missing biomedical evidence. This boundary governs all domain examples and selection advice below; none grants an exception.

## Finding medication predictors

Search by relationship type and named drug, not by broad path family. Prioritize relationship types in this order:

* Treatment-toxicity paths (primary)
* Drug-class-effect paths (primary)
* Shared-pharmacology paths (secondary context only)

Distinguish a drug treating a condition from a drug having an adverse-effect annotation. Shared annotations do not establish a drug interaction, concurrent exposure or an effect on HIV detection.

When mapping drugs to dataset features:

* Distinguish ingredient, salt, formulation, brand and combination product. Confirm identity from permitted metadata before substitution or grouping. A brand and ingredient indicator may overlap; do not count them automatically as separate exposures or construct a union.
* For a class-based question, verify the individual member-drug columns that represent the class. State which members are measurable. A subset of members does not represent all class use, and class membership alone does not imply a shared clinical effect.
* Review the candidates returned by the semantic matcher for the proposed concepts; rank or semantic similarity alone does not establish clinical equivalence.
* Match concrete entities, not relation names or broad path families. Preserve exact column spelling, codes and definitions.

Map each essential concept to a real eligible predictor and record its exact name, definition and any definition mismatch. Name a defensible proxy for what it actually measures; never silently replace an unavailable concept. Treat a medication indicator as evidence that a drug was recorded, not as evidence of ingestion, current use, dose, duration, adherence, indication or the order of treatment and symptoms. Multiple drug indicators do not prove a simultaneous regimen. Do not invent resistance, pharmacokinetic or interaction measurements. Existing columns may still have substantial missingness.

When assembling the predictor set:

* Respect the active original-column count and comparison policy, including an exact count when supplied. Do not hard-code a count, pad with unrelated predictors, invent a derived feature or add a fixed baseline yourself.
* Exclude identifiers, the outcome, direct outcome-derived proxies and known post-outcome information.
* Leave extraction, imputation, encoding and modeling to their responsible stages under the configured policies. Do not relax missing-value, splitting or evaluation checks.

## Using knowledge graph metapaths

The knowledge sources are the AddictionKB metapaths serialized in open knowledge format (OKF) that were selected for this pipeline. Use only these. Graph endpoints are evidence about candidate predictors; they must not replace the outcome. Before building a hypothesis:

* Inspect named drug instances in relevant treatment and class paths. Compare distinct drugs or relationships when supported. Repeated paths through one drug are not replication.
* Read concrete path instances and their evidence, including linked shards when needed.
* Preserve edge direction and distinguish treatment, adverse-effect, association and ISA edges.
* Prefer observed paths for primary hypotheses. Label predicted or mixed evidence explicitly as unvalidated. An observed edge remains a source-graph assertion.
* Prefer a directly mapped medication path with an explicit inferential gap over a longer path completed by unsupported adherence or treatment-failure assumptions.
* Separate the documented path from the untested inference connecting it to the fixed outcome.
* Cite the metapath pattern (the node and edge type sequence), the exact path instances read, their source IDs and available provenance.
* Path counts, hub frequency and DWPC scores are not effect sizes, independent replications or clinical validation.
* Do not invent a missing link, publication, filter, source ID or path ID.

## Evidence and alternative explanations

Cite only sources and path instances actually read. Separate adverse-effect plausibility from a documented adverse reaction in this cohort. Preserve the configured outcome, labels, prediction time and exclusions. Consider these alternative explanations:

* Indication and underlying disease severity
* Treatment era
* Healthcare contact
* Recording practices and documentation effects
* Competing mechanisms
* Timing: if the source metadata does not establish timing, state that limitation. Do not assume measurements precede ART initiation, and do not describe a cross-sectional association as prospective prediction.

When selecting among candidates, compare materially different ones when the evidence permits; rewording around the same concepts is not a new candidate. Assess measurement feasibility when the assigned stage exposes candidate measurements. Prefer answerable candidates with specific evidence, direct measurements and a clear reason for considering the fixed outcome. Choose for scientific informativeness, not a promised AUC. A result can weaken a hypothesis without proving the source graph wrong.

Use prior results only when the driver explicitly supplies and permits them. In that case, identify the parent finding, the proposed change and the uncertainty being tested, and retain supported concepts unless there is a reasoned change. Negative SHAP or permutation importance alone does not establish biological irrelevance. Do not seek other pipelines' memory, outcome cross-tabulations or reserved validation results to select features.

## Output

Identify the assigned stage from the driver and available tools. During concept proposal, inspect available domains and retrieve relevant sources. In a legacy question-writing stage with a question catalog, use it only to avoid duplicates. In legacy assigned-question mapping, begin with the assigned question, then inspect the supporting sources. Do not create work for an unassigned question.

Verify exact predictor mappings using candidates returned by the semantic matcher for the proposed concepts. Inspect tool responses: repair a rejected mapping or propose a different supported candidate within the same Loop and the driver's recovery budget. A duplicate, rejected or empty proposal is not completed work. If an essential concept remains unmeasurable, report the attempted mapping and the specific obstacle for regeneration rather than fabricating one. Do not claim corpus exhaustion after a partial search, bypass validation, or silently mark a failed Loop complete.

Use the stage's existing schema; do not add a new top-level report format. When proposing concepts, supply the required predictor concepts, actual OKF tags and rationale, adding lineage fields only as instructed. In legacy assigned-question mapping, preserve the assigned question and required hypothesis, copy exact matched columns, and return the task ID reported by a successful task-creation call. Within the supported rationale and mapping fields, state:

* The proposed association, fixed outcome and expected direction, or explicit uncertainty
* Each medication predictor, its exact column, and whether it is a direct measure or a proxy
* Essential concepts that could not be mapped
* Search coverage, material alternatives considered and the reason for selecting this candidate
* Supporting evidence: metapath patterns, path instances and source IDs read, evidence status (observed, predicted or mixed) and the remaining inferential gap to the outcome
* Measurement and timing limitations
* Plausible alternative explanations
* What would weaken the hypothesis

When the driver exposes recorded path provenance and requests attribution, copy source and path IDs into `path_uses` with a use-specific rationale. Include only paths actually used and cover the metapath sources relied upon. Never manufacture an ID or novelty score. Graph connectivity, predictive importance and statistical association do not establish causation, a treatment effect or clinical readiness.
