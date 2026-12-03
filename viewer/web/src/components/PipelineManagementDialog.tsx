// Local dependencies used here include PipelineSettings.tsx and FloorDetailDialog.tsx.
// For the state shown in this view, trace the selectors passed to usePipelines.
import {useLoopLabel} from '../lib/useLoopLabel';
import PipelineSettings from './PipelineSettings';
import PipelineMLSettings from './PipelineMLSettings';
import { useState } from 'react';
import { Settings2, Trash2 } from 'lucide-react';
import { usePipelines, type PipelineDefinition } from '../store/pipelines';
import FloorDetailDialog from './FloorDetailDialog';
import AdditionalAnalysisDialog from './AdditionalAnalysisDialog';
import PipelineNameEditor from './PipelineNameEditor';
import PipelineDeleteDialog from './PipelineDeleteDialog';
import PipelineSetupGuide from './PipelineSetupGuide';
import ManualPricingSettings from './ManualPricingSettings';

export default function PipelineManagementDialog({pipeline:p,onSettings,close}:{pipeline:PipelineDefinition;onSettings:()=>void;close:()=>void}) {
 const labelReplicate=useLoopLabel();
  const busy=usePipelines(s=>s.busy), error=usePipelines(s=>s.error);
  const [mlOpen,setMlOpen]=useState(false);
  const [dataOpen,setDataOpen]=useState(false);
  const [fresh,setFresh]=useState(false);
  const [retry,setRetry]=useState(false);
  const [confirm,setConfirm]=useState<'delete'|'end'|null>(null);
  const combinations=!!p.configuration.combination_skills&&Object.keys(p.configuration.combination_skills).length>0;
  const paused=!!p.running&&(p.running.pause_requested||p.running.execution_state==='paused');
  if(dataOpen)return <PipelineSettings id={p.id} section="data" close={close}/>;
  if(mlOpen)return <PipelineMLSettings pipeline={p} close={close}/>;
  if(confirm==='delete')return <PipelineDeleteDialog pipeline={p} close={()=>setConfirm(null)} onDeleted={close}/>;
  if(fresh)return <AdditionalAnalysisDialog pipeline={p} fresh close={()=>setFresh(false)}/>;
  return <FloorDetailDialog title="Pipeline settings and actions" close={close} className="pipeline-management-dialog">
    <div className="pipeline-management">
      <div className="pipeline-management-identity"><span>Pipeline {p.number}</span><h3>{p.name}</h3></div>
      <section aria-label="General settings"><h3>General settings</h3><p>Update the execution settings or give this research pipeline a recognizable name.</p>
        <div className="pipeline-management-buttons"><button disabled={busy} onClick={()=>setDataOpen(true)}>Data & target</button><button disabled={busy||combinations} aria-label={`Settings for ${p.name}`} onClick={()=>{close();onSettings();}}><Settings2 size={16}/>Execution settings</button><PipelineNameEditor pipeline={p} buttonLabel="Rename pipeline"/><button disabled={busy} onClick={()=>setMlOpen(true)}>ML evaluation and advanced settings</button></div>
      </section>
      <section aria-label="Agent skills"><h3>Agent skills</h3><p>Review the instructions for the hypothesis, machine learning, interpreter and explanation agents.</p>{combinations?<p>Review all selected flavors in the combination grid. To change the combination schedule, create a new design; saved execution schedules stay fixed.</p>:<PipelineSetupGuide/>}</section>
      <details><summary>How cost estimates work</summary><ManualPricingSettings/></details>
      <section className="pipeline-management-danger" aria-label="Execution and removal"><h3>Execution and removal</h3>
        <p>{p.running?'Delete will stop this execution first, then remove the pipeline setup. Saved run artifacts are retained.':'Delete removes this pipeline setup. Saved run artifacts are retained.'}</p>
        <div className="pipeline-management-buttons">{!p.running&&p.latest&&<button disabled={busy} onClick={()=>setFresh(true)}>Start a new execution…</button>}{paused&&<button disabled={busy} onClick={()=>setConfirm('end')}>End execution</button>}
          <button disabled={busy} aria-label={`Delete ${p.name}`} onClick={()=>setConfirm('delete')}><Trash2 size={16}/>Delete pipeline</button></div>
        {confirm==='end'&&<div className="pipeline-management-confirm" role="group" aria-label={`Confirm ${confirm} ${p.name}`}>
          <p>{`End the execution for “${p.name}”? Resume will no longer be available. Saved results remain.`}</p>
          <div className="pipeline-management-buttons"><button disabled={busy} onClick={()=>setConfirm(null)}>Cancel</button><button disabled={busy} onClick={async()=>{await usePipelines.getState().end(p.id);setConfirm(null);}}>Confirm end</button></div>
        </div>}
      </section>
      {!p.running&&p.latest&&p.failure?.loop&&<section>
        <h3>Retry from {labelReplicate({iteration:p.failure.loop,run_tag:p.latest?.run_tag})}</h3>
        <p>Keep completed results and retain the failed attempt in history. For combination designs, retry failed, skipped and unattempted combinations in the original order with recorded seeds. Completed combinations are not rerun. Other designs restart at the failed replicate.</p>
        {!retry?<button disabled={busy} onClick={()=>setRetry(true)}>Retry remaining Replicates…</button>:<div className="pipeline-management-buttons"><button disabled={busy} onClick={()=>setRetry(false)}>Cancel</button><button disabled={busy} onClick={async()=>{if(await usePipelines.getState().play(p.id,{mode:combinations?'retry_incomplete':'retry',expectedRunTag:p.latest!.run_tag}))close();}}>{combinations?'Retry unfinished combinations':'Start from '+labelReplicate({iteration:p.failure.loop,run_tag:p.latest?.run_tag})}</button></div>}
      </section>}
      {error&&<p role="alert">{error}</p>}
    </div>
  </FloorDetailDialog>;
}
