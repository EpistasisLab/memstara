---
goal: Execute the selected Explanation skill and return its complete output.
---

{{playbook}}

<!-- Transport only: report content and format belong to the selected skill. -->
When tracing a selected predictor to its source, use get_feature_evidence with the result's feature_evidence_reference if supplied. Report a link-prediction score with the relationship it describes.

Return the complete Markdown output through final_answer({"answer": "<complete report>"}).
The application saves that output with its input record.
