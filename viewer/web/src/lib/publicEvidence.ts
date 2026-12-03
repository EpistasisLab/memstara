// To trace how this module is used, follow its import in evidenceCsv.ts and hypothesisSummary.ts.
/** User-facing projection only. Developer records and stored evidence stay intact. */
const diagnostic = /similarity|cosine|selection_search|selected_feature_mappings/i;
export function publicEvidence<T>(value:T):T {
 if(Array.isArray(value)) return value.map(publicEvidence) as T;
 if(value!==null && typeof value==='object') {
  const record=value as Record<string,unknown>;
  if(record.kind==='matcher'||String(record.server??'').toLowerCase().includes('matcher')||['match','match_many','match_features','match_concepts','match_concept'].includes(String(record.tool??'').split('.').pop()??''))
   value=Object.fromEntries(Object.entries(record).filter(([k])=>!['arguments','result','input','output'].includes(k))) as T;
  return Object.fromEntries(Object.entries(value as Record<string,unknown>).filter(([k])=>!diagnostic.test(k)).map(([k,v])=>[k,publicEvidence(v)])) as T;
 }
 if(typeof value==='string') {
  if(/^[\s]*[\[{]/.test(value)) {
   try {const parsed=JSON.parse(value);if(parsed && typeof parsed==='object')return JSON.stringify(publicEvidence(parsed)) as T;}catch{/* Plain saved text. */}
  }
  return value.split('\n').filter(line=>!diagnostic.test(line)).join('\n') as T;
 }
 return value;
}
