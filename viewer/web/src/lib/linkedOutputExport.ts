// For concrete inputs and expected outcomes, see ../../tests/linked-output-export.test.mjs.
// Local dependencies used here include mlInputCsv.ts and evidenceCsv.ts.
import {mlInputCsv} from './mlInputCsv.ts';
import {publicEvidence} from './publicEvidence.ts';
import {hypothesisSummaryRows,hypothesisSummaryCsv} from './hypothesisSummary.ts';
import {evidenceCollectionToCsv} from './evidenceCsv.ts';

type JsonRecord=Record<string,unknown>;
export type LinkedDocument=JsonRecord & {output_id:string;run_tag:string;text:string;result_uids:string[]};
export type LinkedResult=JsonRecord & {result_uid:string;run_tag:string;result_id:number;
 interpretation_output_ids:string[];explanation_output_ids:string[]};
export type LinkedExport={schema_version:'linked_agent_outputs_v1';generated_at:string;requested_run_tags:string[];
 run_tags:string[];results:LinkedResult[];interpretations:LinkedDocument[];explanations:LinkedDocument[];
 executions:JsonRecord[];warnings:JsonRecord[];
 generation_audits?: (JsonRecord & {audit_id:string;run_tag:string;result_id:number})[]};

export function validateLinkedExport(value:LinkedExport):void {
 if(value.schema_version!=='linked_agent_outputs_v1'||!Array.isArray(value.results)||
    !Array.isArray(value.interpretations)||!Array.isArray(value.explanations)||!Array.isArray(value.run_tags)||
    !Array.isArray(value.requested_run_tags)||!Array.isArray(value.executions)||!Array.isArray(value.warnings))
  throw Error('Linked output export is incomplete. No substitute file was downloaded.');
 const results=new Map(value.results.map(r=>[r.result_uid,r]));
 if(results.size!==value.results.length)throw Error('Export contains duplicate result identities.');
 if(value.generation_audits?.length){
  const audits=new Map(value.generation_audits.map(a=>[a.audit_id,a]));
  if(audits.size!==value.generation_audits.length)throw Error('Export contains duplicate generation audit identities.');
  for(const row of value.results){
   const audit=audits.get(String(row.generation_audit_id));
   if(!audit||audit.run_tag!==row.run_tag||audit.result_id!==row.result_id)
    throw Error('A generation audit does not match its original result and execution.');
  }
  for(const audit of audits.values())if(!value.results.some(r=>r.generation_audit_id===audit.audit_id&&r.run_tag===audit.run_tag&&r.result_id===audit.result_id))
   throw Error('A generation audit references a result outside this export.');
 }
 for(const [key,foreign]of [['interpretations','interpretation_output_ids'],['explanations','explanation_output_ids']] as const){
  const documents=new Map(value[key].map(d=>[d.output_id,d]));
  if(documents.size!==value[key].length)throw Error('Export contains duplicate output identities.');
  for(const document of documents.values())if(typeof document.text!=='string'||!Array.isArray(document.result_uids))
   throw Error('An output document is invalid.');
  for(const row of value.results){
   if(!Array.isArray(row[foreign]))throw Error('Result output references are missing.');
   for(const id of row[foreign]){
    const document=documents.get(id);
    if(!document||document.run_tag!==row.run_tag||!document.result_uids.includes(row.result_uid))
     throw Error('An output reference does not match its original result and execution.');
   }
  }
  for(const document of documents.values()){
   if(typeof document.text!=='string'||!Array.isArray(document.result_uids))throw Error('An output document is invalid.');
   for(const id of document.result_uids){
    const row=results.get(id);
    if(!row||row.run_tag!==document.run_tag||!row[foreign].includes(document.output_id))
     throw Error('An output document references a result outside this export.');
   }
  }
 }
}

export async function readLinkedExport(tags:string[],includeEvidence=false,signal?:AbortSignal):Promise<LinkedExport>{
 const selected=[...new Set(tags.filter(Boolean))];
 if(!selected.length)throw Error('Choose a recorded execution first.');
 const query=new URLSearchParams({run_tags:selected.join(','),include_evidence:String(includeEvidence)});
 const response=await fetch(`/api/experiments/linked-export?${query}`,{signal:signal??AbortSignal.timeout(60000)});
 let body;
 try{body=await response.json();}
 catch(error){
  if(error instanceof Error&&(error.name==='TimeoutError'||error.name==='AbortError'))throw Error('The export request timed out before all data arrived. Saved results are unchanged. Retry or export fewer executions.');
  throw Error(response.status===401?'Your browser login expired. Reload the page and sign in again.':
  `The export server returned an unreadable response (HTTP ${response.status}). Saved results are unchanged; refresh and retry.`);}
 if(!response.ok)throw Error(typeof body.detail==='string'?body.detail:'Linked evidence could not be exported.');
 validateLinkedExport(body);
 if(selected.some(t=>!body.requested_run_tags.includes(t)))throw Error('Export execution scope did not match the request.');
 return body;
}

export function linkedResultsCsv(bundle:LinkedExport):string {
 bundle=publicEvidence(bundle);
 validateLinkedExport(bundle);
 return hypothesisSummaryCsv(hypothesisSummaryRows(bundle.results));
}

export function linkedCompleteCsv(bundle:LinkedExport):string {
 bundle=publicEvidence(bundle);
 validateLinkedExport(bundle);
 if(!bundle.executions.length)throw Error('Complete evidence was not requested.');
 return evidenceCollectionToCsv(bundle.executions);
}

export function linkedExportFiles(bundle:LinkedExport):Record<string,string>{
 return Object.fromEntries(linkedExportEntries(bundle));
}

/** Encode one file at a time instead of keeping every JSON/CSV string alive. */
export function* linkedExportEntries(bundle:LinkedExport):Generator<[string,string]>{
 bundle=publicEvidence(bundle);
 validateLinkedExport(bundle);
 const json=(v:unknown)=>JSON.stringify(v,null,2)+'\n';
 const unresolved=bundle.explanations.filter(d=>!d.result_uids.length).length;
 yield ['results.csv',linkedResultsCsv(bundle)];
 yield ['ml_input_features.csv',mlInputCsv(bundle.results)];
 yield ['results.json',json(bundle.results)];
 yield ['interpretations.json',json(bundle.interpretations)];
 yield ['explanations.json',json(bundle.explanations)];
 yield ['generation_audits.json',json(bundle.generation_audits??[])];
 if(bundle.executions.length){
  yield ['complete_evidence.csv',linkedCompleteCsv(bundle)];
  yield ['complete_evidence.json',json(bundle.executions)];
 }
 yield ['manifest.json',json({schema_version:bundle.schema_version,generated_at:bundle.generated_at,
   requested_run_tags:bundle.requested_run_tags,run_tags:bundle.run_tags,
   counts:{results:bundle.results.length,interpretations:bundle.interpretations.length,explanations:bundle.explanations.length,unlinked_explanations:unresolved,generation_audits:bundle.generation_audits?.length??0},
   relationships:{ml_input_file:'ml_input_features.csv',ml_input_key:'result_uid',result_key:'result_uid',output_key:'output_id',interpretation_foreign_keys:'interpretation_output_ids',explanation_foreign_keys:'explanation_output_ids',generation_foreign_key:'generation_audit_id',generation_file:'generation_audits.json',generation_key:'audit_id'},
   warnings:bundle.warnings})];
 yield ['README.txt',`Linked experiment results and agent outputs\n\nSchema: ${bundle.schema_version}\nExported: ${bundle.generated_at}\n\n`+
   'ml_input_features.csv lists saved raw ML columns and transformed estimator features per fit; missing historical records are Not recorded, never inferred from proposed predictors. No patient values are included.\n'+
   'Each results.csv row is an evaluation replicate. result_uid identifies its saved result across those rows.\n'+
   'interpretation_output_ids and explanation_output_ids are JSON arrays of foreign keys, not document text.\n'+
   'Resolve each ID against output_id in interpretations.json or explanations.json. The output result_uids list provides the reverse relationship.\n'+
   'Resolve generation_audit_id against audit_id in generation_audits.json for recorded inputs, tool actions and declared predictor rationales. Missing historical evidence is explicit; no internal reasoning or semantic validation is claimed.\n'+
   'Outputs attach to saved results, not automatically to one fitted model or split. Multiple evaluation rows may share the same result and output IDs.\n'+
   'All IDs include the original execution identity; output IDs also identify the saved content revision. Unchanged documents keep the same IDs on later downloads.\n'+
   'User-facing exports omit developer diagnostics; original evidence remains stored. No new agent call or summary was generated.\n'+
   'Missing text has an empty ID list and a not_recorded/partial status. See interpretation_pending for recorded empty or failed branches.\n'+
   'An Explanation may link to several results through recorded result/task IDs. A legacy per-loop output links automatically only when exactly one result exists in that same execution and loop.\n'+
   'Ambiguous or unmatched Explanations remain in explanations.json with no result_uids and a manifest warning. No relationship is guessed from a neighbouring execution.\n'+
   'results.json includes result-level metadata. Complete evidence files include registered configuration, agent, cost and artifact metadata for every continued execution. Registry gaps are explicit in manifest warnings.\n'+
   'This is a read-time snapshot of saved records. Running experiments may have outputs that are not yet recorded. CSV cells use standard quoting; spreadsheet-formula-like strings are escaped. Use JSON for exact text analysis.\n'];
}

// Standard ZIP store entries; the download worker keeps all CPU work off the UI.
const crcTable=Uint32Array.from({length:256},(_,value)=>{
 let crc=value;for(let bit=0;bit<8;bit++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);return crc>>>0;
});
export function crc32(data:Uint8Array):number{
 let crc=0xffffffff;
 for(const byte of data)crc=(crc>>>8)^crcTable[(crc^byte)&255];
 return (crc^0xffffffff)>>>0;
}
function zipChunks(files:Iterable<readonly [string,string]>,onFile?:(name:string)=>void):Uint8Array<ArrayBuffer>[]{
 const encoder=new TextEncoder(),local:Uint8Array<ArrayBuffer>[]=[],central:Uint8Array<ArrayBuffer>[]=[];
 let offset=0,centralSize=0,count=0;
 for(const [name,content]of files){
  if(++count>65535)throw Error('ZIP contains too many files.');
  onFile?.(name);
  if(name.includes('..')||name.startsWith('/')||name.includes('\\'))throw Error('Invalid export filename.');
  const filename=encoder.encode(name),data=encoder.encode(content),checksum=crc32(data);
  if(filename.length>65535||data.length>0xffffffff||offset>0xffffffff)throw Error('Export exceeds ZIP32 limits.');
  const header=new Uint8Array(30+filename.length),h=new DataView(header.buffer);
  h.setUint32(0,0x04034b50,true);h.setUint16(4,20,true);h.setUint16(6,0x800,true);h.setUint16(12,33,true);
  h.setUint32(14,checksum,true);h.setUint32(18,data.length,true);h.setUint32(22,data.length,true);h.setUint16(26,filename.length,true);header.set(filename,30);
  const directory=new Uint8Array(46+filename.length),d=new DataView(directory.buffer);
  d.setUint32(0,0x02014b50,true);d.setUint16(4,20,true);d.setUint16(6,20,true);d.setUint16(8,0x800,true);d.setUint16(14,33,true);
  d.setUint32(16,checksum,true);d.setUint32(20,data.length,true);d.setUint32(24,data.length,true);d.setUint16(28,filename.length,true);d.setUint32(42,offset,true);directory.set(filename,46);
  local.push(header,data);central.push(directory);offset+=header.length+data.length;centralSize+=directory.length;
 }
 if(offset+centralSize+22>0xffffffff)throw Error('Export exceeds ZIP32 limits.');
 const end=new Uint8Array(22),e=new DataView(end.buffer);
 e.setUint32(0,0x06054b50,true);e.setUint16(8,count,true);e.setUint16(10,count,true);e.setUint32(12,centralSize,true);e.setUint32(16,offset,true);
 return [...local,...central,end];
}
export function zipFiles(files:Record<string,string>):Uint8Array<ArrayBuffer>{
 const chunks=zipChunks(Object.entries(files));
 const output=new Uint8Array(chunks.reduce((size,chunk)=>size+chunk.length,0));let position=0;
 for(const chunk of chunks){output.set(chunk,position);position+=chunk.length;}
 return output;
}
export function zipBlob(files:Iterable<readonly [string,string]>,onFile?:(name:string)=>void):Blob{
 return new Blob(zipChunks(files,onFile),{type:'application/zip'});
}
