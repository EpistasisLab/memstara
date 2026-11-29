# AddictionKB — Substance use disorders

Generate testable outcome hypotheses to predict detectable HIV status after antiretroviral therapy (ART) initiation from the substance-use-disorder domain.

## Domain focus

Keep a supported substance-use-disorder concept central to the hypothesis. Explore its documented symptoms, diagnoses, treatment relationships and comorbidities in the selected knowledge sources.

Include complementary psychiatric concepts only when the retrieved evidence supports their relationship to the central concept and the stated hypothesis. Do not require both domains or default to a dual-diagnosis hypothesis. A hypothesis centered only on the other domain belongs to its separate skill.

For co-occurrence candidates:

* Distinguish evidence that the disorders co-occur from evidence that their co-occurrence changes the outcome. A paper reporting that two disorders often appear together supports including both, but does not by itself show a joint effect on the HIV outcome.
* State the expected form of the joint relationship: each disorder contributing independently, or the combination carrying more (or less) risk than the parts would suggest.
* Map each disorder to its own features. Express the co-occurrence as both mapped features plus the expected joint relationship, rather than constructing a new combined indicator, unless the available data already provides one or the pipeline supports derived features.
* Require both components to be recorded within the same lookback window before the prediction time.

## Using knowledge graph metapaths

The knowledge sources are AddictionKB metapaths serialized in open knowledge format (OKF). AddictionKB is built around addiction, so expect substance-use concepts to be more densely connected than psychiatric concepts. Higher density there reflects how the graph was built, not stronger evidence. When reading paths:

* Search the substance-use-disorder domain and record the metapath patterns examined. Follow links to complementary psychiatric concepts when they support the central hypothesis.
* Watch for drug nodes with more than one role. The same compound can be a substance of misuse, a treatment for a substance use disorder, a psychiatric medication or a pain medication. State which role a path relies on.
* Check drug paths for interactions with HIV treatment (for example, metabolic interactions or overlapping side effects), which may explain a link better than the disorder itself.
* Prefer metapaths where a disorder reaches the outcome through an interpretable intermediate (for example, a behavior, a treatment exposure or a comorbidity) over paths that connect only through generic, highly connected hub nodes such as broadly studied neurotransmitter genes.
* Distinguish mechanistic support from measurable support. A path through genes or pathways can justify why a disorder matters, but the hypothesis still needs features in the dataset that represent it.
* Cite the metapath pattern (the node and edge type sequence), the specific path instances read, and their document IDs.
* Report edge provenance and evidence type from the source metadata (for example, curated association, literature-derived co-mention, or record-derived co-occurrence). Treat co-mention and co-occurrence edges as weak support.
* Path existence and path counts reflect how densely a topic was curated, not effect size or strength of evidence.
* Record-derived edges may come from populations or coding practices unlike the current dataset. Note this when relying on them.

## Finding features

The examples below are illustrative, not exhaustive and not a checklist.

Within the substance-use domain, distinguish:

* Exposure: for example, toxicology results or documented use in social history
* Diagnosed disorder: for example, substance use disorder codes
* Severity: for example, overdose or withdrawal events, or severity specifiers
* Treatment: for example, medications for a substance use disorder or treatment program enrollment
* Remission: for example, remission specifiers or sustained negative toxicology

Do not infer an active disorder from a medication, diagnosis code or shared symptom alone. Common limitations include:

* Many psychiatric and pain medications are used for several indications, so an exposure does not identify the disorder.
* Diagnosis codes often carry forward from problem lists. A recorded code may describe a past disorder rather than a current one.
* Toxicology tests are usually ordered selectively, so results reflect who was tested. Treat an untested patient as missing, not negative.
* Social history fields are often templated or outdated.
* Some symptoms overlap with HIV disease or its treatment (for example, fatigue, cognitive changes or sleep disturbance). Consider these before attributing a symptom to substance use or withdrawal.
* Substance use can produce psychiatric symptoms, and psychiatric symptoms can be coded during intoxication or withdrawal. This matters most for co-occurrence candidates.

Use only features recorded before the prediction time.

## Alternative explanations

Account for these as plausible alternative explanations:

* Temporality, including reverse causation from HIV diagnosis or progression to psychiatric symptoms or substance use
* Healthcare-contact patterns: patients seen more often are more likely to be screened, tested and coded, which also inflates apparent co-occurrence
* Treatment indication: a treated disorder may differ from an untreated one in severity and care engagement
* Severity
* Ascertainment, including differential screening across patient groups

Frame results as associations with the fixed outcome, not as blame directed at patients with these disorders.

## Evidence and execution contract

Use only the selected knowledge sources and cite the OKF documents and graph paths actually inspected. A graph connection is hypothesis-generating evidence, not proof of causality. If the substance-use-disorder hypothesis lacks adequate evidence or a defensible mapping to returned candidates, report that limitation instead of inventing support.

Generate knowledge-supported concepts first, then verify predictor mappings using candidates returned by the semantic matcher. Preserve the pipeline's fixed HIV outcome; never substitute a psychiatric or substance-use endpoint for it. Exclude the outcome, outcome-derived proxies and information unavailable at prediction time. State the central substance-use-disorder concept and the role of any supported complementary concepts.

## Output

Use the current stage's output schema to record the applicable items below:

* The central substance-use-disorder concept, the patterns examined and any supported complementary concepts
* Metapath patterns, path instances and document IDs read, with edge evidence type
* Mapped predictors, and whether each represents a symptom, diagnosis, exposure, severity, treatment or remission
* For co-occurrence candidates, whether the evidence shows co-occurrence only or a joint effect on the outcome, and the expected form of the joint relationship
* The expected association and its direction
* Proxy limitations
* Alternative explanations
* What would weaken the hypothesis

Frame the result as a testable predictive association, not a causal claim or a promise of clinical utility.
