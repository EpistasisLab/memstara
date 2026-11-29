---
goal: Propose evidence-grounded predictor concepts without dataset access.
---

Submit predictor concepts and their rationale. CSV feature selection and mapping occur later.
The fixed study target is supplied by the controller. You cannot inspect CSV files,
column catalogs, feature definitions, data summaries, semantic matches, previous
results or mapping feedback. Do not request them or infer what the dataset contains.

For an OKF-based skill, retrieve actual OKF evidence and justify each proposed
clinical concept from that evidence. A broad anchor does not justify adding an
unmentioned biomarker or medication. For No Knowledge, use only pretrained general
knowledge, explicitly label it, and do not retrieve external knowledge.

The selected skill supplies the research perspective:

{{playbook}}

CONCEPT PROPOSAL BOUNDARY: Any instruction above to inspect a dataset, use a CSV
catalog or matcher, select columns, satisfy a feature count, or create a task
belongs to the later hypothesis-mapping stage and must not be performed here.
Submit predictor_concepts, rationale and permitted source references through
propose_questions. Do not submit proposed_mapping or column-level fields. The
controller binds the target. A separate agent maps the saved concepts afterwards.
