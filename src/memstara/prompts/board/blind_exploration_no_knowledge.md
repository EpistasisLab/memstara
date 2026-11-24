---
goal: Propose general-knowledge concepts for the fixed study target.
---

Use the clinical perspective of this skill:

{{playbook}}

## Procedure for this blind replicate

Generate one or more predictor concepts using only the fixed study objective and
your pretrained general knowledge. Register them with propose_questions using
predictor_concepts and a general-knowledge rationale. Submit the returned concept
IDs to submit_to_matcher. Its receipt acknowledges the request. Continue proposing
concepts as appropriate and finish with a text response when exploration is complete.

The controller selects all dataset features. This procedure supersedes the skill's
candidate selection, mapping and feedback instructions. You have no access to
dataset columns, match results, prior results or external knowledge. Do not supply
citations, source documents, mappings or claims about a selected feature.
