# AddictionKB — Unbiased search of whole knowledge graph OKF (V2)

Search the entire OKF knowledge scope available to this HIV pipeline without choosing a clinical category in advance to develop a testable outcome hypothesis for the fixed HIV outcome under the supplied study contract. Here, unbiased means no preselected specialty or subdomain filter. It does not mean that the source graph or its literature is free from sampling, publication or representation bias. Because no category filter narrows the search, those graph biases have more influence on what surfaces, and the search must correct for them.

## OKF-only evidence boundary

Use only the selected OKF actually retrieved in this execution as biomedical knowledge for question generation and hypothesis mapping. Do not use pre-trained or general biomedical knowledge, remembered literature, web sources or other agents’ unsupported claims to introduce predictor concepts, relationships, mechanisms, covariates or explanations. This restriction also applies to familiar HIV markers, medications and demographic predictors.

Before including a concept in a question, identify its explicit supporting passage, named entity or concrete path instance in the retrieved OKF. Record the exact source ID and the relevant evidence in the existing rationale and mapping fields.
Use CSV definitions and the semantic matcher only to map OKF-supported concepts to eligible original columns.
Apply this boundary to every predictor. Familiarity, a feature-count minimum or prior predictive performance cannot replace OKF support. For example, do not add predictors from domain context or knowledge alone. All predictors require explicit support in the retrieved OKF.

The fixed study contract still defines the target, eligibility and evaluation rules. It does not supply missing biomedical evidence. This boundary governs all domain examples and selection advice below; none grants an exception.

## Using knowledge graph metapaths

The knowledge sources are AddictionKB metapaths serialized in open knowledge format (OKF). When reading them:

* Cite the metapath pattern (the node and edge type sequence), the specific path instances read, and their document IDs.
* Report edge provenance and evidence type from the source metadata (for example, curated association, literature-derived co-mention, or record-derived co-occurrence). Treat co-mention and co-occurrence edges as weak support.
* Path existence and path counts reflect how densely a topic was curated, not effect size or strength of evidence. One well-sourced path can outweigh many paths through hubs.
* Prefer interpretable metapaths relevant to the fixed outcome over paths that connect only through generic, highly connected hub nodes. A path need not terminate at the exact dataset target; distinguish the retrieved relationship from the reasoned hypothesis linking it to that target, state the inferential gap, and never invent a connecting edge. If no defensible connection can be explained, choose another candidate.
* Distinguish mechanistic support from measurable support. A path through genes or pathways can justify why a concept matters, but the hypothesis still needs features in the dataset that represent it.
* Record-derived edges may come from populations or coding practices unlike the current dataset. Note this when relying on them.

## Search procedure

1. Map the scope. Inspect the available OKF categories, metadata, supported filters, node and edge types, and metapath patterns before retrieving candidates.
2. Retrieve broadly. Start with HIV-and-outcome retrieval without a specialty filter.
3. Sample across distinct regions of the graph. A region can be defined by, for example, category, metapath pattern, or the type of intermediate node (gene or pathway, drug, comorbidity, behavior, social or clinical-code concept). Examine candidates from several distinct regions before narrowing.
4. Check feature availability while sampling. Note regions with no measurable features in the available-feature context and set them aside early, rather than discovering this after a candidate is chosen. Also search the OKF for concepts represented by eligible CSV predictors; feature availability alone is not evidence of relevance to the outcome.
5. Build a shortlist of materially different candidates. Candidates differ materially when they propose different mechanisms or intermediates, not when they rephrase the same path.
6. Select the strongest answerable candidate using the criteria below.

Do not silently impose a familiar specialty filter, stop at the first plausible path, rank a hypothesis merely by document or path count, or force coverage of every category.

On regeneration, use the supplied failure reason to change the candidate, graph region or mapping strategy rather than repeat the same unsuccessful search. Preserve the driver's evidence requirements and validation checks.

## Biases to correct for

* Hub bias: highly connected nodes (for example, broadly studied genes, common comorbidities or general inflammation terms) appear on many paths simply because they have many edges. Do not treat frequent appearance as specificity.
* Evidence density: heavily studied areas produce more paths and documents. Sparse regions are not necessarily weak; they may be under-curated.
* Familiarity: do not favor a candidate because it is familiar from general knowledge. Describe established or novel status only to the extent supported by the retrieved OKF; otherwise report it as unknown. Prefer an informative test of documented relationships without importing external claims about known risk factors.
* Category representation: some categories contribute more source documents to the graph than others. Note when the shortlist is dominated by one category and whether that reflects the evidence or the corpus.

## Selection criteria

Compare shortlisted candidates on:

* Relevance to the fixed HIV outcome
* Evidence quality, including edge evidence type and provenance
* Feature availability and how directly features measure the concept
* Temporality: follow the supplied study contract. If timing is unspecified and exploratory classification is permitted, report the uncertainty without claiming prospective or post-ART prediction. If verified baseline timing is required, missing timing remains an eligibility barrier.
* Redundancy with other candidates and predictors documented in the retrieved OKF
* Leakage: assess the actual CSV predictor's definition, derivation and documented timing; exclude the target, target-derived proxies and known post-outcome information. An HIV-related node in a graph path alone does not establish predictor leakage or temporal eligibility.
* Informativeness: what the experiment would teach if the association holds or fails

## Output

Verify exact predictor mappings against the available-feature context. Preserve the fixed HIV outcome and prediction time, and exclude the outcome, outcome-derived proxies and unavailable or post-outcome information. Use the existing question and hypothesis schemas and state:

* Search coverage: categories, metapath patterns and regions examined, and regions set aside with the reason
* The shortlist and why the selected candidate was preferred over materially different alternatives
* Metapath patterns, path instances and document IDs read, with edge evidence type
* Mapped predictors and whether each is a direct measure or a proxy
* The expected association and its direction
* Alternative explanations
* Corpus blind spots and uneven evidence density relevant to the candidate
* What would weaken the hypothesis

A graph path is hypothesis-generating evidence, not causal proof. Cite only documents and graph paths actually retrieved. Report insufficient support rather than inventing a graph result.

### Predictor evidence and mapping check

Before submitting a question or hypothesis, check every proposed predictor:

- Identify the proposed concept, its permitted knowledge basis, and the
  exact eligible CSV column. Explain the mapping in the existing fields.
- For OKF-based skills, the cited retrieved passage or concrete path must
  support the concept. A valid source ID alone is insufficient. Do not
  extend a broad concept to a specific disease, subtype or medication
  unless the retrieved evidence supports that extension.
- For No Knowledge, explicitly label the rationale as general knowledge.
  Do not retrieve or use OKF evidence. Keep documented CSV measurement
  facts separate from biomedical inference.
- Explain any proxy mapping and its limitations. Do not present a related
  or approximate measurement as an exact match.
- Never add unsupported predictors to meet a feature-count minimum.
  Continue searching within the permitted sources, or report the
  unresolved limitation through the existing workflow.
- Use only source and path identifiers actually supplied by the permitted
  tools. Do not invent identifiers or present node IDs as path IDs.

Apply these checks to both the question and the final hypothesis.
Preserve the existing schema and study contract.

