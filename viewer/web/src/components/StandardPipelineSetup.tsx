import {useEffect,useState} from 'react';
import FloorDetailDialog from './FloorDetailDialog';
import KnowledgeSelect from './KnowledgeSelect';
import {DEFAULT_REQUEST,useControl} from '../store/control';
import {usePipelines} from '../store/pipelines';

export default function StandardPipelineSetup({advanced}:{advanced:()=>void}) {
  const {skills,catalog,loadSkills,loadPlaybooks}=useControl();
  const {create,closeCreation,busy,error,items}=usePipelines();
  const [source,setSource]=useState('');
  const [replicates,setReplicates]=useState(1);
  const [ready,setReady]=useState(false);
  useEffect(()=>{let mounted=true;void Promise.all([loadSkills(),loadPlaybooks()]).then(()=>{if(mounted)setReady(true);});return()=>{mounted=false;};},[loadSkills,loadPlaybooks]);
  const defaults=[DEFAULT_REQUEST.playbook_hypothesis,DEFAULT_REQUEST.playbook_interpreter,DEFAULT_REQUEST.playbook_explanation];
  const valid=ready&&defaults.every(id=>catalog.some(s=>s.id===id))&&(!source||skills.some(s=>s.skill===source))&&Number.isInteger(replicates)&&replicates>=1&&replicates<=10;
  return <FloorDetailDialog title="Start a pipeline" close={()=>{if(!busy)closeCreation();}}>
    <form className="space-y-5 p-4" onSubmit={async e=>{
      e.preventDefault();if(!valid||busy)return;
      const configuration={...structuredClone(DEFAULT_REQUEST),skill:source,pipeline_replicates:replicates,trials:1,waves:replicates,continuous:false};
      await create(`Pipeline ${[1,2,3].find(n=>!items.some(p=>p.number===n))??items.length+1}`,configuration,true);
    }}>
      <div className="flex items-center justify-between gap-4"><strong>Standard</strong><button type="button" disabled={busy} onClick={advanced} className="rounded border border-paper-line px-3 py-2">Advanced</button></div>
      <KnowledgeSelect value={source} onChange={setSource}/>
      <label className="block space-y-2">Replicates
        <input aria-label="Pipeline replicates" className="block w-full rounded border border-paper-line bg-white p-2" type="number" min={1} max={10} step={1} required value={replicates||''} disabled={busy} onChange={e=>setReplicates(Number(e.target.value))}/>
      </label>
      <p className="text-sm text-ink-muted">One replicate generates one hypothesis and runs Data, ML, Interpretation and Explanation. The default is one complete run. Repeats use the same evaluation settings and do not use earlier ML scores to guide the next hypothesis.</p>
      <p className="text-sm text-ink-muted">Replicates may generate different hypotheses; they are not independent validation or repeated fits of a fixed hypothesis. Advanced provides skill selection and model evaluation settings.</p>
      <p role="status" className="text-sm">{valid?`${replicates} complete pipeline ${replicates===1?'replicate':'replicates'} · stops after the requested count.`:'Load available skills and enter 1–10 replicates.'}</p>
      {error&&<p role="alert">{error}</p>}
      <button type="submit" disabled={!valid||busy||items.length>=3} className="rounded bg-ink px-6 py-3 font-semibold text-white disabled:opacity-40">{busy?'Starting…':'Go'}</button>
    </form>
  </FloorDetailDialog>;
}
