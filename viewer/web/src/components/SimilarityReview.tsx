// To trace how this module is used, follow its import in SimilarityModal.tsx.
import {AlertTriangle, CheckCircle2, CircleHelp} from 'lucide-react';
import type {Result} from '../types';
import {similarityReview} from '../lib/lowSimilarity';
export function SimilarityBadge({results}: {results: Result[]}) {
  const review = similarityReview(results);
  const Icon = review.status === 'low' ? AlertTriangle : review.status === 'clear' ? CheckCircle2 : CircleHelp;
  const minimum = review.mappings.length ? Math.min(...review.mappings.map(m => m.similarity_score)) : null;
  const title = review.status === 'low' ? `Low similarity · ${review.count} feature${review.count === 1 ? '' : 's'}` : review.status === 'clear' ? 'No low similarity' : 'Score unavailable';
  const detail = minimum === null ? 'No verified mapping scores' : `Lowest similarity: ${minimum.toFixed(4)}`;
  return <span className="similarity-badge" data-status={review.status} title={`${title}. ${detail}. A warning is shown only when a selected feature has cosine similarity below 0.8. Review indicator only, not a measure of clinical validity. Open this replicate for individual feature mappings.`}>
    <Icon size={16} aria-hidden="true" className="similarity-state-icon"/>
    <span className="similarity-badge-copy"><span className="similarity-badge-title">{title}</span><span className="similarity-badge-detail">{detail}</span>
    {review.unknown && minimum !== null && <span className="similarity-badge-detail">Some selected features have no verified score</span>}</span>
  </span>;
}
export function SimilarityDetails({results}: {results: Result[]}) {
  const review = similarityReview(results);
  return <>
    <p>Review warning only: recorded cosine similarity below 0.8. This does not stop execution or establish clinical validity. Scores describe the matcher query–CSV feature connection.</p>
    {review.unknown && <p>Some selected features have no verified score. They are not classified as “No low similarity”.</p>}
    <div style={{overflowX:'auto'}}><table><thead><tr>{['Result / Task / Question', 'Question concept', 'Matcher query', 'Selected CSV feature', 'Cosine similarity', 'Rank', 'Selection reason', 'Retrieval ID'].map(t=><th key={t}>{t}</th>)}</tr></thead>
    <tbody>{review.mappings.map((m,i)=><tr key={i} data-low={m.similarity_score < 0.8}><td>{m.result_id} / {m.task_id} / {m.question_id ?? 'Unavailable'}</td><td>{m.concept}</td><td>{m.matcher_query}</td><td>{m.column}</td><td>{m.similarity_score.toFixed(4)}{m.similarity_score < 0.8 ? ' · Low' : ''}</td><td>{m.rank}</td><td>{m.rationale}</td><td>{m.retrieval_id}</td></tr>)}</tbody></table></div>
    {!review.mappings.length && <p>No verified selected-feature scores are available for this replicate.</p>}
  </>;
}

export default function SimilarityReview({results}: {results: Result[]}) {
  return <details className="output-data-details similarity-review"><summary><SimilarityBadge results={results}/> · Selected feature mappings</summary><SimilarityDetails results={results}/></details>;
}
