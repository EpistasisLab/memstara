// To trace how this module is used, follow its import in GenerationReviewPage.tsx.
// For concrete inputs and expected outcomes, see ../../tests/developer-mappings.fixture.tsx.
import type {SelectedMapping} from '../types';
import type {Audit} from '../components/HypothesisGenerationAudit';
export default function ConceptFeatureMappings({audit}:{audit:Audit}) {
 const mappings=audit.selection_search?.mappings ?? [];
 const missing=audit.predictor_evidence.filter(m=>m.column && !mappings.some(r=>r.column===m.column));
 const rows:Partial<SelectedMapping>[]=[...mappings,...missing.map(m=>({column:m.column,concept:m.concept}))];
 const shown=(value:unknown)=>typeof value==='string'&&value.trim()?value:'Not recorded';
 return <section className="space-y-2 rounded border border-paper-line p-3" aria-label="Developer concept-feature mappings">
  <h3 className="font-semibold">Concept–Feature Similarity · developer diagnostics</h3>
  <p>Pipeline {audit.pipeline_number ?? 'Not recorded'} · Replicate {audit.replicate_number ?? 'Not recorded'} · Result {audit.result_id} · {audit.run_tag}</p>
  <p>One row per recorded concept–feature connection. Multiple connections to the same feature remain separate. Cosine similarity compares the matcher query and CSV feature representation, not predictive accuracy or clinical validity. Below 0.8 is a warning only.</p>
  <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr>{['Question concept','Matcher query','Selected CSV feature','Embedded feature text','Cosine similarity','Configured embedding model / revision','Selection reason','Retrieval ID'].map(h=><th className="p-2" key={h}>{h}</th>)}</tr></thead><tbody>{rows.map((row,i)=>{
   const score='similarity_score' in row?row.similarity_score:undefined;
   const comparison=row.similarity_comparison;
   const valid=typeof score==='number' && Number.isFinite(score) && score>=-1 && score<=1;
   return <tr key={i} className="border-t border-paper-line"><td className="p-2">{shown(row.concept)}</td><td className="p-2">{shown('matcher_query' in row?row.matcher_query:null)}</td><td className="p-2 break-all">{shown(row.column)}</td><td className="p-2">{shown(comparison?.feature_representation)}</td><td className="p-2">{valid?`${score.toFixed(4)}${score<0.8?' · Below 0.8':''}`:'Not recorded'}</td><td className="p-2">{shown(comparison?.configured_embedding_model)} / {shown(comparison?.configured_embedding_revision)}</td><td className="p-2">{shown('rationale' in row?row.rationale:null)}</td><td className="p-2">{shown('retrieval_id' in row?row.retrieval_id:null)}</td></tr>;
  })}</tbody></table></div>
  {!rows.length && <p>No recorded mappings are available. Missing evidence is not a zero score or a pass.</p>}
 </section>;
}
