// To trace how this module is used, follow its import in main.tsx.
import ConceptFeatureMappings from './ConceptFeatureMappings';
import PathProvenance from '../components/PathProvenance';
import {useEffect, useRef, useState} from 'react';
import type {Audit} from '../components/HypothesisGenerationAudit';
import {GenerationReviewSummary, PredictorReview, SubmissionReview} from '../components/GenerationReview';
import '../index.css';
import AgentTimeline from './AgentTimeline';
import ConceptEvidenceReview from '../components/ConceptEvidenceReview';

type Choice = {name: string; run_tag: string};
type Row = {result_id: number; task_id?: number; question_id?: number; run_tag: string;
  pipeline_number?: number; replicate_number?: number; iteration?: number; perspective?: string; skill_titles: string[]};
type Index = {run_tag: string; run_tags: string[]; total: number; offset: number; limit: number; results: Row[]};
type Loaded = {audit?: Audit; error?: string; loading?: boolean};
async function read<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {signal, cache: 'no-store'});
  if (!response.headers.get('content-type')?.includes('application/json')) throw Error(`Unreadable response (HTTP ${response.status}).`);
  const value = await response.json();
  if (!response.ok) throw Error(typeof value.detail === 'string' ? value.detail : `Request failed (HTTP ${response.status}).`);
  return value as T;
}
const key = (row: Row) => `${row.run_tag}:${row.result_id}`;
const button = 'rounded border border-paper-line bg-paper-panel px-3 py-2 font-semibold disabled:opacity-50';

export default function GenerationReviewPage() {
  const [choices, setChoices] = useState<Choice[]>([]);
  const [tag, setTag] = useState(() => new URLSearchParams(location.search).get('run_tag') || '');
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [index, setIndex] = useState<Index | null>(null);
  const [error, setError] = useState('');
  const [catalogError, setCatalogError] = useState('');
  const [busy, setBusy] = useState(false);
  const [batch, setBatch] = useState(false);
  const [loaded, setLoaded] = useState<Record<string, Loaded>>({});
  const [selected, setSelected] = useState<Row | null>(null);
  const [trace, setTrace] = useState<{tag: string; loop?: number} | null>(null);
  const [showReview, setShowReview] = useState(false);
  const active = useRef(new AbortController());
  const epoch = useRef(0);
  useEffect(() => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);
    read<{experiments: Choice[]}>('/api/developer/trends/catalog', controller.signal)
      .then(v => {setChoices(v.experiments); setCatalogError('');})
      .catch(e => {if (!controller.signal.aborted) setCatalogError(String(e));})
      .finally(() => clearTimeout(timeout));
    return () => {clearTimeout(timeout); controller.abort();};
  }, [revision]);
  useEffect(() => {
    active.current.abort(); active.current = new AbortController(); epoch.current++;
    setBatch(false); setSelected(null);
    const controller = active.current;
    if (!tag) {setIndex(null); return;}
    let disposed = false;
    const timeout = setTimeout(() => controller.abort(), 30000);
    setBusy(true); setError('');
    read<Index>(`/api/developer/generation-results?run_tag=${encodeURIComponent(tag)}&offset=${offset}&limit=20`, controller.signal)
      .then(v => {if (!disposed) {
        if (v.run_tag !== tag || v.offset !== offset) throw Error('Result index does not match the selected execution.');
        setIndex(v);
      }})
      .catch(e => {if (!disposed) setError(controller.signal.aborted ? 'Result list timed out. Refresh to retry.' : String(e));})
      .finally(() => {clearTimeout(timeout); if (!disposed) setBusy(false);});
    return () => {disposed = true; clearTimeout(timeout); controller.abort();};
  }, [tag, offset, revision]);
  const current = index?.run_tag === tag && index.offset === offset ? index : null;
  async function load(row: Row) {
    const generation = epoch.current;
    const controller = new AbortController();
    const parent = active.current.signal;
    const abort = () => controller.abort(); parent.addEventListener('abort', abort, {once: true});
    if (parent.aborted) controller.abort();
    const timeout = setTimeout(abort, 60000);
    setLoaded(old => ({...old, [key(row)]: {...old[key(row)], loading: true, error: ''}}));
    try {
      const audit = await read<Audit>(`/api/result/${row.result_id}/generation-audit?run_tag=${encodeURIComponent(row.run_tag)}`, controller.signal);
      if (audit.result_id !== row.result_id || audit.run_tag !== row.run_tag || audit.schema_version !== 'hypothesis_generation_audit_v1')
        throw Error('Audit identity does not match this result.');
      if (generation === epoch.current) setLoaded(old => ({...old, [key(row)]: {audit}}));
    } catch (e) {
      if (generation === epoch.current) setLoaded(old => ({...old, [key(row)]: {...old[key(row)], loading: false,
        error: controller.signal.aborted ? 'Review request timed out. Retry.' : String(e)}}));
    } finally {clearTimeout(timeout); parent.removeEventListener('abort', abort);}
  }
  async function loadPage() {
    if (!current) return;
    const generation = epoch.current;
    const queue = current.results.filter(r => !loaded[key(r)]?.audit && !loaded[key(r)]?.loading);
    setBatch(true);
    async function worker() {
      while (queue.length && generation === epoch.current) {const row = queue.shift(); if (row) await load(row);}
    }
    await Promise.all([worker(), worker()]);
    if (generation === epoch.current) setBatch(false);
  }
  const selectedAudit = selected ? loaded[key(selected)]?.audit : undefined;
  function download() {
    if (!selectedAudit) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(selectedAudit, null, 2)], {type: 'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = `generation-review-${selectedAudit.audit_id}.json`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <main className="min-h-screen bg-paper p-4 text-ink md:p-8">
    <div className="mx-auto max-w-[1100px] space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div><p className="text-xs font-semibold text-ink-soft">MEMSTARA / DEVELOPER DIAGNOSTICS</p>
          <h1 className="text-2xl font-bold">Experiment inspector</h1>
          <p className="text-ink-soft">Follow each agent’s input and output, in execution order.</p></div>
        <nav className="flex gap-4 text-sm"><a className="underline" href={`/developer.html?view=execution-replay&run_tag=${encodeURIComponent(tag)}`}>Execution replay</a><a className="underline" href="/developer.html?view=overview">Code Atlas</a><a className="underline" href="/">Workspace</a></nav>
      </header>
      <section className="flex flex-wrap items-end gap-3" aria-label="Review selection">
        <label className="min-w-0 basis-full sm:flex-1 sm:basis-auto">Experiment / continuation chain
          <select className="mt-1 block w-full rounded border border-paper-line bg-paper-panel p-2" value={tag} onChange={e => {setTag(e.target.value); setOffset(0); setLoaded({}); setTrace(e.target.value ? {tag: e.target.value} : null);
            const url = new URL(location.href); url.searchParams.set('run_tag', e.target.value); history.replaceState(null, '', url);}}>
            <option value="">Select an experiment</option>
            {choices.map(c => <option key={c.run_tag} value={c.run_tag}>{c.name} · {c.run_tag}</option>)}
          </select>
        </label>
        <button className={button} onClick={() => setRevision(n => n + 1)} disabled={busy}>Refresh results</button>
        <button className={button} aria-pressed={showReview} onClick={() => setShowReview(v => !v)}>{showReview ? 'Hide evidence review' : 'Show evidence review'}</button>
        {showReview && <button className={button} disabled={!current || batch || busy} onClick={() => void loadPage()}>{batch ? 'Loading reviews…' : 'Load reviews for this page'}</button>}
      </section>
      {catalogError && <p role="alert">Experiment list: {catalogError}</p>}
      {error && <p role="alert">{error} Previous observations, if shown, have not been refreshed.</p>}
      {busy && <p role="status">Loading saved result identities…</p>}
      {current && current.run_tags.length > 1 && <label className="block">Execution segment (includes earlier resumed records)
        <select className="mt-1 block w-full rounded border border-paper-line bg-paper-panel p-2" value={trace?.tag ?? tag} onChange={e => setTrace({tag: e.target.value})}>
          {current.run_tags.map(source => <option key={source} value={source}>{source}</option>)}
        </select></label>}
      {tag && <AgentTimeline key={`${trace?.tag ?? tag}:${trace?.loop ?? 'all'}`} tag={trace?.tag ?? tag} initialLoop={trace?.loop}/>}
      {showReview && current && <>
        <h2 className="text-xl font-bold">Hypothesis evidence review</h2>
        <p className="text-sm text-ink-soft">Findings never stop experiments. Unreviewed does not mean verified; matcher similarity alone does not establish OKF support.</p>
        <p>{current.total} saved results across {current.run_tags.length} execution(s). Showing {current.results.length ? offset + 1 : 0}–{offset + current.results.length}.
          {' '}{current.results.filter(r => loaded[key(r)]?.audit).length} / {current.results.length} reviews loaded on this page. Saved results may appear before the full pipeline finishes.</p>
        <div className="overflow-x-auto rounded border border-paper-line bg-paper-panel">
          <table className="w-full min-w-[850px] text-left text-sm">
            <thead className="bg-paper"><tr>{['Pipeline', 'Replicate', 'Hypothesis skill', 'Question / result', 'Review findings', 'Action'].map(h => <th className="p-3" key={h}>{h}</th>)}</tr></thead>
            <tbody>{current.results.map(row => {const record = loaded[key(row)]; const counts = record?.audit?.review?.counts;
              return <tr key={key(row)} className="border-t border-paper-line align-top">
                <td className="p-3">{row.pipeline_number ?? 'Unknown'}</td><td className="p-3">{row.replicate_number ?? 'Unknown'}</td>
                <td className="max-w-xs p-3">{row.skill_titles.join(', ') || 'Not recorded'}<p className="mt-1 break-all text-xs text-ink-soft">{row.run_tag}</p></td>
                <td className="p-3">Q {row.question_id ?? '?'} / R {row.result_id}<p className="max-w-sm">{row.perspective}</p></td>
                <td className="p-3">{record?.loading ? 'Loading…' : counts ? <>
                  <p>Confirmed issue: {counts.confirmed_issue ?? 0}</p><p>Review needed: {counts.review_needed ?? 0}</p><p>Unable to verify: {counts.unable_to_verify ?? 0}</p>
                  <p className="text-xs text-ink-soft">Semantic support: not assessed</p></> : 'Not assessed'}
                  {record?.error && <p role="alert">{record.error}</p>}</td>
                <td className="p-3"><button className={button} disabled={record?.loading || batch} onClick={() => {setSelected(row); if (!record?.audit || record.error) void load(row);}}>
                  {record?.error ? 'Retry review' : record?.audit ? 'View reasons' : 'Inspect review'}</button>
                  <button className={`${button} mt-2`} disabled={!row.iteration} onClick={() => setTrace({tag: row.run_tag, loop: row.iteration})}>Agent timeline</button></td>
              </tr>;})}</tbody>
          </table>
        </div>
        <div className="flex items-center justify-between gap-3">
          <button className={button} disabled={!offset || busy || batch} onClick={() => setOffset(n => Math.max(0, n - 20))}>Previous page</button>
          <span>Page {Math.floor(offset / 20) + 1} of {Math.max(1, Math.ceil(current.total / 20))}</span>
          <button className={button} disabled={offset + 20 >= current.total || busy || batch} onClick={() => setOffset(n => n + 20)}>Next page</button>
        </div>
      </>}
      {showReview && selected && <section className="space-y-3 rounded border border-paper-line bg-paper-panel p-4" aria-label="Selected result review">
        <h2 className="text-xl font-semibold">Pipeline {selected.pipeline_number ?? '?'} · Replicate {selected.replicate_number ?? '?'} · Result {selected.result_id}</h2>
        {selectedAudit ? <>
          <p>{selectedAudit.hypothesis}</p><button className={button} onClick={download}>Download review JSON</button>
          <ConceptFeatureMappings audit={selectedAudit}/>
          <GenerationReviewSummary review={selectedAudit.review}/>
          <SubmissionReview review={selectedAudit.submission_review}/>
          <PathProvenance record={selectedAudit.path_provenance} disclosures={selectedAudit.path_disclosures}/>
          <ConceptEvidenceReview review={selectedAudit.concept_evidence_review}/>
          {selectedAudit.predictor_evidence.map((m, i) => <section key={i} className="rounded border border-paper-line p-3">
            <h3 className="break-words font-semibold">{m.concept} → {m.column}</h3><p>{m.rationale}</p>
            <PredictorReview review={selectedAudit.review} column={m.column}/>
          </section>)}
        </> : <p>{loaded[key(selected)]?.error || 'Loading selected review…'}</p>}
      </section>}
      <footer className="text-xs text-ink-soft">Protected by the existing application login; this URL is not a separate developer authorization role. Reads only saved evidence. Refresh is manual; full traces load only on request.</footer>
    </div>
  </main>;
}
