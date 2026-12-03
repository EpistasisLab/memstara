// To trace how this module is used, follow its import in PipelineRowActions.tsx.
// For the state shown in this view, trace the selectors passed to usePipelines.
import {useState} from 'react';
import FloorDetailDialog from './FloorDetailDialog';
import {usePipelines, type PipelineDefinition} from '../store/pipelines';

export default function PipelineRetryDialog({pipeline:p,close}:{pipeline:PipelineDefinition;close:()=>void}) {
  const [source]=useState({tag:p.latest?.run_tag??'',replicate:p.failure?.loop});
  const combinations=!!p.configuration.combination_skills&&Object.keys(p.configuration.combination_skills).length>0;
  const busy=usePipelines(s=>s.busy),error=usePipelines(s=>s.error);
  const changed=!!p.running||p.latest?.run_tag!==source.tag||p.failure?.loop!==source.replicate;
  const valid=Number.isInteger(source.replicate)&&Number(source.replicate)>0;
  return <FloorDetailDialog title="Retry remaining replicates" close={()=>{if(!busy)close();}} className="pipeline-management-dialog">
    <div className="pipeline-management">
      <h3>{p.name}</h3>
      <p>{combinations?'Run failed, skipped and unattempted combinations using their original order and recorded seeds. Completed combinations stay in the original execution and are not rerun.':`Start a new execution at Replicate ${source.replicate}. Earlier completed results stay saved.`}</p>
      <p>Selected work starts again with new model calls and training. The original attempt stays saved. Model calls may incur cost.</p>
      {changed&&<p role="alert">The execution changed. Close this window and review the pipeline again.</p>}
      {error&&<p role="alert">{error}</p>}
      <div className="pipeline-management-buttons">
        <button disabled={busy} onClick={close}>Cancel</button>
        <button disabled={busy||changed||!valid} onClick={async()=>{if(await usePipelines.getState().play(p.id,{mode:combinations?'retry_incomplete':'retry',expectedRunTag:source.tag}))close();}}>{busy?'Starting…':combinations?'Retry unfinished combinations':`Retry from Replicate ${source.replicate}`}</button>
      </div>
    </div>
  </FloorDetailDialog>;
}
