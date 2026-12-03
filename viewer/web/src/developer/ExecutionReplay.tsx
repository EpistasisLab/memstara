// To trace how this module is used, follow its import in main.tsx.
import {isConceptEvidenceReview} from '../lib/conceptEvidenceReview';
import {useEffect, useRef, useState} from 'react';
import {ArrowDownToLine, ArrowUpFromLine, Activity, ChevronRight, CircleCheck, CircleAlert, Clock3, Play, Pause, Workflow, Search, Database, Brain, FlaskConical, ChartNoAxesCombined, FileText, MessageSquare} from 'lucide-react';
import '../index.css';
import './execution-replay.css';
import ContinuationReview from './ContinuationReview';
import ExecutionEvidenceMap from './ExecutionEvidenceMap';

type Obj = Record<string, unknown>;
type Call = {run_id?: string; stage: string; loop?: number; pipeline_number?: number; replicate_number?: number; status?: string; started_at?: number; skill?: {title?: string}};
type Event = {call: Call; kind: 'input' | 'step' | 'request' | 'output'; offset?: number; step?: Obj};
const btn = 'rounded border border-paper-line bg-paper-panel px-3 py-2 disabled:opacity-40';
async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, {signal, cache: 'no-store'});
  if (!response.headers.get('content-type')?.includes('application/json')) throw Error(`Unreadable response (${response.status})`);
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : `Read failed (${response.status})`);
  return data;
}
const payloadHelp: Record<string, string> = {
  'Recorded input': 'The task message supplied when this agent invocation was created. This is not the complete conversation sent on every later LLM request.',
  'Frozen configuration / system prompt': 'The configuration saved for this invocation, including its system instructions when recorded. Request events show the application-service messages used for individual calls.',
  'Step input': 'The input stored by Motoro for this processing step. It may be a tool action or runtime phase, not a complete model prompt.',
  'Step output': 'The result stored for this processing step. Read the phase and tool record to identify what produced it.',
  'Tool arguments and returned results': 'Recorded tool names, submitted arguments and returned responses. These are separate from the agent’s final answer.',
  'LLM call record': 'Available model-call metadata and usage. A runtime step does not necessarily equal one LLM request.',
  'Step error': 'A saved error for this step, if present. Missing error text alone does not establish success.',
  'Recorded agent output': 'The final output saved on the Motoro invocation. A downstream task may instead use an artifact committed by a tool; a final answer alone does not prove that submission succeeded.',
  'Execution error': 'The error saved for this invocation, if present. Check its recorded status as well.',
  'Next invocation input': 'The task message of the next invocation in this archive view. This comparison does not prove that the preceding output was passed through unchanged.',
  'Next invocation frozen prompt / configuration': 'The next invocation’s own saved instructions and settings. They can differ from the preceding agent’s.',
  'Request event and verified input/output receipts': 'Individual request lifecycle record. Verified receipts match saved file hashes and identities, not semantic correctness. Recorded messages are application-service inputs, not a capture of the provider’s HTTP request.',
};
function agentGuide(stage: string) {
  if (isConceptEvidenceReview(stage)) return {name: 'Concept evidence review', input: 'Proposed concepts and verified OKF excerpts returned before question submission; no CSV or tools.', output: 'Advisory semantic support assessments, evidence quotes and reasons. Findings do not block analysis.'};
  if (stage.startsWith('question')) return {name: 'Question generation', input: 'Current policy: study contract, selected hypothesis skill and permitted knowledge; the question phase cannot inspect CSV columns. Historical runs may use older policies; inspect their frozen prompts.', output: 'A proposed question, concepts and their stated origins. CSV feature selection belongs to the later hypothesis mapping stage.'};
  if (stage.startsWith('hypothesis')) return {name: 'Hypothesis mapping', input: 'Assigned question, study contract and permitted evidence/catalog tools.', output: 'Selected CSV predictors, their rationale and source attribution, recorded as a task.'};
  if (stage.startsWith('data')) return {name: 'Data preparation', input: 'The selected columns and task allocation settings.', output: 'Extracted data references and recorded allocation information for ML.'};
  if (stage.startsWith('ml')) return {name: 'Model training', input: 'Task data references, selected model and evaluation settings.', output: 'Model artifacts, accepted parameters and measured performance.'};
  if (stage.startsWith('interpret')) return {name: 'Interpretation', input: 'Recorded model/data context and the selected interpretation skill.', output: 'Saved model interpretation, such as SHAP or LIME analysis.'};
  if (stage.startsWith('report') || stage.startsWith('explanation')) return {name: 'Explanation / reporting', input: 'The report context assembled by the controller and the selected reporting skill.', output: 'A saved explanation or report. Different report invocations can serve different scopes.'};
  return {name: stage, input: 'Inspect the saved input; this stage has no predefined guide.', output: 'Inspect the saved output and status.'};
}
function Payload({title, value}: {title: string; value: unknown}) {
  const content = <pre className="mt-2 max-h-[32rem] overflow-auto whitespace-pre-wrap break-all text-xs">{value == null ? 'Not recorded. No content has been inferred.' : typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre>;
  return <section className="min-w-0 rounded border border-paper-line bg-paper p-3"><h3 className="font-semibold">{title}</h3>
    {payloadHelp[title] && <p className="my-2 text-sm text-ink-soft">{payloadHelp[title]}</p>}
    {title.toLowerCase().includes('configuration') ? <details><summary className="cursor-pointer text-sm">Expand saved configuration and instructions</summary>{content}</details> : content}
  </section>;
}
function label(e: Event) {if (e.kind === 'request') return `Request · ${e.step?.event ?? e.step?.state ?? 'record'}`; return e.kind === 'step' ? `Step ${e.step?.sequence ?? '?'} · ${e.step?.phase ?? 'Unknown phase'}` : e.kind === 'input' ? 'Input and prompt' : 'Output and next input';}

export default function ExecutionReplay() {
  const [choices, setChoices] = useState<{name: string; run_tag: string}[]>([]);
  const [tag, setTag] = useState(new URLSearchParams(location.search).get('run_tag') || '');
  const [segments, setSegments] = useState<string[]>([]);
  const [segment, setSegment] = useState('');
  const [calls, setCalls] = useState<Call[]>([]);
  const [loop, setLoop] = useState('');
  const [events, setEvents] = useState<Event[]>([]);
  const [position, setPosition] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(2000);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [indexing, setIndexing] = useState('');
  const [payload, setPayload] = useState<{record: Obj; step?: Obj; next?: Obj; request?: Obj} | null>(null);
  const [payloadError, setPayloadError] = useState('');
  const [payloadRevision, setPayloadRevision] = useState(0);
  const [search, setSearch] = useState('');
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const c = new AbortController();
    read<{experiments: typeof choices}>('/api/developer/trends/catalog', c.signal).then(d => setChoices(d.experiments)).catch(e => {if (!c.signal.aborted) setError(String(e));});
    return () => c.abort();
  }, []);
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    setPlaying(false); setSegments([]); setSegment(''); setCalls([]); setEvents([]); setPayload(null); setError('');
    if (!tag) return () => c.abort();
    const timer = setTimeout(() => c.abort(), 30000);
    read<{run_tag: string; run_tags: string[]}>(`/api/developer/generation-results?run_tag=${encodeURIComponent(tag)}&limit=1`, c.signal)
      .then(d => {if (!disposed) {if (d.run_tag !== tag) throw Error('Experiment identity mismatch'); setSegments(d.run_tags); setSegment(tag);}})
      .catch(e => {if (!disposed) setError(c.signal.aborted ? 'Execution list timed out. Refresh to retry.' : String(e));}).finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [tag, revision]);
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    setCalls([]); setEvents([]); setPlaying(false); setPayload(null);
    if (!segment) return () => c.abort();
    const timer = setTimeout(() => c.abort(), 30000);
    read<{run_tag: string; calls: Call[]}>(`/api/developer/execution?run_tag=${encodeURIComponent(segment)}`, c.signal)
      .then(d => {if (!disposed) {if (d.run_tag !== segment) throw Error('Execution identity mismatch'); setCalls(d.calls); setLoop(String(d.calls.find(c => c.loop != null)?.loop ?? ''));}})
      .catch(e => {if (!disposed) setError(c.signal.aborted ? 'Invocation list timed out. Refresh to retry.' : String(e));}).finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [segment]);
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    setEvents([]); setPosition(0); setPlaying(false); setPayload(null); setError('');
    const selected = calls.filter(call => !loop || (loop === 'unassigned' ? call.loop == null : String(call.loop) === loop));
    async function index() {
      const result: Event[] = [];
      for (let i = 0; i < selected.length; i++) {
        const call = selected[i];
        if (disposed) return;
        setIndexing(`Indexing invocation ${i + 1} of ${selected.length} — metadata only`);
        result.push({call, kind: 'input'});
        const processing: Event[] = [];
        if (call.run_id) {
          let offset: number | null = 0;
          while (offset !== null) {
            const timer = setTimeout(() => c.abort(), 30000);
            let d: {run_tag: string; run_id: string; steps: Obj[]; next_offset: number | null};
            try {d = await read(`/api/developer/steps?run_tag=${encodeURIComponent(segment)}&run_id=${encodeURIComponent(call.run_id)}&offset=${offset}`, c.signal);} finally {clearTimeout(timer);}
            if (d.run_tag !== segment || d.run_id !== call.run_id) throw Error('Step index identity mismatch');
            processing.push(...d.steps.map((step, n) => ({call, kind: 'step' as const, offset: offset! + n, step})));
            if (d.next_offset !== null && d.next_offset <= offset) throw Error('Step pagination did not advance');
            offset = d.next_offset;
          }
        }
        if (call.run_id) {
          let cursor: number | null = 0;
          while (cursor !== null) {
            const timer = setTimeout(() => c.abort(), 30000);
            let d: {run_tag: string; run_id: string; events: {offset: number; event: Obj}[]; next_offset: number | null; coverage: string};
            try {d = await read(`/api/developer/request-events?run_tag=${encodeURIComponent(segment)}&run_id=${encodeURIComponent(call.run_id)}&offset=${cursor}`, c.signal);} finally {clearTimeout(timer);}
            if (d.run_tag !== segment || d.run_id !== call.run_id) throw Error('Request ledger identity mismatch');
            processing.push(...d.events.map(r => ({call, kind: 'request' as const, offset: r.offset, step: r.event})));
            if (d.coverage !== 'recorded_events_only') processing.push({call, kind: 'request', step: {event: d.coverage}});
            if (d.next_offset !== null && d.next_offset <= cursor) throw Error('Request pagination did not advance');
            cursor = d.next_offset;
          }
        }
        // Start timestamps describe overlapping intervals, not causal dependencies.
        processing.sort((a, b) => {
          const x = Date.parse(String(a.step?.at ?? a.step?.started_at ?? ''));
          const y = Date.parse(String(b.step?.at ?? b.step?.started_at ?? ''));
          return Number.isFinite(x) && Number.isFinite(y) ? x - y : 0;
        });
        result.push(...processing);
        result.push({call, kind: 'output'});
      }
      if (!disposed) {setEvents(result); setIndexing('');}
    }
    void index().catch(e => {if (!disposed) {setIndexing(''); setError(c.signal.aborted ? 'Indexing timed out. Refresh to retry; no partial index is presented as complete.' : String(e));}});
    return () => {disposed = true; c.abort();};
  }, [calls, loop, segment]);
  const event = events[position];
  const guide = event ? agentGuide(event.call.stage) : null;
  useEffect(() => {
    const c = new AbortController(); let disposed = false;
    setPayload(null); setPayloadError('');
    if (!event) return () => c.abort();
    if (!event.call.run_id) {setPayloadError('Invocation ID is missing; its saved payload cannot be retrieved.'); setPlaying(false); return () => c.abort();}
    const timer = setTimeout(() => c.abort(), 30000);
    const query = `run_tag=${encodeURIComponent(segment)}&run_id=${encodeURIComponent(event.call.run_id)}`;
    async function load() {
      const d = await read<{run_tag: string; run_id: string; record: Obj}>(`/api/developer/call?${query}`, c.signal);
      if (d.run_tag !== segment || d.run_id !== event.call.run_id) throw Error('Invocation payload identity mismatch');
      let step: Obj | undefined, next: Obj | undefined, request: Obj | undefined;
      if (event.kind === 'request' && event.offset !== undefined) {
        const v = await read<{run_tag: string; run_id: string; events: Obj[]}>(`/api/developer/request-events?${query}&offset=${event.offset}&detail=true`, c.signal);
        if (v.run_tag !== segment || v.run_id !== event.call.run_id || v.events[0]?.offset !== event.offset) throw Error('Request identity mismatch');
        request = v.events[0];
      }
      if (event.kind === 'step') {
        const v = await read<{run_tag: string; run_id: string; steps: Obj[]}>(`/api/developer/steps?${query}&offset=${event.offset}&detail=true`, c.signal);
        if (v.run_tag !== segment || v.run_id !== event.call.run_id || !v.steps.length || v.steps[0].id !== event.step?.id) throw Error('Selected step changed or is missing. Refresh the index.');
        step = v.steps[0];
      }
      if (event.kind === 'output') {
        const following = events[position + 1];
        if (following?.call.run_id) {
          const n = await read<{run_tag: string; run_id: string; record: Obj}>(`/api/developer/call?run_tag=${encodeURIComponent(segment)}&run_id=${encodeURIComponent(following.call.run_id)}`, c.signal);
          if (n.run_tag !== segment || n.run_id !== following.call.run_id) throw Error('Next invocation identity mismatch');
          next = n.record;
        }
      }
      if (!disposed) setPayload({record: d.record, step, next, request});
    }
    void load().catch(e => {if (!disposed) {setPlaying(false); setPayloadError(c.signal.aborted ? 'Payload timed out. Retry this event.' : String(e));}}).finally(() => clearTimeout(timer));
    return () => {disposed = true; clearTimeout(timer); c.abort();};
  }, [event, segment, position, events, revision, payloadRevision]);
  useEffect(() => {
    if (!playing || !payload || !event) return;
    if (position >= events.length - 1) {setPlaying(false); return;}
    const timer = setTimeout(() => setPosition(p => p + 1), speed);
    return () => clearTimeout(timer);
  }, [playing, payload, event, position, events.length, speed]);
  useEffect(() => {list.current?.querySelector('[aria-current="step"]')?.scrollIntoView({block: 'nearest', behavior: 'auto'});}, [position]);
  function jump(n: number) {setPlaying(false); setPosition(n);}
  function download() {
    const blob = new Blob([JSON.stringify({run_tag: segment, event, ...payload}, null, 2)], {type: 'application/json'});
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = `recorded-event-${position + 1}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const agentEvents = events.map((e, index) => ({...e, index})).filter(e => e.kind === 'input');
  const currentAgent = agentEvents.findIndex(e => e.call === event?.call);
  const callEvents = events.map((e, index) => ({...e, index})).filter(e => e.call === event?.call);
  const stageNodes = [
    {kind: 'input', name: 'Input', subtitle: 'Task + instructions', icon: ArrowDownToLine, target: callEvents.find(e => e.kind === 'input')},
    {kind: 'processing', name: 'Processing', subtitle: `${callEvents.filter(e => e.kind === 'step').length} steps · ${callEvents.filter(e => e.kind === 'request').length} request events`, icon: Activity, target: callEvents.find(e => e.kind === 'step' || e.kind === 'request')},
    {kind: 'output', name: 'Output', subtitle: 'Saved answer + next input', icon: ArrowUpFromLine, target: callEvents.find(e => e.kind === 'output')},
  ];
  const currentPhase = event?.kind === 'input' ? 'input' : event?.kind === 'output' ? 'output' : 'processing';
  const loops = [...new Map(calls.filter(c => c.loop != null).map(c => [c.loop, c])).values()];
  return <main className="execution-replay min-h-screen bg-paper p-4 text-ink md:p-8"><div className="mx-auto max-w-[1500px] space-y-4">
    <header><p className="text-xs text-ink-soft">MEMSTARA / DEVELOPER</p><h1 className="text-2xl font-bold">Trace one real execution</h1>
      <p>Choose an experiment and Pipeline / Replicate. Follow the saved instructions, model requests, tools and outputs — with their implementation references.</p>
      <nav className="flex gap-4 text-sm underline"><a href="/developer.html?view=walkthrough">Architecture reference</a><a href="/developer.html?view=generation-review">Experiment inspector</a><a href="/">Workspace</a></nav></header>
    <div className="replay-intro"><Workflow size={28}/><div><strong>Your experiment, one handoff at a time.</strong><p>Choose a replicate → select an agent → explore its input, processing and output.</p></div><span className="replay-badge">Read-only playback</span></div>
    <div className="grid gap-3 md:grid-cols-3"><label>Experiment<select aria-label="Experiment" className="block w-full bg-paper-panel p-2" value={tag} onChange={e => {setTag(e.target.value); const u = new URL(location.href); u.searchParams.set('run_tag', e.target.value); history.replaceState(null, '', u);}}><option value="">Select an experiment</option>{choices.map(c => <option key={c.run_tag} value={c.run_tag}>{c.name}</option>)}</select></label>
      <label>Execution segment<select aria-label="Execution segment" className="block w-full bg-paper-panel p-2" value={segment} onChange={e => setSegment(e.target.value)}>{segments.map(t => <option key={t}>{t}</option>)}</select></label>
      <label>Pipeline / replicate<select aria-label="Pipeline / replicate" className="block w-full bg-paper-panel p-2" value={loop} onChange={e => setLoop(e.target.value)}><option value="">All recorded invocations</option>{loops.map(c => <option key={c.loop} value={c.loop}>Pipeline {c.pipeline_number ?? '?'} · Replicate {c.replicate_number ?? '?'} · Loop {c.loop}</option>)}<option value="unassigned">Execution-wide / unassigned</option></select></label></div>
    <details className="text-xs text-ink-soft"><summary className="cursor-pointer">How to read this timeline · coverage and ordering</summary><p>Archive invocation order; processing events use recorded timestamps where available. A step and a request may describe overlapping parts of the same operation. Concurrent calls can overlap: adjacency is not proof of data transfer. Historical gaps, redacted credentials and private reasoning are not reconstructed. Refresh to include newly saved steps.</p></details>
    <div className="replay-controls"><button className={btn} onClick={() => {setPlaying(false); setRevision(v => v + 1);}}>Refresh archive</button><button className={btn} disabled={!events.length || !!payloadError || !!indexing} onClick={() => {if (position === events.length - 1) setPosition(0); setPlaying(v => !v);}}>{playing ? <Pause size={16}/> : <Play size={16}/>} {playing ? 'Pause playback' : 'Play records'}</button>
      <button className={btn} disabled={!position} onClick={() => jump(position - 1)}>Previous event</button><button className={btn} disabled={position >= events.length - 1} onClick={() => jump(position + 1)}>Next event</button>
      <label>Playback interval <select className="bg-paper-panel p-2" value={speed} onChange={e => setSpeed(Number(e.target.value))}><option value={4000}>4 seconds</option><option value={2000}>2 seconds</option><option value={750}>0.75 seconds</option></select></label>
      <span role="status">{indexing || (events.length ? `Event ${position + 1} / ${events.length} · ${events.filter(e => e.kind === 'step').length} saved steps indexed` : 'No indexed events')}</span></div>
    {!tag && <section className="rounded border border-paper-line bg-paper-panel p-6"><h2 className="text-xl font-semibold">Start with a real experiment</h2><p>Select an experiment above, then its execution segment and Pipeline / Replicate. No example data is substituted.</p><ol className="mt-4 space-y-2"><li>1. Choose an agent from the recorded invocation sequence.</li><li>2. Open its instructions and task, then a model request or tool operation.</li><li>3. Read the exact response and compare the saved output with the next invocation.</li></ol><p className="mt-4 text-sm">Source code links explain the implementation. Dotted connectors do not claim unrecorded data transfers or Python calls.</p></section>}
    {error && <p role="alert">{error}</p>}
    {segment && <ContinuationReview key={`${segment}:${loop}`} runTag={segment} loop={loop}/>}
    {!!events.length && <><input aria-label="Event position" className="w-full" type="range" min={0} max={events.length - 1} value={position} onChange={e => jump(Number(e.target.value))}/>
      <section className="replay-flow" aria-label="Agent sequence">
        <div className="replay-section-heading"><div><span className="replay-eyebrow">EXPERIMENT MAP</span><h2>Follow the agents</h2></div><span className="replay-badge">{agentEvents.length} recorded invocations</span></div>
        <p className="text-xs text-ink-soft">Arrows show archive order, not verified data dependencies. Repeated cards are separate invocations.</p>
        <div className="replay-track">{agentEvents.map((e, i) => {
          const status = e.call.status ?? 'unknown';
          const failed = /failed|cancelled|error/.test(status);
          const Icon = (isConceptEvidenceReview(e.call.stage) || e.call.stage.startsWith('question')) ? MessageSquare : e.call.stage.startsWith('hypothesis') ? Brain : e.call.stage.startsWith('data') ? Database : e.call.stage.startsWith('ml') ? FlaskConical : e.call.stage.startsWith('interpret') ? ChartNoAxesCombined : FileText;
          return <div className="replay-node-wrap" key={e.index}><button className={`replay-node ${i === currentAgent ? 'is-selected' : ''}`} aria-pressed={i === currentAgent} onClick={() => jump(e.index)}>
            <span className="replay-node-top"><span className="replay-node-icon"><Icon size={22}/></span><span className="replay-node-number">{String(i + 1).padStart(2, '0')}</span></span>
            <strong>{agentGuide(e.call.stage).name}</strong><span className="replay-skill">{e.call.skill?.title ?? e.call.stage}</span>
            <span className={`replay-status ${failed ? 'is-failed' : status === 'completed' ? 'is-complete' : ''}`}>{failed ? <CircleAlert size={14}/> : status === 'completed' ? <CircleCheck size={14}/> : <Clock3 size={14}/>} {status}</span>
            {i === currentAgent && <span className="replay-now">Viewing this agent</span>}
          </button>{i < agentEvents.length - 1 && <span className={`replay-connector ${playing && i === currentAgent ? 'is-moving' : ''}`} aria-hidden="true"><ChevronRight size={20}/></span>}</div>;
        })}</div>
      </section>
      {payload && event && <ExecutionEvidenceMap key={`${segment}:${position}`} stage={event.call.stage} kind={event.kind} skill={event.call.skill?.title} runId={event.call.run_id} payload={payload} playing={playing} dwell={speed} links={callEvents} onEvent={jump} onInspect={()=>setPlaying(false)}/>}
      {!payload && <p role="status">{payloadError || 'Loading the selected record before drawing the evidence map…'}</p>}
      {payloadError && <button className={btn} onClick={()=>setPayloadRevision(v=>v+1)}>Retry loading evidence map</button>}
      <details className="replay-raw-details"><summary className="cursor-pointer rounded border border-paper-line p-4">Advanced archive: all events, raw records, errors and recovery details</summary>
      <section className="replay-workbench" aria-label="Input processing output map">
        <div className="replay-section-heading"><div><span className="replay-eyebrow">AGENT {currentAgent + 1} / {agentEvents.length}</span><h2>{guide?.name}</h2></div><span className="replay-badge">{playing ? 'Playing saved records' : 'Inspecting saved records'}</span></div>
        <div className={`replay-stages ${playing ? "is-playing" : ""}`}>{stageNodes.map(({kind, name, subtitle, icon: Icon, target}, i) => <div className="replay-stage-wrap" key={kind}>
          <button disabled={!target} aria-pressed={currentPhase === kind} className={`replay-stage ${currentPhase === kind ? 'is-selected' : ''}`} onClick={() => target && jump(target.index)}><Icon size={24}/><span><strong>{name}</strong><small>{subtitle}</small></span><span className="replay-stage-index">0{i + 1}</span></button>
          {i < 2 && <ChevronRight className="replay-stage-arrow" size={20}/>}</div>)}</div>
        <div className="replay-position"><span className={playing ? 'replay-live-dot is-moving' : 'replay-live-dot'}/><strong>{label(event)}</strong><span>Event {position + 1} of {events.length}</span></div>
      </section>
      <div className="grid min-w-0 gap-4 lg:grid-cols-[300px_minmax(0,1fr)]"><aside className="replay-log"><div className="replay-section-heading"><h2>Event log</h2><Search size={17}/></div><label>Find event<input className="block w-full rounded border border-paper-line bg-paper-panel p-2" value={search} onChange={e => setSearch(e.target.value)} placeholder="Stage, phase or invocation ID"/></label>
        <div ref={list} className="mt-2 max-h-[65vh] space-y-1 overflow-auto" aria-label="Recorded event list">{events.map((e, i) => `${e.call.stage} ${label(e)} ${e.call.run_id}`.toLowerCase().includes(search.toLowerCase()) && <button key={i} aria-current={i === position ? 'step' : undefined} className={`${btn} replay-event block w-full text-left ${i === position ? 'ring-2 ring-inset ring-current' : ''}`} onClick={() => jump(i)}><span className="text-xs replay-event-meta"><span className={`replay-kind replay-kind-${e.kind}`}>{e.kind}</span> #{i + 1} · {e.call.stage}</span><strong className="block text-sm">{label(e)}</strong></button>)}</div></aside>
      <section className="min-w-0 space-y-3" aria-label="Recorded event detail">
        <div key={`${position}:${playing}`} className={`replay-card rounded border border-paper-line bg-paper-panel p-4 ${playing ? 'replay-active' : ''}`}><span className="replay-eyebrow">SELECTED RECORD</span><h2 className="text-xl font-bold">{label(event)}</h2><p>{event.call.skill?.title ?? 'Skill title not recorded'} · Recorded status: {event.call.status ?? 'Unknown'}</p><details className="mt-2 text-xs"><summary>Execution identifiers</summary><p className="break-all">{event.call.stage} · {segment} / {event.call.run_id ?? 'Invocation ID missing'}</p></details></div>
        {guide && <section className="rounded border border-paper-line bg-paper-panel p-4" aria-label="Agent role guide"><p className="mb-3 text-xs text-ink-soft">ROLE GUIDE — describes the expected workflow, not a generated summary or a claim that this invocation succeeded.</p><div className="grid gap-4 md:grid-cols-2"><div><h3 className="font-semibold">Receives</h3><p className="text-sm">{guide.input}</p></div><div><h3 className="font-semibold">Produces</h3><p className="text-sm">{guide.output}</p></div></div></section>}
        {payloadError && <div><p role="alert">{payloadError}</p><button className={btn} onClick={() => setPayloadRevision(v => v + 1)}>Retry this event</button></div>}{!payload && !payloadError && <p role="status">Loading recorded payload… Playback waits for this event.</p>}
        {payload && <><section className="rounded border border-paper-line bg-paper-panel p-4" aria-label="Invocation evidence index">
          <h3 className="font-semibold">Everything recorded for this agent</h3>
          <p className="text-sm text-ink-soft">These links cover every indexed step and request event for this invocation, including later pages. Counts describe saved records, not every internal Python function call.</p>
          <details><summary>Browse all recorded events for this invocation</summary><div className="my-3 flex flex-wrap gap-2">{callEvents.map(e => <button key={e.index} className={btn} aria-current={e.index === position ? 'true' : undefined} onClick={() => jump(e.index)}>{label(e)}</button>)}</div></details>
          <details><summary>Always available here: initial input, frozen instructions and final output</summary>
            <Payload title="Invocation input snapshot" value={payload.record.input ?? payload.record.input_data}/>
            <Payload title="Invocation configuration snapshot" value={payload.record.config_snapshot}/>
            <Payload title="Invocation output snapshot" value={payload.record.output ?? payload.record.output_data}/>
            <Payload title="Invocation usage snapshot" value={payload.record.token_usage}/>
            <Payload title="Invocation error snapshot" value={payload.record.error}/>
          </details>
          <p className="mt-3 text-sm">Python function trace: complete call tracing is not recorded by this viewer. Tool names identify recorded tool calls; source links describe implementation, not proof that every function ran. Missing inputs, prompts or outputs remain “Not recorded”.</p>
          <a className="underline text-sm" href="/developer.html?view=dependencies&file=src%2Fmemstara%2Fpipeline%2Fboard.py">Inspect source functions and dependencies</a>
        </section><button className={btn} onClick={download}>Download this event JSON</button>
          {event.kind === 'input' && <><Payload title="Recorded input" value={payload.record.input ?? payload.record.input_data}/><Payload title="Frozen configuration / system prompt" value={payload.record.config_snapshot}/></>}
          {event.kind === 'request' && <Payload title="Request event and verified input/output receipts" value={payload.request ?? event.step}/>}
          {event.kind === 'step' && <><div className="grid gap-3 xl:grid-cols-2"><Payload title="Step input" value={payload.step?.input_data ?? payload.step?.input}/><Payload title="Step output" value={payload.step?.output_data ?? payload.step?.output}/></div><Payload title="Tool arguments and returned results" value={payload.step?.tool_call}/><Payload title="LLM call record" value={payload.step?.llm_call}/><Payload title="Step error" value={payload.step?.error}/></>}
          {event.kind === 'output' && <><Payload title="Recorded agent output" value={payload.record.output ?? payload.record.output_data}/><Payload title="Execution error" value={payload.record.error}/><p className="text-sm">Next recorded invocation: compare its actual input below. This is not a verified causal handoff; the controller may transform, combine or omit outputs.</p><Payload title="Next invocation input" value={payload.next?.input ?? payload.next?.input_data}/><Payload title="Next invocation frozen prompt / configuration" value={payload.next?.config_snapshot}/></>}
          <details><summary className="cursor-pointer">Complete returned record — all available fields</summary><Payload title="Invocation record" value={payload.record}/>{payload.step && <Payload title="Step record" value={payload.step}/>}</details>
        </>}
      </section></div></details></>}
  </div></main>;
}
