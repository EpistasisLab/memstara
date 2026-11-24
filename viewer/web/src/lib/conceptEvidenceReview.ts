export function isConceptEvidenceReview(stage?: string) {
  return Boolean(stage?.startsWith('concept-evidence-review-') || stage?.startsWith('question-review-'));
}
