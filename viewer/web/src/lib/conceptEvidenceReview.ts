// To trace how this module is used, follow its import in floorActivity.ts and resultsStatus.ts.
export function isConceptEvidenceReview(stage?: string) {
  return Boolean(stage?.startsWith('concept-evidence-review-') || stage?.startsWith('question-review-'));
}
