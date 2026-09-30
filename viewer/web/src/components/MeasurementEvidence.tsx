import type {Result} from '../types';
const number=(value:number|null|undefined)=>value==null?'Not recorded / undefined':value.toFixed(4);
export default function MeasurementEvidence({result}:{result:Result}){
 const runs=result.evaluation?.evaluation?.replicates??[];
 if(!runs.length)return null;
 return <details className="mb-4" aria-label="Recorded ML measurements"><summary className="cursor-pointer font-bold">Metrics and confusion matrices</summary>
  <p className="my-2 text-xs">Held-out evaluations; exploratory results are not independent validation. PR-AUC uses trapezoidal integration; AP is non-interpolated. Lower Brier is better. Classification cutoff: 0.5.</p>
  {runs.map((r,i)=><section key={i} className="my-3 min-w-0 border-t border-paper-line pt-3"><h4 className="font-semibold">Split evaluation {i+1} · seed {r.seed}</h4>
   <dl className="grid grid-cols-2 gap-2 text-xs">{Object.entries({'AUROC':r.auc,'PR-AUC':r.pr_auc,'Average precision':r.average_precision,'Brier':r.brier,'F1 at 0.5':r.f1_at_0_5}).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{number(value)}</dd></div>)}</dl>
   {r.confusion_matrix?<><div className="my-2 overflow-auto"><table className="w-full text-xs"><caption>Confusion matrix · rows: actual · columns: predicted · positive class: 1</caption><thead><tr><th>Actual / predicted</th><th>0</th><th>1</th></tr></thead><tbody>{r.confusion_matrix.matrix.map((row,j)=><tr key={j}><th>{j}</th>{row.map((count,k)=><td key={k}>{count}</td>)}</tr>)}</tbody></table></div>
    <details><summary>All confusion-derived metrics and formulas</summary><dl className="space-y-2 text-xs">{Object.entries(r.confusion_matrix.metrics).map(([key,value])=><div key={key} className="break-words"><dt className="font-semibold">{key.replaceAll('_',' ')}</dt><dd>{number(value)}{r.confusion_matrix?.unavailable[key]?` · ${r.confusion_matrix.unavailable[key]}`:''}</dd><dd>{r.confusion_matrix?.formulas[key]}</dd></div>)}</dl></details>
   </>:<p className="mt-2 text-xs">Confusion matrix was not recorded in this historical evaluation.</p>}
  </section>)}
 </details>;
}
