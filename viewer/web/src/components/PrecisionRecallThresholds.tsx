// To trace how this module is used, follow its import in ../panels/ExecutionOutputsPanel.tsx.
import {useEffect, useState} from 'react';
import type {Result} from '../types';

type Point = {index:number; threshold:number|null; precision:number; recall:number; tp:number|null; fp:number|null; fn:number|null; ap_contribution:number; endpoint:boolean};
type Curve = {status:'available'; fit:number; fit_count:number; model:string; models:{key:string;label:string}[]; model_key:string; origin:string; n_test:number; positives:number; prevalence:number; threshold_count:number; point_count:number; average_precision:number; stored_ap_matches:boolean|null; offset:number; limit:number; rows:Point[]};
type Reply = Curve | {status:'unavailable'; reason:string};
const display = (value:number) => value.toFixed(6);

export default function PrecisionRecallThresholds({result, runTag}: {result:Result; runTag:string}) {
  const [open, setOpen] = useState(false);
  const [model, setModel] = useState('');
  const [fit, setFit] = useState(0);
  const [offset, setOffset] = useState(0);
  const [reply, setReply] = useState<Reply|null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true); setError('');
    const params = new URLSearchParams({run_tag:runTag,fit:String(fit),offset:String(offset),limit:'50',model});
    fetch(`/api/result/${result.result_id}/precision-recall?${params}`, {signal:controller.signal})
      .then(async response => {if (!response.ok) throw Error('Threshold data could not be loaded.'); return response.json() as Promise<Reply>;})
      .then(value => {if (!controller.signal.aborted) setReply(value);})
      .catch(e => {if (!controller.signal.aborted) setError(e.message || 'Threshold data could not be loaded.');})
      .finally(() => {if (!controller.signal.aborted) setLoading(false);});
    return () => controller.abort();
  }, [open, model, fit, offset, result.result_id, runTag, retry]);
  const curve = reply?.status === 'available' ? reply : null;
  return <section className="output-pr-thresholds" aria-label="AP calculation thresholds" onClick={event=>event.stopPropagation()}>
    <button type="button" aria-expanded={open} onClick={()=>setOpen(!open)}>
      {open ? 'Hide' : 'Show'} AP calculation thresholds{curve ? ` · ${curve.threshold_count} thresholds` : ''}
    </button>
    {open && <div>
      <p>Read from permanent threshold evidence. Each row is a score threshold used to calculate Test AP, not the fixed decision cutoff. Equal scores share one threshold.</p>
      {loading && <p role="status">Loading permanently saved Test thresholds…</p>}
      {error && <p role="alert">{error} <button type="button" onClick={()=>setRetry(retry+1)}>Retry</button></p>}
      {!loading && !error && reply?.status === 'unavailable' && <p role="status">{reply.reason}</p>}
      {curve && !error && <>
        {curve.models.length > 1 && <label>Model <select aria-label="Model" value={model} disabled={loading} onChange={event=>{setModel(event.target.value);setFit(0);setOffset(0);}}>
          {curve.models.map(item=><option key={item.key} value={item.key}>{item.label}</option>)}
        </select></label>}
        <label>Model fit <select aria-label="Model fit" value={fit} disabled={loading} onChange={event=>{setFit(Number(event.target.value));setOffset(0);}}>
          {Array.from({length:curve.fit_count},(_,i)=><option key={i} value={i}>{i+1}</option>)}
        </select></label>
        {!loading && <>
          <p>{curve.model} · Test n={curve.n_test} · {curve.positives} positives<br/>
            PR-AUC (AP): <strong>{display(curve.average_precision)}</strong> · Positive prevalence: {display(curve.prevalence)}<br/>
            {curve.threshold_count} thresholds + 1 endpoint = {curve.point_count} coordinates.</p>
          <p role={curve.stored_ap_matches === false ? 'alert' : undefined}>
            {curve.stored_ap_matches === true ? 'The sum of saved AP contributions matches the result AP.' : curve.stored_ap_matches === false ? 'Warning: the sum of saved AP contributions differs from the result AP. Saved results have not been changed.' : 'Threshold evidence is permanently saved; no result AP is available for comparison.'}
          </p>
          <div className="output-pr-table-scroll" tabIndex={0} role="region" aria-label="All AP threshold coordinates">
            <table><thead><tr><th>#</th><th>Threshold (p ≥)</th><th>Precision</th><th>Recall</th><th>TP</th><th>FP</th><th>FN</th><th title="Area added to AP">AP contribution</th></tr></thead>
              <tbody>{curve.rows.map(row=><tr key={row.index}><td>{row.index}</td><td>{row.endpoint ? 'Endpoint (no threshold)' : String(row.threshold)}</td><td>{display(row.precision)}</td><td>{display(row.recall)}</td><td>{row.tp ?? '—'}</td><td>{row.fp ?? '—'}</td><td>{row.fn ?? '—'}</td><td>{display(row.ap_contribution)}</td></tr>)}</tbody>
            </table>
          </div>
          <p>Area added to AP = Precision × decrease in Recall to the next row. The endpoint (Recall 0, Precision 1) is a plotting convention, not observed perfect precision; its contribution is zero.</p>
          <nav aria-label="Threshold table pages"><button type="button" disabled={offset===0} onClick={()=>setOffset(Math.max(0,offset-50))}>Previous thresholds</button>
            <span>{offset+1}–{Math.min(offset+50,curve.point_count)} / {curve.point_count}</span>
            <button type="button" disabled={offset+50>=curve.point_count} onClick={()=>setOffset(offset+50)}>Next thresholds</button></nav>
        </>}
      </>}
    </div>}
  </section>;
}
