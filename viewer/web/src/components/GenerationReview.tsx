// To trace how this module is used, follow its import in HypothesisGenerationAudit.tsx and
// ../developer/GenerationReviewPage.tsx.
type Reference = {run_id?: string; stage?: string; sequence?: number; tool?: string};
export type SubmissionReviewRecord = {
  version: string; status?: string; execution_effect: string; preview_record?: string | null;
  findings?: {code: string; column?: string | null; reason: string; status: string}[];
  mappings?: {column?: string; declared_mapping_kind?: string; evidence_quote?: string; quote_status?: string}[];
};
export function SubmissionReview({review}: {review?: SubmissionReviewRecord | null}) {
  if (!review) return null;
  return <section className="rounded border border-paper-line p-3" aria-label="Recorded submission review">
    <h4 className="font-semibold">Review saved with this submission</h4>
    <p className="text-sm">Non-blocking · Semantic support not certified · {review.status ?? review.version}</p>
    <p className="text-xs text-ink-soft">{review.preview_record ? 'A pre-submission preview was recorded.' : 'No pre-submission preview was recorded.'} These are the saved submission findings, not a reconstruction using current sources.</p>
    {(review.findings ?? []).map((f, i) => <p key={i} className="mt-2 text-sm"><strong>{f.column || 'Source/path review'}:</strong> {f.reason} ({f.status})</p>)}
    <details className="mt-2"><summary className="cursor-pointer">Declared mapping types and evidence quotes</summary>
      {(review.mappings ?? []).map((m, i) => <div className="mt-2 rounded border border-paper-line p-2" key={i}>
        <p className="break-all font-semibold">{m.column}</p><p>{m.declared_mapping_kind ?? 'Not declared'} · {m.quote_status ?? 'Not verified'}</p>
        {m.evidence_quote && <blockquote className="mt-1 whitespace-pre-wrap break-words border-l-2 border-paper-line pl-2">{m.evidence_quote}</blockquote>}
      </div>)}
    </details>
  </section>;
}
type Finding = {
  id: string; status: 'confirmed_issue' | 'review_needed' | 'unable_to_verify';
  reason: string; column?: string | null; source_id?: string | null; path_id?: string | null;
  evidence: Record<string, unknown>; references: Reference[];
};
export type GenerationReviewRecord = {
  version: string; reviewed_at: string; execution_effect: string; notice: string;
  counts: Record<string, number>; findings: Finding[];
  mappings: {column?: string; concept?: string; source_id?: string;
    source_reads: {reference: Reference; source_sha256?: string}[];
    matcher_candidates: {query_concept?: string; candidate: {feature_name?: string; similarity_score?: number}; reference: Reference}[];
    csv_catalog_reads: Reference[]; matcher_status: string; finding_ids: string[];
  }[];
};
const labels = {confirmed_issue: 'Confirmed issue', review_needed: 'Review needed', unable_to_verify: 'Unable to verify'};
function FindingNote({finding}: {finding: Finding}) {
  return <div className="mt-2 rounded border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-700 dark:bg-amber-950/30 dark:text-amber-100">
    <strong>{labels[finding.status]}</strong>
    <p>{finding.reason}</p>
    {finding.source_id && <p className="break-all text-xs">Source: {finding.source_id}{finding.path_id ? ` · Path: ${finding.path_id}` : ''}</p>}
    <details className="mt-1"><summary className="cursor-pointer">Recorded basis and call references</summary>
      <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify({evidence: finding.evidence, calls: finding.references}, null, 2)}</pre>
    </details>
  </div>;
}
export function GenerationReviewSummary({review}: {review?: GenerationReviewRecord}) {
  if (!review) return <p><strong>Mapping review:</strong> Not assessed — review annotations are unavailable.</p>;
  return <section className="rounded border border-paper-line p-3" aria-label="Non-blocking evidence review">
    <h4 className="font-semibold">Evidence review — execution continues</h4>
    <p>{review.notice}</p>
    <p className="mt-2">{Object.entries(labels).map(([status, label]) => `${label}: ${review.counts[status] ?? 0}`).join(' · ')}</p>
    <p className="text-xs text-ink-soft">Counts are findings, not unique predictors. Semantic support: not assessed automatically.</p>
    <p className="mt-1 break-all text-xs text-ink-soft">Review rules: {review.version} · Generated: {review.reviewed_at}. Derived from saved records; original evidence is unchanged.</p>
    {review.findings.filter(f => !f.column && !f.source_id).map(f => <FindingNote key={f.id} finding={f}/>)}
    {review.findings.filter(f => !f.column && f.source_id && !review.mappings.some(m => m.finding_ids.includes(f.id)))
      .map(f => <FindingNote key={f.id} finding={f}/>)}
  </section>;
}
export function PredictorReview({review, column}: {review?: GenerationReviewRecord; column?: string}) {
  const mapping = review?.mappings.find(m => m.column === column);
  if (!review || !mapping) return null;
  const findings = review.findings.filter(f => mapping.finding_ids.includes(f.id));
  return <div className="mt-2">
    {findings.map(f => <FindingNote key={f.id} finding={f}/>)}
    {!findings.length && <p className="text-xs text-ink-soft">Not assessed: no automatic finding for this mapping. This is not confirmation of semantic support.</p>}
    <details className="mt-2 rounded border border-paper-line p-2">
      <summary className="cursor-pointer font-medium">Recorded concept-to-feature links</summary>
      <p className="mt-2">{mapping.matcher_status === 'not_permitted_in_no_knowledge'
        ? 'General knowledge → CSV catalog → selected feature. OKF and matcher use are not permitted in this condition.'
        : 'Cited OKF source → proposed concept → recorded matcher candidates → selected CSV feature.'}</p>
      <p className="text-xs text-ink-soft">Only exact column matches in recorded responses are linked. A candidate or similarity score does not prove selection, clinical equivalence or OKF support.</p>
      <p className="mt-1">Verified prior source reads: {mapping.source_reads.length} · CSV catalog responses containing this column: {mapping.csv_catalog_reads.length}</p>
      {!mapping.matcher_candidates.length && <p>{mapping.matcher_status === 'not_permitted_in_no_knowledge'
        ? 'No matcher candidate is required for No Knowledge.' : 'No exact matcher-candidate link was recorded. This does not establish an improper selection.'}</p>}
      {mapping.matcher_candidates.map((match, i) => <div key={i} className="mt-2 border-t border-paper-line pt-2">
        <p className="break-words">Query: {match.query_concept || 'Not recorded'} → {match.candidate.feature_name}</p>
        <p>Recorded similarity: {match.candidate.similarity_score ?? 'Not recorded'}</p>
        <p className="break-all text-xs text-ink-soft">{match.reference.stage} · {match.reference.tool} · step {match.reference.sequence} · call {match.reference.run_id}</p>
      </div>)}
      <details className="mt-2"><summary className="cursor-pointer">Source and catalog references</summary>
        <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify({sources: mapping.source_reads, csv_catalog: mapping.csv_catalog_reads}, null, 2)}</pre>
      </details>
    </details>
  </div>;
}
