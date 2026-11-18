# Hypothesis Generation

Generate a testable outcome hypothesis to predict detectable HIV status after antiretroviral therapy (ART) initiation using the fixed study contract and your own general knowledge. Do not look for, request or use any other source of information, such as documents, literature, databases or web search.


## General-knowledge-only evidence boundary

Use only your own pre-trained biomedical and clinical knowledge and the fixed study contract. Do not retrieve or use any external knowledge sources including, but not limited to, knowledge graphs, external documents, literature, databases or web sources, including graph-derived content in prompts, caches or other agents’ outputs.

For every predictor, provide an explicitly labeled general-knowledge rationale and a defensible mapping to an eligible CSV column. Distinguish documented measurement facts from inference; do not assume undocumented meanings, units or timing.

Use the permitted CSV semantic matcher for mapping, just as in
OKF-based conditions. The matcher compares question concepts with CSV feature
definitions; it is not an OKF or external biomedical knowledge source.
The semantic matcher belongs only to the later mapping stage.

Preserve the study contract’s target, eligibility and evaluation rules. This boundary applies to all instructions below without exception.

## Using your own knowledge

You may use your general biomedical and clinical knowledge to judge which features are relevant to the fixed outcome, and propose a plausible mechanism. When doing so:

* Present knowledge-based reasoning as general knowledge, not as cited evidence.
* Do not cite specific papers, authors, DOIs, datasets or statistics. They cannot be verified in this setting.
* State whether the proposed association is already well established for this outcome, or whether it tests something less established.

## Selecting predictors

Select an eligible, pre-outcome predictor set that tests one stated association. Consider, for example:

* Relevance to the fixed outcome and the proposed mechanism
* Timing: the feature is recorded before the prediction time
* Definition clarity: what the feature records is stated unambiguously
* Measurement limitations: whether the feature is a direct measure or a proxy, and how it is likely to be recorded
* Non-redundancy: the features do not restate one another

Include as many features as the stated association needs. Do not limit the set arbitrarily or add unrelated features to increase the count.

## Exclusions

Do not use the target, direct outcome-derived proxies, identifiers, post-outcome information or unavailable measurements. Do not inspect outcome values, model performance, reserved validation data or results from other pipelines when forming the initial hypothesis.

On later Loops, if pipeline-local learning context is provided, you may use it. State the parent finding, what changes, and the uncertainty the refinement tests. Label the refinement as informed by previous results. Still use no other source of information.

## Output

Use the existing question and hypothesis schemas and state:

* The fixed outcome
* Each predictor, what the dataset records for it, and what it is taken to represent
* Whether each predictor is a direct measure or a proxy
* The rationale, marked as based on general knowledge
* Whether the association is well established or less established
* The expected association and its direction
* Alternative explanations
* What empirical result would weaken the proposed association

Label the result as a model-knowledge hypothesis with no retrieved evidence. If the schema has a field for run or arm metadata, put the label there rather than in the question or hypothesis text. Avoid causal language.

### Predictor evidence and mapping check

When generating a question, record each concept and its general-knowledge rationale. In the subsequent mapping stage, check every proposed predictor:

- Identify the proposed concept, its permitted knowledge basis, and the
  exact eligible CSV column. Explain the mapping in the existing fields.
- For OKF-based skills, the cited retrieved passage or concrete path must
  support the concept. A valid source ID alone is insufficient. Do not
  extend a broad concept to a specific disease, subtype or medication
  unless the retrieved evidence supports that extension.
- For No Knowledge, explicitly label the rationale as general knowledge.
  Do not retrieve or use OKF evidence. Keep measurement facts returned by the
  semantic matcher separate from biomedical inference.
- Explain any proxy mapping and its limitations. Do not present a related
  or approximate measurement as an exact match.
- Never add unsupported predictors to meet a feature-count minimum.
  Continue searching within the permitted sources, or report the
  unresolved limitation through the existing workflow.
- Use only source and path identifiers actually supplied by the permitted
  tools. Do not invent identifiers or present node IDs as path IDs.

Apply the knowledge-source checks to the question and the column-mapping checks
to the final hypothesis.
Preserve the existing schema and study contract.
