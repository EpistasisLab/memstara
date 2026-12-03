// To trace how this module is used, follow its import in ../panels/ResultsPanel.tsx and
// ../panels/ExecutionOutputsPanel.tsx.
// For concrete inputs and expected outcomes, see ../../tests/generation-audit.fixture.tsx and
// ../../tests/developer-mappings.fixture.tsx.
import {publicEvidence} from '../lib/publicEvidence';
import PathProvenance, {type PathProvenanceRecord} from './PathProvenance';
import {useEffect, useState} from 'react';
import ConceptEvidenceReview, {type ConceptEvidenceReviewRecord} from './ConceptEvidenceReview';
import {GenerationReviewSummary, PredictorReview, SubmissionReview, type SubmissionReviewRecord, type GenerationReviewRecord} from './GenerationReview';

type Mapping = {column?: string; concept?: string; rationale?: string; source_id?: string; source_read_status?: string};
type Call = {run_id: string; stage: string; coverage: string; tools: {tool: string; kind: string; success: boolean | null; arguments: unknown; result: unknown}[]};
export type Audit = {
  selection_search?: {mappings?: import('../types').SelectedMapping[]};
  path_provenance?: PathProvenanceRecord | null;
  path_disclosures?: unknown;
  schema_version: string; audit_id: string; run_tag: string; result_id: number; task_id?: number;
  pipeline_number?: number; replicate_number?: number; question_ids: number[]; condition: string;
  status: string; question?: string; hypothesis?: string; target?: string;
  missing: string[]; limitations: string[]; predictor_evidence: Mapping[]; calls: Call[];
  boundary_review: {status: string; flags: {code: string; tool?: string}[]};
  review?: GenerationReviewRecord;
  submission_review?: SubmissionReviewRecord | null;
  concept_evidence_review?: ConceptEvidenceReviewRecord | null;
};

export default function HypothesisGenerationAudit({resultId, runTag}: {resultId: number; runTag: string}) {
  const [open, setOpen] = useState(false);
  const [audit, setAudit] = useState<Audit | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    let active = true;
    const timer = setTimeout(() => controller.abort(), 60000);
    setError(''); setAudit(null);
    fetch(`/api/result/${resultId}/generation-audit?run_tag=${encodeURIComponent(runTag)}`, {signal: controller.signal})
      .then(async response => {
        if (!response.ok) throw Error(`Could not load recorded generation evidence (HTTP ${response.status}).`);
        const value = await response.json() as Audit;
        if (value.schema_version !== 'hypothesis_generation_audit_v1' || value.run_tag !== runTag || value.result_id !== resultId)
          throw Error('The returned evidence does not match this result.');
        if (active) setAudit(publicEvidence(value));
      }).catch(cause => {
        if (active) setError(controller.signal.aborted ? 'Generation evidence did not respond in time. Retry to read the saved records.' : String(cause));
      }).finally(() => clearTimeout(timer));
    return () => {active = false; clearTimeout(timer); controller.abort();};
  }, [open, resultId, runTag, attempt]);

  function download() {
    if (!audit) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(audit, null, 2)], {type: 'application/json'}));
    const anchor = document.createElement('a');
    anchor.href = url; anchor.download = `hypothesis-generation-${audit.audit_id}.json`; anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <details className="mt-4 rounded-lg border border-paper-line p-4" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer font-semibold">Hypothesis generation audit</summary>
    {open && <div className="mt-3 space-y-3 text-sm">
      <p className="text-ink-soft">Recorded inputs, tool calls and declared mapping rationales for this result. This is not the model’s internal reasoning or a scientific validation of its claims.</p>
      {error && <p role="alert">{error} <button type="button" className="underline" onClick={() => setAttempt(n => n + 1)}>Retry</button></p>}
      {!audit && !error && <p role="status">Loading recorded generation evidence…</p>}
      {audit && <>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <strong>{audit.condition === 'general_knowledge_only' ? 'General-knowledge-only condition' : audit.condition === 'okf_based' ? 'OKF-based condition' : 'Condition not recorded'}</strong>
          <button type="button" className="rounded border border-paper-line px-3 py-2 font-semibold hover:bg-paper" onClick={download}>Download generation audit JSON</button>
        </div>
        <p>Pipeline {audit.pipeline_number ?? 'not recorded'} · Replicate {audit.replicate_number ?? 'not recorded'} · Result {audit.result_id} · Task {audit.task_id ?? 'not recorded'} · Questions {audit.question_ids.join(', ') || 'not recorded'}</p>
        <p className="break-all text-xs text-ink-soft">Original execution: {audit.run_tag}</p>
        <dl className="space-y-2">
          <div><dt className="font-semibold">Recorded question</dt><dd>{audit.question || 'Not recorded'}</dd></div>
          <div><dt className="font-semibold">Recorded hypothesis</dt><dd>{audit.hypothesis || 'Not recorded'}</dd></div>
          <div><dt className="font-semibold">Prediction target</dt><dd>{audit.target || 'Not recorded'}</dd></div>
        </dl>
        <p><strong>Evidence coverage:</strong> {audit.status === 'partial' ? 'Partial — missing records are listed below.' : 'Recorded — semantic support has not been assessed.'}</p>
        {audit.missing.length > 0 && <ul className="list-disc space-y-1 pl-5">{audit.missing.map((text, i) => <li key={i}>{text}</li>)}</ul>}
        <p><strong>Boundary review:</strong> {audit.boundary_review.flags.length ? 'Recorded actions require review.' : audit.boundary_review.status === 'not_assessed' ? 'Insufficient recorded evidence for a complete boundary review.' : 'No violation identified in the recorded tool/citation checks; this does not certify all inputs or reasoning.'}</p>
        {audit.boundary_review.flags.map((flag, i) => <p key={i}>{flag.code.replaceAll('_', ' ')}{flag.tool ? `: ${flag.tool}` : ''}</p>)}
        <GenerationReviewSummary review={audit.review}/>
        <SubmissionReview review={audit.submission_review}/>
        <PathProvenance record={audit.path_provenance} disclosures={audit.path_disclosures}/>
        <ConceptEvidenceReview review={audit.concept_evidence_review}/>
        <h4 className="font-semibold">Predictor selection — agent-declared rationale</h4>
        {!audit.predictor_evidence.length && <p>No predictor mapping rationale was recorded.</p>}
        {audit.predictor_evidence.map((mapping, i) => <section key={i} className="rounded border border-paper-line p-3">
          <p className="break-words font-semibold">{mapping.concept || 'Concept not recorded'} → {mapping.column || 'Column not recorded'}</p>
          <p>{mapping.rationale || 'Rationale not recorded'}</p>
          <p className="mt-1 break-words text-xs text-ink-soft">Source: {mapping.source_id || 'No source citation'} · {mapping.source_read_status?.replaceAll('_', ' ')}. Semantic support: not assessed.</p>
          <PredictorReview review={audit.review} column={mapping.column}/>
        </section>)}
        <h4 className="font-semibold">Generation and repair calls</h4>
        <p className="text-ink-soft">These calls share the original loop and may include proposals for other questions. Failed submissions and their responses are retained; a shared call is not proof that this result used every returned document.</p>
        {audit.calls.map(call => <details key={call.run_id} className="rounded border border-paper-line p-3">
          <summary className="cursor-pointer">{call.stage} · {call.tools.length} recorded tool calls · {call.coverage.replaceAll('_', ' ')}</summary>
          {call.tools.map((tool, i) => <details key={i} className="mt-2 pl-3">
            <summary className="cursor-pointer">{i + 1}. {tool.tool} · {tool.success === true ? 'Reported success' : tool.success === false ? 'Reported failure' : 'Outcome not recorded'}</summary>
            <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded bg-paper p-3 text-xs">{JSON.stringify({arguments: tool.arguments, result: tool.result}, null, 2)}</pre>
          </details>)}
        </details>)}
        <details><summary className="cursor-pointer">Evidence limitations</summary><ul className="mt-2 list-disc space-y-1 pl-5">{audit.limitations.map((text, i) => <li key={i}>{text}</li>)}</ul></details>
        <p className="text-xs text-ink-soft">The JSON download includes the recorded input prompts and frozen instructions when available. Existing experiment records are not modified.</p>
      </>}
    </div>}
  </details>;
}
