// To trace how this module is used, follow its import in HypothesisGenerationAudit.tsx and
// ../developer/GenerationReviewPage.tsx.
export type ConceptEvidenceReviewRecord = {
  version: string; status: string; question_id: number; reviewer_run_id?: string | null;
  writer_run_id?: string; reason?: string;
  concepts: {concept: string; status: string; reason: string;
    evidence: {source_id: string; quote: string; evidence_id: string}[]}[];
};

export default function ConceptEvidenceReview({review}: {review?: ConceptEvidenceReviewRecord | null}) {
  return <section className="space-y-3 rounded border border-paper-line p-3" aria-label="Concept evidence review">
    <h3 className="font-semibold">Concept evidence review</h3>
    <p className="text-sm text-ink-soft">Independent model review of the OKF text retrieved before this question was submitted. Findings are advisory, not scientific certification or a review of the entire graph. Analysis continues with recorded findings.</p>
    {!review ? <p>No semantic review recorded for this result. Support must not be assumed.</p> : <>
      <p>Question {review.question_id} · {review.status.replaceAll('_', ' ')}{review.reason ? ` · ${review.reason}` : ''}</p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr><th className="p-2">Proposed concept</th><th className="p-2">Support assessment</th><th className="p-2">Reason and recorded evidence</th></tr></thead>
        <tbody>{review.concepts.map((item, index) => <tr key={index} className="border-t border-paper-line align-top">
          <td className="p-2">{item.concept}</td><td className="p-2">{item.status.replaceAll('_', ' ')}</td>
          <td className="p-2"><p>{item.reason}</p>{item.evidence.map((source, i) => <blockquote key={i} className="mt-2 border-l-2 border-paper-line pl-2"><p className="break-all">{source.source_id} · {source.evidence_id}</p><p>{source.quote}</p></blockquote>)}</td>
        </tr>)}</tbody>
      </table></div>
      {review.reviewer_run_id && <p className="break-all text-xs text-ink-soft">Reviewer invocation: {review.reviewer_run_id}</p>}
    </>}
  </section>;
}
