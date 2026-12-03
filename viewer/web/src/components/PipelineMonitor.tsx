// To trace how this module is used, follow its import in ../App.tsx.
import { Bell, Volume2, VolumeX, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { pipelineLoopLabel } from '../lib/pipelineProgress';
import { clinicalPipelineStatus } from '../lib/clinicalLog';
import type { PipelineDefinition } from '../store/pipelines';

const minute = 60_000;

function chime(context: AudioContext | null) {
  if (context?.state !== 'running') return;
  const tone = context.createOscillator();
  const volume = context.createGain();
  const now = context.currentTime;
  tone.frequency.value = 660;
  volume.gain.setValueAtTime(0.001, now);
  volume.gain.exponentialRampToValueAtTime(0.12, now + 0.025);
  volume.gain.exponentialRampToValueAtTime(0.001, now + 0.35);
  tone.connect(volume).connect(context.destination);
  tone.onended = () => { tone.disconnect(); volume.disconnect(); };
  tone.start(now);
  tone.stop(now + 0.36);
}

function summary(p: PipelineDefinition) {
  const progress = p.progress;
  const exploration = progress.exploration;
  const parts = [`Experiment ${p.number}`];
  if (p.experiment_progress || progress.iteration != null) parts.push(pipelineLoopLabel(p));
  parts.push(clinicalPipelineStatus(p));
  if (!p.experiment_progress && exploration) parts.push(`This run: ${exploration.completed} completed, ${exploration.blocked} blocked.`);
  if (exploration?.outcome === 'blocked' && exploration.reason) parts.push(exploration.reason);
  return parts.join(' · ');
}

export default function PipelineMonitor() {
  const audio = useRef<AudioContext | null>(null);
  const [sound, setSound] = useState(false);
  const [soundError, setSoundError] = useState(false);
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [checked, setChecked] = useState('');
  useEffect(() => {
    let disposed = false;
    let pending = false;
    let lastCheck = 0;
    let unavailable = false;
    let previous: Map<string, string> | undefined;
    let active = new Set<string>();
    async function check() {
      if (pending || disposed) return;
      pending = true;
      lastCheck = Date.now();
      try {
        const response = await fetch('/control/pipelines', {cache:'no-store', signal:AbortSignal.timeout(10000)});
        if (!response.ok) throw Error();
        const data = await response.json();
        if (!Array.isArray(data?.pipelines)) throw Error();
        if (disposed) return;
        const pipelines: PipelineDefinition[] = data.pipelines;
        const messages = pipelines.filter(p => p.running || active.has(p.id) ||
          (previous && p.latest && previous.get(p.id) !== p.latest.run_tag)).map(summary);
        if (unavailable) messages.unshift('Pipeline status connection restored.');
        active = new Set(pipelines.filter(p => p.running).map(p => p.id));
        previous = new Map(pipelines.map(p => [p.id, (p.running ?? p.latest)?.run_tag ?? '']));
        unavailable = false;
        setLines(messages.length ? messages : ['No running experiments.']);
        if (messages.length) { setOpen(true); chime(audio.current); }
      } catch {
        if (disposed) return;
        setLines(['Pipeline status is unavailable. Checking again in one minute.']);
        if (!unavailable) { setOpen(true); chime(audio.current); }
        unavailable = true;
      } finally {
        pending = false;
        if (!disposed) setChecked(new Date().toLocaleTimeString());
      }
    }
    const resume = () => { if (!document.hidden && Date.now() - lastCheck >= minute) void check(); };
    void check();
    const timer = window.setInterval(() => void check(), minute);
    document.addEventListener('visibilitychange', resume);
    return () => {
      disposed = true;
      clearInterval(timer);
      document.removeEventListener('visibilitychange', resume);
      if (audio.current) void audio.current.close();
      audio.current = null;
    };
  }, []);
  async function toggleSound() {
    try {
      if (audio.current?.state === 'running') {
        await audio.current.suspend();
      } else {
        const context = audio.current ?? new AudioContext();
        audio.current = context;
        context.onstatechange = () => setSound(context.state === 'running');
        await context.resume();
        chime(context);
      }
      setSound(audio.current?.state === 'running');
      setSoundError(false);
    } catch { setSoundError(true); }
  }
  return <>
    <button type="button" title="Pipeline alerts" aria-label="Pipeline alerts" aria-expanded={open} onClick={() => setOpen(!open)}><Bell size={18}/></button>
    {open && createPortal(<aside aria-label="Pipeline monitor" className="fixed bottom-4 right-4 z-[1000] w-96 max-w-[calc(100vw-2rem)] rounded-xl border bg-white p-4 text-sm text-slate-900 shadow-xl">
      <div className="flex items-center justify-between gap-3"><strong>Pipeline alerts</strong><button aria-label="Dismiss pipeline alerts" onClick={() => setOpen(false)}><X size={18}/></button></div>
      <p className="my-2 text-xs">Every minute · {checked || 'Checking…'}</p>
      <ul aria-live="polite" className="max-h-[35vh] overflow-auto">{lines.map((line, i) => <li className="py-1" key={i}>{line}</li>)}</ul>
      <button className="mt-2 inline-flex items-center gap-2 underline" aria-pressed={sound} onClick={() => void toggleSound()}>{sound ? <Volume2 size={16}/> : <VolumeX size={16}/>} {sound ? 'Mute alert sound' : 'Enable alert sound'}</button>
      {soundError && <p role="alert">Sound could not be enabled. Check this tab’s audio settings.</p>}
    </aside>, document.body)}
  </>;
}
