// To trace how this module is used, follow its import in GenerationReviewPage.tsx.
import {isConceptEvidenceReview} from '../lib/conceptEvidenceReview';
import {useEffect, useState} from 'react';

type RecordValue = Record<string, unknown>;
type Call = {run_id?: string; stage: string; loop?: number; loop_source?: string; seq?: number;
  pipeline_number?: number; replicate_number?: number; started_at?: number | string;
  duration_seconds?: number; status?: string; skill?: {id?: string; title?: string}};
type Calls = {run_tag: string; calls: Call[]};
type Steps = {steps: RecordValue[]; next_offset: number | null};
const button = 'rounded border border-paper-line bg-paper-panel px-3 py-2 disabled:opacity-50';
function format(value: unknown) {return typeof value === 'string' ? value : JSON.stringify(value, null, 2);}
function timestamp(value: unknown) {
  if (typeof value === 'number') return value * 1000;
  return typeof value === 'string' ? Date.parse(value) : NaN;
}
function time(value: unknown) {const n = timestamp(value); return Number.isFinite(n) ? new Date(n).toISOString() : 'Not recorded';}
function role(stage: string) {
  if (isConceptEvidenceReview(stage)) return 'Concept evidence review';
  if (stage.startsWith('question')) return 'Question generation';
  if (stage.startsWith('hypothesis')) return 'Hypothesis';
  if (stage.startsWith('data')) return 'Data';
  if (stage.startsWith('ml')) return 'ML';
  if (stage.startsWith('interpret')) return 'Interpretation';
  if (stage.startsWith('report') || stage.startsWith('explanation')) return 'Explanation / report';
  return stage;
}
async function read<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {signal, cache: 'no-store'});
  if (!response.headers.get('content-type')?.includes('application/json')) throw Error(`Unreadable response (${response.status}).`);
  const value = await response.json();
  if (!response.ok) throw Error(typeof value.detail === 'string' ? value.detail : `Request failed (${response.status}).`);
  return value;
}
function Payload({label, value}: {label: string; value: unknown}) {
  return <section className="min-w-0 rounded border border-paper-line bg-paper p-3">
    <h4 className="mb-2 font-semibold">{label}</h4>
    {value == null ? <p className="text-sm text-ink-soft">Not recorded. No replacement has been inferred.</p> :
      <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap break-all text-xs">{format(value)}</pre>}
  </section>;
}
function Invocation({tag, call}: {tag: string; call: Call}) {
  const [run, setRun] = useState<RecordValue | null>(null);
  const [steps, setSteps] = useState<Steps | null>(null);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [detail, setDetail] = useState<RecordValue | null>(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const query = `run_tag=${encodeURIComponent(tag)}&run_id=${encodeURIComponent(call.run_id!)}`;
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    const timer = setTimeout(() => c.abort(), 30000);
    setRun(null); setError('');
    read<{run_tag: string; run_id: string; record: RecordValue}>(`/api/developer/call?${query}`, c.signal)
      .then(v => {if (!disposed) {
        if (v.run_tag !== tag || v.run_id !== call.run_id) throw Error('Invocation identity mismatch.');
        setRun(v.record);
      }})
      .catch(e => {if (!disposed) setError(c.signal.aborted ? 'Invocation read timed out. Retry safely.' : String(e));})
      .finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [query, tag, call.run_id, revision]);
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    const timer = setTimeout(() => c.abort(), 30000);
    setSteps(null); setDetail(null); setSelected(null);
    read<Steps>(`/api/developer/steps?${query}&offset=${offset}`, c.signal)
      .then(v => {if (!disposed) setSteps(v);})
      .catch(e => {if (!disposed) setError(c.signal.aborted ? 'Step list timed out. Retry safely.' : String(e));})
      .finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [query, offset, revision]);
  useEffect(() => {
    setDetail(null); if (selected === null) return;
    const c = new AbortController(); let disposed = false;
    const timer = setTimeout(() => c.abort(), 30000);
    read<Steps>(`/api/developer/steps?${query}&offset=${selected}&detail=true`, c.signal)
      .then(v => {if (!disposed) {if (!v.steps.length) throw Error('This step is no longer available.'); setDetail(v.steps[0]);}})
      .catch(e => {if (!disposed) setError(c.signal.aborted ? 'Step read timed out. Retry safely.' : String(e));})
      .finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [query, selected, revision]);
  return <div className="min-w-0 space-y-4" aria-label="Selected agent input and output">
    <details><summary className="cursor-pointer text-sm">Execution details and refresh</summary>
      <p className="break-all text-xs">Original execution: {tag}<br/>Invocation: {call.run_id}<br/>Stage: {call.stage}</p>
      <button className={button} onClick={() => setRevision(n => n + 1)}>Refresh selected invocation</button>
    </details>
    {error && <p role="alert">{error}</p>}
    {!run && !error && <p role="status">Loading recorded invocation…</p>}
    {run && <>
      <p className="text-sm">Status: {String(run.status ?? call.status ?? 'Not recorded')} · Started: {time(run.started_at)} · Completed: {time(run.completed_at)}</p>
      <Payload label="1 · Input" value={run.input ?? run.input_data}/>
      <details><summary className="cursor-pointer">Recorded configuration, usage and error</summary>
        <Payload label="Configuration snapshot" value={run.config_snapshot}/><Payload label="Token usage" value={run.token_usage}/><Payload label="Error" value={run.error}/>
      </details>
    </>}
    <details className="space-y-2 rounded border border-paper-line p-3" aria-label="Agent steps">
      <summary className="cursor-pointer font-semibold">2 · Processing — view steps and tool calls</summary>
      <p className="text-sm text-ink-soft">Select a step for its input, tool arguments / response and output. Steps are not necessarily individual LLM requests.</p>
      {steps?.steps.map((s, i) => <button key={String(s.id)} className={`${button} block w-full text-left ${selected === offset + i ? 'ring-2 ring-current' : ''}`} aria-pressed={selected === offset + i} onClick={() => setSelected(offset + i)}>
        Step {String(s.sequence)} · {String(s.phase)} · {time(s.started_at)}
      </button>)}
      {steps && !steps.steps.length && <p>No saved steps are available for this invocation.</p>}
      <div className="flex gap-3"><button className={button} disabled={!offset} onClick={() => setOffset(n => Math.max(0, n - 50))}>Previous steps</button>
        <button className={button} disabled={steps?.next_offset == null} onClick={() => setOffset(steps!.next_offset!)}>Next steps</button></div>
      {selected !== null && !detail && !error && <p role="status">Loading selected step…</p>}
      {detail && <div className="space-y-3 rounded border-2 border-paper-line p-3">
        <div className="grid gap-3 xl:grid-cols-2"><Payload label="Step input" value={detail.input_data ?? detail.input}/><Payload label="Step output" value={detail.output_data ?? detail.output}/></div>
        <Payload label="Tool calls — recorded arguments and returned responses" value={detail.tool_call}/>
        <Payload label="LLM request metadata / usage" value={detail.llm_call}/>
        <Payload label="Step error" value={detail.error}/>
      </div>}
    </details>
    {run && <Payload label="3 · Output" value={run.output ?? run.output_data}/>}
  </div>;
}

export default function AgentTimeline({tag, initialLoop}: {tag: string; initialLoop?: number}) {
  const [page, setPage] = useState<Calls | null>(null);
  const [loop, setLoop] = useState(String(initialLoop ?? 'first'));
  const [selected, setSelected] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    const timer = setTimeout(() => c.abort(), 30000);
    setPage(null); setSelected(null); setError('');
    read<Calls>(`/api/developer/execution?run_tag=${encodeURIComponent(tag)}`, c.signal)
      .then(v => {if (!disposed) {if (v.run_tag !== tag) throw Error('Execution identity mismatch.'); setPage(v);
        setLoop(old => old === 'first' ? String(v.calls.find(c => c.loop != null)?.loop ?? '') : old);
      }})
      .catch(e => {if (!disposed) setError(c.signal.aborted ? 'Timeline read timed out. Refresh to retry.' : String(e));})
      .finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [tag, revision]);
  const all = (page?.calls ?? []).map((c, index) => ({...c, index}));
  const loops = [...new Map(all.filter(c => c.loop != null).map(c => [c.loop, c])).values()].sort((a, b) => a.loop! - b.loop!);
  const visible = all.filter(c => !loop || (loop === 'unassigned' ? c.loop == null : c.loop === Number(loop)))
    .sort((a, b) => {
      const x = timestamp(a.started_at), y = timestamp(b.started_at);
      return Number.isFinite(x) && Number.isFinite(y) ? x - y || a.index - b.index : a.index - b.index;
    });
  const chosen = visible.find(c => c.index === selected);
  return <section className="space-y-4 rounded border border-paper-line bg-paper-panel p-4" aria-label="Agent execution timeline">
    <header><h2 className="text-xl font-bold">Agent execution timeline</h2>
      <p className="text-sm text-ink-soft">Choose a replicate, then open an agent to see Input → Processing → Output.</p></header>
    <div className="flex flex-wrap gap-3"><label className="min-w-0 basis-full sm:flex-1 sm:basis-auto">Pipeline / replicate
      <select aria-label="Pipeline / replicate" className="block w-full rounded border border-paper-line bg-paper p-2" value={loop} onChange={e => {setLoop(e.target.value); setSelected(null);}}>
        <option value="">All recorded invocations</option>
        {loops.map(c => <option key={c.loop} value={c.loop}>Pipeline {c.pipeline_number ?? '?'} · Replicate {c.replicate_number ?? '?'} · Original loop {c.loop}</option>)}
        <option value="unassigned">Execution-wide / unassigned</option>
      </select></label><button className={button} onClick={() => setRevision(n => n + 1)}>Refresh timeline</button></div>
    {error && <p role="alert">{error}</p>}
    {!page && !error && <p role="status">Loading invocation identities…</p>}
    {page && <p className="text-sm text-ink-soft">{visible.length} recorded invocations · Ordered by recorded start time. Calls may overlap.</p>}
    <div>
      <ol className="space-y-3 border-l-2 border-paper-line pl-3">{visible.map((c, i) => <li key={`${c.run_id}:${c.index}`}>
        <button className={`${button} w-full text-left ${selected === c.index ? 'ring-2 ring-current' : ''}`} disabled={!c.run_id} aria-pressed={selected === c.index} aria-expanded={selected === c.index} onClick={() => setSelected(old => old === c.index ? null : c.index)}>
          <span className="block font-bold">{i + 1}. {role(c.stage)}</span>
          <span className="block text-sm">{c.status ?? 'Status not recorded'} · {typeof c.duration_seconds === 'number' ? `${c.duration_seconds.toFixed(1)} s` : 'Duration not recorded'}</span>
          <span className="block break-all text-xs text-ink-soft">{c.skill?.title ?? c.skill?.id ?? c.stage} · {time(c.started_at)}</span>
        </button>
        {chosen?.index === c.index && chosen.run_id && <div className="mt-3 rounded border border-paper-line p-4"><Invocation key={`${tag}:${chosen.run_id}:${chosen.index}`} tag={tag} call={chosen}/></div>}
        </li>)}</ol>
    </div>
    <details className="text-xs text-ink-soft"><summary className="cursor-pointer">About these records</summary>
      <p>Read-only. Credential fields and private reasoning fields are excluded. Missing messages are not reconstructed. A stored running status is not proof of process liveness. Overlapping calls do not imply sequential dependencies. Calls without timestamps retain archive order.</p>
      <pre className="overflow-auto">{JSON.stringify(visible.map(c => ({stage: c.stage, run_id: c.run_id, loop: c.loop, attribution: c.loop_source})), null, 2)}</pre>
    </details>
  </section>;
}
