// To trace how this module is used, follow its import in ExecutionReplay.tsx.
import {useEffect, useState} from 'react';

type RecordEvent = {event_id: string; at: string; event: string; identity: {wave?: number; trial?: number}; [key: string]: unknown};
export default function ContinuationReview({runTag, loop}: {runTag: string; loop: string}) {
  const [open, setOpen] = useState(false);
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState<{events: RecordEvent[]; total: number; next_offset: number | null} | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {setOffset(0); setData(null);}, [runTag, loop]);
  useEffect(() => {
    setData(null); setError('');
    if (!open || !runTag) return;
    const controller = new AbortController(); let active = true;
    const timer = setTimeout(() => controller.abort(), 30000);
    const selected = loop && loop !== 'unassigned' ? `&loop=${encodeURIComponent(loop)}` : '';
    fetch(`/api/developer/continuation-events?run_tag=${encodeURIComponent(runTag)}${selected}&offset=${offset}`, {signal: controller.signal})
      .then(async r => {if (!r.ok) throw Error(`Review records unavailable (${r.status})`); return r.json();})
      .then(d => {if (d.run_tag !== runTag) throw Error('Review execution mismatch'); if (active) setData(d);})
      .catch(e => {if (active) setError(controller.signal.aborted ? 'Review read timed out. Retry.' : String(e));})
      .finally(() => clearTimeout(timer));
    return () => {active = false; controller.abort(); clearTimeout(timer);};
  }, [runTag, loop, offset, attempt, open]);
  return <details className="rounded border border-paper-line bg-paper-panel p-4" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer font-semibold">Problems, recovery attempts and continuation decisions</summary>
    {open && <div className="mt-3 space-y-3">
      <p>Operational records for this execution {loop && loop !== 'unassigned' ? `and Loop ${loop}` : '(all loops)'}. These are not proof of scientific validity. Agent explanations are labeled separately from verified task persistence.</p>
      <p className="text-sm text-ink-soft">Trial and wave indices in raw records start at zero. Missing review records do not mean no problem occurred. Match the recorded loop to the agent timeline; no event is assigned to an invocation without an explicit reference.</p>
      <button className="rounded border border-paper-line px-3 py-2" onClick={() => setAttempt(n => n + 1)}>Refresh review records</button>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">Loading recovery records…</p>}
      {data && <><p>{data.total ? `${data.total} recorded events · showing ${offset + 1}–${offset + data.events.length}` : 'No review records. Historical events are not reconstructed.'}</p>
        {data.events.map(e => <details key={e.event_id} className="rounded border border-paper-line p-3">
          <summary className="cursor-pointer">{e.event.replaceAll('_', ' ')} · Loop {e.identity.wave == null ? '?' : e.identity.wave + 1} · {e.at}</summary>
          <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap break-all text-xs">{JSON.stringify(e, null, 2)}</pre>
        </details>)}
        <div className="flex gap-3"><button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous review events</button><button disabled={data.next_offset == null} onClick={() => setOffset(data.next_offset!)}>Next review events</button></div>
      </>}
    </div>}
  </details>;
}
