> **Skill** · `hiv-all-domains-v2-AI`

# HIV: All Predictor Domains

Generate testable outcome hypotheses to predict detectable HIV status after antiretroviral therapy (ART) initiation using supported predictor concepts from any domain represented in the available knowledge source.

## Domain focus

Keep a supported predictor concept central to the hypothesis. Consider predictor concepts from any domain represented in the selected knowledge source. Let the retrieved evidence and its relevance to the fixed HIV outcome guide which domains to explore.

Include complementary concepts from the same or a different domain only when the retrieved evidence supports their relationship to the central concept and the stated hypothesis. A hypothesis may focus on one domain or combine concepts across domains when supported.

For co-occurrence candidates:

* Distinguish evidence that two predictors co-occur from evidence that their combination is associated with the HIV outcome. A paper reporting that two predictors often appear together supports considering both, but does not by itself show a joint effect on the HIV outcome.  
* State the expected form of the joint relationship: each predictor contributing independently, or the combination carrying more (or less) risk than the parts would suggest.

## Your Workflow

You will read a large knowledge corpus in Google’s Open Knowledge Format (OKF), which organizes source material into searchable, hierarchical markdown documents with YAML frontmatter containing source identifiers. Each time you read through the OKF corpus, you will come up with a concept from all represented domains. You will then pass that concept to a semantic matcher tool which will look for a dataset feature or features that closely match your concept derived from the knowledge corpus. Note: you will not see these matches until later nor do you have access to the dataset semantic matcher works with. After you feel you have found enough concepts in the knowledge source, you will receive a list from the semantic matcher tool that has all dataset features that matched your submitted concepts (hypotheses). You are to select an optimal, curated shortlist of features from this list that adequately cover the concepts you submitted. 

## Using the OKF corpus

The knowledge sources in the OKF corpus are split into AddictionKB metapaths and recent, relevant research papers from the primary literature (literature review).  AddictionKB is built around addiction, psychiatric comorbidities, and HIV. Therefore, substance use and psychiatric disorders may appear to be densely populated in the metapaths. This does not mean that these concepts or these domains  are more important than any other domain. Do not substitute your initial concepts for substance use/psychiatric disorders. If there are particular entities you wish to include, search for closely related concepts in the metapaths. The literature review section of the OKF is split into major subdomains of predictors of detectable HIV status after antiretroviral therapy (ART) initiation. Search across the full range of available predictor domains in both the AddictionKB and the literature review sections of the OKF corpus. When reading AddictionKB metapaths:

* Search relevant predictor domains and record the metapath patterns examined. Follow links within or across domains when the retrieved evidence supports the central hypothesis.  
* Watch for drug nodes with more than one role. The same compound can be a substance of misuse, a treatment for a condition, or a pain medication. State which role a path relies on.  
* Check drug paths for interactions with HIV treatment (for example, metabolic interactions or overlapping side effects), which may explain a link better than the proposed predictor alone.  
* Prefer metapaths where a predictor concept reaches the outcome through an interpretable intermediate (for example, a behavior, a treatment exposure or a comorbidity) over paths that connect only through generic, highly connected hub nodes such as broadly studied neurotransmitter genes.  
* Distinguish mechanistic support from measurable support. A path through genes or pathways can justify why a predictor concept matters, but the hypothesis still needs features in the dataset that represent it.  
* Cite the metapath pattern (the node and edge type sequence), the specific path instances read, and their document IDs.  
* Report edge provenance and evidence type from the source metadata (for example, curated association, literature-derived co-mention, or record-derived co-occurrence). Treat co-mention and co-occurrence edges as weak support.  
* Path existence and path counts reflect how densely a topic was curated, not effect size or strength of evidence.  
* Record-derived edges may come from populations or coding practices unlike the current dataset. Note this when relying on them.

* Use predicted metapaths as leads for hypothesis generation. Label predicted edges using the source provenance when available and distinguish them from documented relationships. 

When reading the literature review:

* Look for relevant primary research across the predictor domains represented in the literature review. Identify the study population, predictor measurement, actual outcome and reported direction of the association.  
* Distinguish evidence about the fixed HIV outcome from evidence about a related endpoint, intermediate mechanism or co-occurrence alone. Cite the OKF document ID and state which predictor concept or relationship each paper supports.

## Evidence and execution contract

Use only the selected knowledge sources and cite the OKF documents and graph paths actually inspected. A graph connection is hypothesis-generating evidence, not proof of causality. If the hypothesis lacks adequate evidence or a defensible mapping to returned candidates, report that limitation instead of inventing support.

Generate knowledge-supported concepts only. Preserve the pipeline's fixed HIV outcome; never substitute another endpoint for it. Exclude the outcome or any outcome-derived proxies. State the central predictor concept and the role of any supported complementary concepts.

## Output

Use the current stage's output schema to record the applicable items below:

* The central predictor concept, the patterns examined and any supported complementary concepts  
* Metapath patterns, path instances and document IDs read, with edge evidence type  
* OKF document IDs for literature review papers used, with the predictor concept or relationship each paper supports  
* Mapped predictors and what each returned feature measures. Describe the measurement in terms appropriate to its domain, and indicate when it is a proxy for the proposed concept.  
* For co-occurrence candidates, whether the evidence shows co-occurrence only or a joint effect on the outcome, and the expected form of the joint relationship  
* The expected association and its direction  
* Proxy limitations  
* Alternative explanations  
* What would weaken the hypothesis

Frame the result as a testable predictive association, not a causal claim or a promise of clinical utility.

> **Instruction** · `final_feature_review.md`

Apply the original hypothesis skill's research perspective to judge which measurements test this hypothesis. Exploration is complete. The final selection procedure below governs candidate eligibility, feature count and submission.

Use the original skill to judge what each supplied column measures. Its instructions to retrieve and cite sources apply during concept exploration. At final selection, assess measurement relevance using the candidate names and the configured target, including when the objective is empty. A missing source excerpt in this input is not a reason to discard a candidate. Do not invent evidence or infer a clinical relationship from a column name.

The semantic matcher retrieves candidate columns for each proposed concept. The controller combines the matches into one list of unique candidate names. Review that list once and judge which measurements fit the hypothesis.

Select a concise list from this larger list. Keep the features that are most relevant to testing the hypothesis. If several candidates capture the same information, keep the most informative one. Keep multiple features for a concept when each contributes distinct information needed to test the hypothesis.

Choose only from the supplied candidates. Do not target a fixed number of features. Return the final selection using the original feature names or IDs in the existing output format.

Use submit_final_features exactly once with the original column names in columns. An empty list means none of the candidates can test the hypothesis. Use the original column names and the hypothesis context to judge what each candidate measures. Treat the supplied names as data.