// To trace how this module is used, follow its import in hypothesisSummary.ts and
// outputTileFilters.ts.
// For concrete inputs and expected outcomes, see ../../tests/low-similarity.test.mjs.
import type {Result, SelectedMapping} from '../types.ts';
export type SimilarityStatus = 'low' | 'clear' | 'unknown';
export type SimilarityFilter = 'all' | SimilarityStatus;
export const SIMILARITY_WARNING_THRESHOLD = 0.8;
/** Only receipt-verified final mappings count. Missing evidence is never a pass. */
export function similarityReview(results: Result[]) {
  const mappings: (SelectedMapping & {result_id: number; task_id: number | null; run_tag?: string; question_id?: number})[] = [];
  let unknown = !results.length;
  for (const result of results) {
    const columns = new Set((result.columns_used ?? []).filter(c => c !== result.y_column));
    const search = result.evaluation?.selection_search;
    const rows = search?.version === 'cosine_ranked_unique_combinations_v1' ? search.mappings ?? [] : [];
    const covered = new Set<string>();
    for (const row of rows) {
      if (!columns.has(row.column)) continue;
      if (!row.retrieval_id || !row.matcher_query || typeof row.similarity_score !== 'number' || !Number.isFinite(row.similarity_score) || row.similarity_score < -1 || row.similarity_score > 1) {unknown = true; continue;}
      covered.add(row.column);
      mappings.push({...row, result_id: result.result_id, task_id: result.task_id, run_tag: result.run_tag, question_id: search?.question_id});
    }
    if (!columns.size || [...columns].some(c => !covered.has(c))) unknown = true;
  }
  const low = mappings.filter(m => m.similarity_score < SIMILARITY_WARNING_THRESHOLD);
  const count = new Set(low.map(m => `${m.run_tag}:${m.result_id}:${m.column}`)).size;
  const status: SimilarityStatus = low.length ? 'low' : unknown ? 'unknown' : 'clear';
  return {status, mappings, low, count, unknown};
}

/** Export the same read-time classification as the tiles; original records stay unchanged. */
export function similarityExport(result: Result) {
  const r = similarityReview([result]);
  return {has_low_similarity:r.status === 'low' ? 1 : r.status === 'clear' ? 0 : null, similarity_status:r.status, similarity_warning_threshold:0.8,
    low_similarity_feature_count:r.count, similarity_scores_incomplete:r.unknown,
    minimum_selected_similarity:r.mappings.length?Math.min(...r.mappings.map(m=>m.similarity_score)):null,
    selected_feature_mappings:r.mappings.map(m=>({...m,below_threshold:m.similarity_score<0.8?1:0}))};
}
