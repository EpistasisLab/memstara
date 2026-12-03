// To trace how this module is used, follow its import in WindowWorkspace.tsx.
// For concrete inputs and expected outcomes, see ../../tests/saved-output-counts.fixture.tsx.
// For the state shown in this view, trace the selectors passed to usePipelines.
import { useEffect, useState } from 'react';
import { Activity, Sparkles, Layers3, AlertCircle, Clock3, DollarSign, ArrowUpRight } from 'lucide-react';
import { usePipelines } from '../store/pipelines';
import { useLiveOutputs } from '../store/liveOutputs';
import { useViewer } from '../store/viewer';
import { liveOutputScope } from '../lib/liveOutputScope';
import {scopedSavedCounts, workspaceOutputHeads} from '../lib/savedOutputCounts';
import './exploration-summary.css';
import type { WorkspaceCostState } from '../lib/useWorkspaceCost';

/** Workspace scope only: retained records are never presented as lifetime totals. */
export default function ExplorationSummary({costState}: {costState: WorkspaceCostState}) {
  const pipelines = usePipelines(s => s.items);
  const loaded = usePipelines(s => s.loaded);
  const controlError = usePipelines(s => s.error);
  const live = useLiveOutputs();
  const [now, setNow] = useState(() => Date.now());
  const [seen, setSeen] = useState<Set<number>>(() => new Set());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const heads = workspaceOutputHeads(pipelines);
  const tags = liveOutputScope(heads, live.tags, live.continuationGroups);
  const counts = heads.length ? scopedSavedCounts(live.savedCounts, tags) : {results: 0, questions: 0};
  const fresh = new Set(live.events.filter(e => tags.has(e.run_tag) && e.stage === 'result' && e.fresh && e.result_id !== null).map(e => e.result_id!));
  const unread = [...fresh].filter(id => !seen.has(id)).length;
  const active = pipelines.filter(p => p.running && p.running.execution_state !== 'paused');
  const waiting = active.filter(p => p.running?.waiting_for_questions).length;
  const issues = pipelines.filter(p => (p.progress.counts?.failed ?? 0) > 0 || (!p.latest?.report_recovered&&p.latest?.exit_code != null && p.latest.exit_code !== 0));
  const age = live.updatedAt ? Math.max(0, Math.floor((now - Date.parse(live.updatedAt)) / 1000)) : null;
  const currentTags = [...new Set(heads)].sort().join(',');
  const stale = !!controlError || !!live.error || (tags.size > 0 && (live.tags !== currentTags || age === null || age > 15));
  const starts = active.map(p => Date.parse(p.running!.started)).filter(Number.isFinite);
  const seconds = starts.length ? Math.max(0, Math.floor((now - Math.min(...starts)) / 1000)) : null;
  const elapsed = seconds === null ? '—' : seconds >= 3600 ? `${Math.floor(seconds / 3600)}h ${Math.floor(seconds % 3600 / 60)}m` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  const navigate = (view: 'scene' | 'clinician' | 'discovery' | 'chain' | 'agents') => useViewer.getState().setView(view);
  const ready = loaded && live.tags === currentTags && (!tags.size || live.updatedAt !== null);
  return <section className="exploration-summary" aria-label="Live exploration summary">
    <div className="exploration-summary-heading">
      <div><h2>Current pipelines</h2><p>Status and results including continued executions.</p></div>
      <span data-help="Connection freshness" tabIndex={0} className={`summary-connection ${stale ? 'summary-warning' : ''}`} title={controlError || live.error || 'Latest output refresh; inactive browser tabs pause polling.'}>
        <i aria-hidden="true" />{!loaded ? 'Connecting' : stale ? 'Updates delayed' : tags.size ? 'Live updates' : 'Ready to start'}
        {age !== null && tags.size > 0 && ` · ${age}s since sync`}
      </span>
    </div>
    <div className="exploration-summary-grid">
      <button className="summary-primary" onClick={() => navigate('scene')}>
        <span className="summary-card-label"><Activity size={16}/><span>Active pipelines</span><ArrowUpRight size={13}/></span>
        <strong>{!loaded || stale ? '—' : active.length}<b> / {loaded ? pipelines.length : '—'}</b></strong>
        <span className="summary-card-description">{stale ? 'Status unconfirmed' : waiting > 0 ? `${waiting} waiting for knowledge` : 'Running / configured pipelines'}</span>
      </button>
      <button className={unread > 0 ? 'summary-fresh' : ''} onClick={() => { setSeen(new Set([...seen, ...fresh])); navigate('clinician'); }}>
        <span className="summary-card-label"><Sparkles size={16}/><span>New results to review</span><ArrowUpRight size={13}/></span>
        <strong>{ready ? unread : '—'}</strong>
        <span className="summary-card-description">New arrivals this visit; not validated discoveries</span>
      </button>
      <button onClick={() => navigate('discovery')}>
        <span className="summary-card-label"><Layers3 size={16}/><span>Saved results</span><ArrowUpRight size={13}/></span>
        <strong>{ready && !stale && counts ? counts.results.toLocaleString() : '—'}</strong>
        <span className="summary-card-description">{ready && !stale && counts ? `${counts.questions.toLocaleString()} saved questions · current workspace` : stale ? 'Count updates delayed' : 'Saved count unavailable; waiting for records'}</span>
      </button>
      <button className={issues.length || stale ? 'summary-warning' : ''} onClick={() => { if (issues[0]) { usePipelines.getState().focus(issues[0].id); navigate('scene'); } else navigate(stale ? 'agents' : 'chain'); }}>
        <span className="summary-card-label"><AlertCircle size={16}/><span>Pipelines to inspect</span><ArrowUpRight size={13}/></span>
        <strong>{!loaded || stale ? '—' : issues.length}</strong>
        <span className="summary-card-description">{stale ? 'Check connection before interpreting status' : 'Recorded failures or unsuccessful exits; check retries'}</span>
      </button>
      <button onClick={() => navigate('agents')}>
        <span className="summary-card-label"><Clock3 size={16}/><span>Active execution age</span><ArrowUpRight size={13}/></span>
        <strong>{stale ? '—' : elapsed}</strong>
        <span className="summary-card-description">{stale ? 'Active status unconfirmed' : !active.length ? 'No active execution' : seconds === null ? 'Start time not recorded' : 'Since the earliest active start; includes pauses'}</span>
      </button>
      <button className={`summary-cost ${costState.delayed || costState.partial ? 'summary-warning' : ''}`} onClick={() => navigate('agents')}>
        <span className="summary-card-label"><DollarSign size={16}/><span>Estimated LLM cost</span><ArrowUpRight size={13}/></span>
        <strong>{costState.label}</strong>
        <span className="summary-card-description">{costState.description}</span>
        <span className="cost-refresh-note">Updates every 10 seconds</span>
      </button>
    </div>
    <p className="summary-scope-note">{stale ? 'Updates are delayed; retained results may be out of date. ' : ''}Saved counts cover all recorded results and non-cleared questions in current workspace experiments, including continued executions, as of the latest refresh. Result records are not completed replicates. Live activity is a recent sample; its browser cache does not limit these totals. Cost includes prior attempts in each current experiment.</p>
  </section>;
}
