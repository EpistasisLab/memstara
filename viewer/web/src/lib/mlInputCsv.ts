// To trace how this module is used, follow its import in linkedOutputExport.ts.
/** Only recorded ML inputs; requested/data-subset columns are not proof of fitting. */
export function mlInputCsv(results:Record<string,unknown>[]):string {
 const rows:unknown[][]=[['result_uid','Run Tag','Result ID','Analysis Task ID','Pipeline Number','Pipeline Replicate','Model Fit within Result','Model','Input Stage','Input Position','CSV Column','Model Input Feature','Evidence Status','Evidence Source']];
 const obj=(x:unknown):Record<string,unknown>=>x && typeof x==='object'?x as Record<string,unknown>:{};
 for(const r of results){
  const m=obj(r.evaluation),e=obj(m.evaluation),fits=Array.isArray(e.replicates)&&e.replicates.length?e.replicates:[null];
  fits.forEach((fit,i)=>{
   const input=obj(obj(fit).ml_input),prefix=[r.result_uid,r.run_tag,r.result_id,r.task_id,r.pipeline_number,r.replicate_number,fit?i+1:null,m.model??r.model];
   const raw=Array.isArray(input.raw_columns)?input.raw_columns:m.features;
   const source=Array.isArray(input.raw_columns)?'evaluation.evaluation.replicates[].ml_input.raw_columns':'evaluation.features (recorded ML input columns)';
   if(Array.isArray(raw)&&raw.length)raw.forEach((name,p)=>rows.push([...prefix,'raw',p+1,name,null,'recorded',source]));
   else rows.push([...prefix,'raw',null,null,null,'Not recorded',null]);
   const transformed=input.transformed_features;
   if(Array.isArray(transformed)&&transformed.length)transformed.forEach((name,p)=>rows.push([...prefix,'transformed',p+1,null,name,'recorded','evaluation.evaluation.replicates[].ml_input.transformed_features']));
   else rows.push([...prefix,'transformed',null,null,null,'Not recorded',null]);
  });
 }
 const quote=(x:unknown)=>{let s=x==null?'':String(x);if(/^[\t\r ]*[=+\-@]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
 return '\uFEFF'+rows.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n';
}
