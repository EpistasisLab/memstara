// To trace how this module is used, follow its import in ResultEvidenceVisuals.tsx and
// FeatureContributionChart.tsx.
// For concrete inputs and expected outcomes, see ../../tests/ba-explorer.fixture.tsx.
import ContentOrigin from "./ContentOrigin";
import { loopLabel } from '../lib/loopLabel';
import { useState, useMemo } from 'react';
import { CartesianGrid, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts';
import {hypothesisSummaryRows} from '../lib/hypothesisSummary';
import type { Result } from '../types';

export const resultKey = (r: Result) => `${r.run_tag || ''}:${r.result_id}`;
export const resultTitle = (r: Result) => `${r.pipeline_name || 'Analysis'} · ${loopLabel(r)}`;
export const predictorNames = (r: Result) => [...new Set(r.columns_used ?? [])].filter(c => c !== r.y_column);
export function featureLabel(column: string) {
  if(column.startsWith('DX__')) return column.split('__').slice(2).join('__') || column;
  return column.replace(/^(LAB|MED|CAT)__/, '').replaceAll('__', ' · ');
}
const colors = ['rgb(var(--accent))', '#9a88db', '#d2a35a'];

export default function ResultExplorer({results,selected,onSelect}:{results:Result[];selected:string;onSelect:(key:string)=>void}) {
  const [metric,setMetric]=useState<'auroc'|'ba'>('auroc');
  const label=metric==='ba'?'BA':'AUROC';
  const ba=useMemo(()=>new Map(results.map(r=>{const rows=hypothesisSummaryRows([r]);const values=rows.map(x=>x.balancedAccuracy);return [resultKey(r),values.length && values.every(v=>v!==null)?(values as number[]).reduce((a,b)=>a+b,0)/values.length:null] as const;})),[results]);
  const score=(r:Result)=>metric==='ba'?(ba.get(resultKey(r))??null):(r.auc!=null&&Number.isFinite(r.auc)?r.auc:null);
  const [query,setQuery]=useState('');
  const [sort,setSort]=useState('recent');
  const [limit,setLimit]=useState(12);
  const measured=results.filter(r=>score(r)!==null);
  const groups=[...new Set(results.map(r=>r.pipeline_name||r.run_tag||'Analysis'))];
  const best=measured.length?Math.max(...measured.map(r=>score(r)!)):null;
  const matching=results.filter(r=>[resultTitle(r),r.hypothesis,r.perspective,...predictorNames(r)].join(' ').toLowerCase().includes(query.toLowerCase()));
  const ordered=[...matching].sort((a,b)=>sort==='auc'?(score(b)??-1)-(score(a)??-1):sort==='simple'?predictorNames(a).length-predictorNames(b).length:Date.parse(b.created_at)-Date.parse(a.created_at)||b.result_id-a.result_id);
  const points=measured.map(r=>({x:predictorNames(r).length,y:score(r)!,key:resultKey(r),title:resultTitle(r),question:r.perspective||r.hypothesis,group:r.pipeline_name||r.run_tag||'Analysis'}));
  return <section className="result-explorer" aria-label="Visual results explorer">
    <header><p className="result-eyebrow">FROM QUESTIONS TO EVIDENCE</p><h3>Explore what the pipelines found</h3><p>Compare measured results, choose a replicate, and inspect the features and evidence behind it.</p><ContentOrigin kind="proposal" compact/><p>Question and hypothesis text are research proposals. Performance metrics, counts and sorting are calculated from recorded data.</p></header>
    <div className="result-summary-grid">
      <div><span>Analyses in this view</span><strong>{results.length}</strong><small>{groups.length} pipeline{groups.length===1?'':'s'} in this view</small></div>
      <div><span>With {label} measured</span><strong>{measured.length}</strong><small>{results.length-measured.length} without a defined {label}</small></div>
      <div><span>Highest observed {label}</span><strong>{best?.toFixed(3)??'—'}</strong><small>Descriptive maximum, not a recommendation</small></div>
    </div>
    <section className="result-chart-card">
      <h4>Predictive performance vs. number of inputs</h4><p>Each point is one analysis. {metric==='ba'?'Higher means better average sensitivity and specificity;':'Higher means better ranking of outcomes;'} farther right means more predictor columns. Select a point or an analysis below.</p>
      {points.length ? <ResponsiveContainer width="100%" height={280}>
        <ScatterChart margin={{top:20,right:20,bottom:30,left:0}}>
          <CartesianGrid stroke="rgb(var(--line))" strokeDasharray="3 4"/>
          <XAxis type="number" dataKey="x" name="Predictors" allowDecimals={false} domain={[0,'dataMax + 1']} label={{value:'Number of predictor columns',position:'insideBottom',offset:-18,fill:'rgb(var(--ink-soft))'}}/>
          <YAxis type="number" dataKey="y" name={label} domain={[0,1]} ticks={[0,.25,.5,.75,1]} width={45}/>
          <ReferenceLine y={.5} stroke="rgb(var(--ink-soft))" strokeDasharray="5 4" label={{value:metric==='ba'?'Reference · BA 0.5':'Chance ranking · AUROC 0.5',position:'insideTopRight',fill:'rgb(var(--ink-soft))',fontSize:11}}/>
          <Tooltip content={({active,payload})=>{const p=payload?.[0]?.payload;return active&&p?<div className="result-chart-tooltip"><strong>{p.title}</strong><p>{label} {Number(p.y).toFixed(4)} · {p.x} predictors</p><p>{p.question}</p></div>:null;}}/>
          {groups.map((group,i)=><Scatter key={group} name={group} data={points.filter(p=>p.group===group)} fill={colors[i%colors.length]} isAnimationActive={false} onClick={(p)=>{if(p?.payload?.key)onSelect(p.payload.key);}}/>)}
        </ScatterChart>
      </ResponsiveContainer>:<p className="result-empty">No defined {label} is available yet. Unmeasured analyses remain in the list below.</p>}
      <div className="result-legend">{groups.map((g,i)=><span key={g}><i style={{background:colors[i%colors.length]}}/>{g}</span>)}</div>
      <p className="result-caveat">{metric==='ba'?'BA averages sensitivity and specificity at the recorded threshold. Across model fits, the displayed BA is their arithmetic mean; all fits must have defined BA.':'AUROC measures ranking, not clinical benefit or causation.'} Comparisons require compatible targets, datasets and evaluation settings. Overlapping points can be selected individually in the list.</p>
    </section>
    <div className="result-explorer-controls"><label>Test performance<select aria-label="Explorer performance metric" value={metric} onChange={e=>setMetric(e.target.value as 'auroc'|'ba')}><option value="auroc">AUROC</option><option value="ba">Balanced accuracy (BA)</option></select></label><label>Find an analysis<input aria-label="Search results" value={query} onChange={e=>{setQuery(e.target.value);setLimit(12);}} placeholder="Question, feature or pipeline"/></label><label>Order by<select aria-label="Sort results" value={sort} onChange={e=>setSort(e.target.value)}><option value="recent">Newest analysis</option><option value="auc">Highest observed {label}</option><option value="simple">Fewest predictors</option></select></label></div>
    <div className="result-picker" aria-label="Choose an analysis">{ordered.slice(0,limit).map(r=><button key={resultKey(r)} aria-pressed={selected===resultKey(r)} onClick={()=>onSelect(resultKey(r))}>
      <span className="result-picker-title">{resultTitle(r)}</span><span className="result-picker-question">{r.perspective||r.hypothesis}</span>
      <span className="result-picker-metrics"><strong>{label} {score(r)?.toFixed(3)??'not recorded'}</strong><span>{predictorNames(r).length} predictors · {r.model||'Model not recorded'}</span></span>
      <span className="result-auc-track" aria-hidden="true"><i style={{width:`${Math.max(0,Math.min(1,score(r)??0))*100}%`}}/><b/></span>
      <span className="result-picker-action">{selected===resultKey(r)?'Showing evidence below':'Inspect this analysis →'}</span>
    </button>)}</div>
    {!ordered.length&&<p className="result-empty">No analyses match your search. <button onClick={()=>setQuery('')}>Clear search</button></p>}
    {ordered.length>limit&&<button className="result-more" onClick={()=>setLimit(n=>n+12)}>Show 12 more ({ordered.length-limit} remaining)</button>}
    <p className="result-caveat">The {label} bars use a 0–1 scale; the center marker is 0.5. New results appear automatically while your selected analysis stays open.</p>
  </section>;
}
