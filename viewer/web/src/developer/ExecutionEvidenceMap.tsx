// To trace how this module is used, follow its import in ExecutionReplay.tsx.
import {isConceptEvidenceReview} from '../lib/conceptEvidenceReview';
import {useEffect, useState} from 'react';
import {ArrowDown, ArrowUpRight, Code2, FileText, Database, Brain, Wrench, CornerDownRight} from 'lucide-react';
import './execution-evidence-map.css';
type Obj = Record<string, unknown>;
type Evidence = {record: Obj; step?: Obj; next?: Obj; request?: Obj};
type Link = {index:number; kind:string; step?:Obj};
const object = (v:unknown):Obj => v && typeof v==='object' && !Array.isArray(v) ? v as Obj : {};
function parsed(v:unknown):unknown {if(typeof v !== 'string')return v;try{return JSON.parse(v);}catch{return v;}}
const serialize=(v:unknown)=>typeof v==='string'?v:JSON.stringify(v,null,2);
const source=(file:string)=>`/developer.html?view=dependencies&file=${encodeURIComponent(file)}`;
function CodeLinks({stage,tool}:{stage:string;tool:string}) {
 const paths:[string,string][]=[['src/memstara/pipeline/board.py','call_agent → _call_agent_uncontrolled'],['src/memstara/pipeline/llm.py','PipelineLLMService · model service integration']];
 if(isConceptEvidenceReview(stage))paths.unshift(['src/memstara/pipeline/concept_evidence_review.py','review_concepts · assess recorded evidence']);
 else if(stage.startsWith('question'))paths.unshift(['src/memstara/pipeline/question_isolation.py','generate · isolated question phase']);
 if(stage.startsWith('interpret'))paths.unshift(['src/memstara/interpretation_fanout.py','expand / aggregate · interpretation branches']);
 if(stage.startsWith('report')||stage.startsWith('explanation'))paths.unshift(['src/memstara/specialist_explanation.py','prepare / execute / finish · explanation']);
 const name=tool.split(/[.:/]/).at(-1)??'';
 const files:Record<string,string>={match_concepts:'matcher',match_concept:'matcher',review_candidate:'matcher',okf_browse:'okf',okf_read:'okf',okf_search:'okf',register_concepts:'blackboard',propose_questions:'blackboard',create_task:'blackboard',submit_result:'blackboard',claim_question:'blackboard',claim_task:'blackboard',slice_columns:'data',describe_dataset:'data',train_and_score:'ml',get_ml_configuration:'ml'};
 if(files[name])paths.push([`src/memstara/mcp_servers/${files[name]}.py`,`${name} · tool implementation`]);
 return <div className="evidence-code"><p>Current source references — not a captured runtime stack. Historical code may differ. No claim that every listed function ran.</p>{paths.map(([file,label])=><a key={file} href={source(file)} target="_blank" rel="noreferrer"><Code2 size={16}/><span><b>{label}</b><code>{file}</code></span><ArrowUpRight size={14}/></a>)}</div>;
}
function Content({value}:{value:unknown}) {
 const v=parsed(value);
 if(v==null)return <p className="evidence-missing">Not available in this selected record. Nothing has been reconstructed.</p>;
 if(typeof v==='object'&&!Array.isArray(v))return <div className="evidence-fields">{Object.entries(v as Obj).map(([k,x])=><details key={k} open={['messages','content','arguments','result','input','output','question','predictor_concepts','feature_mapping'].includes(k)}><summary>{k}</summary><pre>{serialize(x)}</pre></details>)}</div>;
 return <pre>{serialize(v)}</pre>;
}
export default function ExecutionEvidenceMap({stage,kind,skill,runId,payload,playing,dwell,links,onEvent,onInspect}:{stage:string;kind:string;skill?:string;runId?:string;payload:Evidence;playing:boolean;dwell:number;links:Link[];onEvent:(index:number)=>void;onInspect:()=>void}) {
 const record=payload.record,step=payload.step;
 const tool=object(parsed(step?.tool_call));
 const fn=object(tool.function);
 const toolName=String(tool.tool_name??tool.name??fn.name??'Tool name not recorded');
 const args=tool.arguments??tool.input??tool.parameters??fn.arguments;
 const response=tool.result??tool.output??tool.response;
 const receipts=object(payload.request?.receipts);
 const verified=Object.entries(receipts).filter(([,v])=>object(v).status==='verified');
 // Preserve receipt identities and fields. Never infer a prompt from a neighbouring step.
 const requestData=verified.length?Object.fromEntries(verified.map(([k,v])=>[k,object(v).record])):undefined;
 const defaultNode=kind==='input'?'task':kind==='request'?'request':kind==='step'?'tool':'output';
 const [selected,setSelected]=useState(defaultNode);
 useEffect(()=>{
  if(!playing)return;
  const next=kind==='step'?'response':kind==='output'&&payload.next?'next':null;
  if(!next)return;
  const timer=setTimeout(()=>setSelected(next),Math.max(250,dwell/2));
  return()=>clearTimeout(timer);
 },[playing,kind,dwell,payload.next]);
 const nodes=[
  {id:'code',title:'Who runs this?',brief:'Controller and implementation',icon:Code2,value:undefined,help:'The controller coordinates the agent. The links identify the current implementation; they are not evidence of a particular Python call stack.'},
  {id:'instructions',title:'What instructions did it receive?',brief:skill??'Frozen prompt / selected skill',icon:FileText,value:record.config_snapshot,help:'Saved configuration for this invocation. Look inside the recorded prompt for the assembled role instructions, skill and permitted tools. Missing individual components are not substituted from today’s files.'},
  {id:'task',title:'What was the assigned task?',brief:'Initial agent input',icon:FileText,value:record.input??record.input_data,help:'The saved initial input of this exact agent invocation. This is distinct from later request messages.'},
  {id:'request',title:'What reached the model?',brief:kind==='request'?String(object(payload.request?.event).event??'Request receipt'):'Select a request event',icon:Brain,value:requestData,help:'Hash- and identity-verified request receipts, when available. These contain application-service payloads, not provider HTTP wire captures. Receipt verification does not certify scientific correctness.'},
  {id:'tool',title:'Which tool did it ask to use?',brief:kind==='step'?toolName:'Select a processing step',icon:Wrench,value:Object.keys(tool).length?{tool_name:toolName,arguments:args??null,complete_tool_record:tool}:step?.input_data??step?.input,help:'Exact recorded tool name and arguments when available. A processing step can be a non-tool runtime phase; missing tool metadata is not inferred.'},
  {id:'response',title:'What came back?',brief:'Tool response / step output',icon:Database,value:response??step?.output_data??step?.output,help:'The recorded response. For OKF tools inspect the returned excerpts; for the matcher inspect concepts, candidate columns, scores and retrieval IDs. A high score does not establish biomedical support.'},
  {id:'output',title:'What did the agent save?',brief:'Final output and status',icon:FileText,value:record.output??record.output_data,help:'The saved final agent output. Tool submissions may hold the actual task/result artifacts; final prose alone does not prove a successful database commit.'},
  {id:'next',title:'What did the next invocation receive?',brief:'Comparison — link not established',icon:CornerDownRight,value:payload.next?{input:payload.next.input??payload.next.input_data,config_snapshot:payload.next.config_snapshot}:undefined,help:'Available on an output event. This is the next archived invocation’s own input, not proof that the previous output was passed through. Parallel branches and controller transformations can intervene.'},
 ];
 const chosen=nodes.find(n=>n.id===selected)??nodes[2];
 const currentError=step?.error??record.error;
 return <section className={`evidence-map ${playing?'is-playing':''}`} aria-label="Actual execution evidence map">
  <header><div><span className="evidence-eyebrow">ONE INVOCATION · FOLLOW THE DATA</span><h2>{skill??stage}</h2><p>Click a numbered stop to open the actual record. Playback changes the selected invocation/event; dotted links explain reading order, not proven causality.</p></div><span className="evidence-record-id">{runId??'Missing invocation ID'}</span></header>
  <div className="evidence-workspace"><nav aria-label="Evidence journey">{nodes.map((n,i)=><div key={n.id}><button className={`evidence-stop ${n.id===chosen.id?'is-selected':''}`} aria-pressed={n.id===chosen.id} onClick={()=>{onInspect();setSelected(n.id);}}><span className="evidence-stop-number">{i+1}</span><n.icon size={19}/><span><b>{n.title}</b><small>{n.brief}</small><em>{n.id==='code'?'Source reference':n.value!=null?'Available in selected record':'Not in selected record'}</em></span></button>{i<nodes.length-1&&<div className="evidence-wire" aria-hidden="true"><ArrowDown size={14}/><i/></div>}</div>)}</nav>
   <article className="evidence-reader" aria-label="Selected evidence"><div className="evidence-reader-heading"><span className="evidence-eyebrow">{chosen.id==='code'?'IMPLEMENTATION REFERENCE':'SAVED EVIDENCE'}</span><h3>{chosen.title}</h3><p>{chosen.help}</p></div>
    {chosen.id==='code'?<CodeLinks stage={stage} tool={toolName}/>:<Content value={chosen.value}/>}
    {chosen.id==='request'&&<details><summary>Receipt verification and original request event</summary><Content value={payload.request}/></details>}
    {['request','tool','response'].includes(chosen.id)&&<div className="evidence-event-picker"><h4>Inspect another recorded operation</h4><p>Every indexed step/request is included. Each selection loads its own record.</p>{links.filter(e=>e.kind==='step'||e.kind==='request').map(e=><button key={e.index} onClick={()=>onEvent(e.index)}>{e.kind==='request'?`Request: ${e.step?.event??'coverage record'}`:`Step ${e.step?.sequence??'?'}: ${e.step?.phase??'unknown'}`}</button>)}</div>}
    <details><summary>Related Python implementation</summary><CodeLinks stage={stage} tool={toolName}/></details>
    {currentError!=null&&<details className="evidence-error" open><summary>Recorded error</summary><Content value={currentError}/></details>}
   </article>
  </div>
  <footer><b>Where these records come from</b><span>Motoro agent_runs: initial input, configuration, output · run_steps: tool/processing records · Memstara request ledger: verified request receipts. Pipeline / Replicate attribution comes from the execution archive.</span><span>Full Python call tracing is unavailable. Open the complete records below for fields not separately interpreted here.</span></footer>
 </section>;
}
