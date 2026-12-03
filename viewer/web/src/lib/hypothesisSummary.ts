// To trace how this module is used, follow its import in outputTileFilters.ts and
// linkedOutputExport.ts.
// For concrete inputs and expected outcomes, see ../../tests/model-label.test.mjs and
// ../../tests/hypothesis-summary.test.mjs.
import {publicEvidence} from './publicEvidence.ts';
import {similarityExport} from './lowSimilarity.ts';
import type {Result} from '../types.ts';
type UnknownRecord = Record<string, unknown>;

export interface HypothesisSummaryRow {
  runTag: string;
  pipeline: string;
  hypothesisSkill: string;
  scheduledReplicate: number | null;
  evaluationReplicate: number;
  resultId: number | null;
  taskId: number | null;
  trial: number | null;
  subjects: number | null;
  nTrain: number | null;
  nTest: number | null;
  seed: number | null;
  model: string;
  auroc: number | null;
  balancedAccuracy: number | null;
  prAuc: number | null;
  averagePrecision: number | null;
  f1: number | null;
  threshold: number | null;
  sensitivity: number | null;
  specificity: number | null;
  precision: number | null;
  trueNegative: number | null;
  falsePositive: number | null;
  falseNegative: number | null;
  truePositive: number | null;
  hypothesis: string;
  resultUid: string;
  pipelineNumber: number | null;
  replicateNumber: number | null;
  interpretationOutputIds: string[];
  explanationOutputIds: string[];
  interpretationStatus: string;
  explanationStatus: string;
  generationAuditId: string;
  hasLowSimilarity?: number | null; similarityStatus?: string; lowSimilarityCount?: number; minimumSimilarity?: number | null;
  similarity?: ReturnType<typeof similarityExport>;
}

export type HypothesisSortColumn = 'hypothesisSkill' | 'pipeline' | 'seed' | 'model' | 'auroc' | 'balancedAccuracy'
  | 'hasLowSimilarity' | 'similarityStatus' | 'lowSimilarityCount' | 'minimumSimilarity'
  | 'trueNegative' | 'falsePositive' | 'falseNegative' | 'truePositive';
export type HypothesisTableSort = {column: HypothesisSortColumn; direction: 'ascending' | 'descending'};
const tableCollator = new Intl.Collator('en', {numeric: true, sensitivity: 'base'});

/** Sort display rows only. Missing measurements stay last in either direction. */
export function sortHypothesisSummaryRows(rows: readonly HypothesisSummaryRow[], sort: HypothesisTableSort | null) {
  if (!sort) return [...rows];
  const missing = (value: string | number | null | undefined) => value == null
    || (typeof value === 'number' ? !Number.isFinite(value) : !value.trim() || value === 'Not recorded');
  const direction = sort.direction === 'ascending' ? 1 : -1;
  return rows.map((row, index) => ({row, index})).sort((a, b) => {
    const left = a.row[sort.column], right = b.row[sort.column];
    const leftMissing = missing(left), rightMissing = missing(right);
    if (leftMissing !== rightMissing) return leftMissing ? 1 : -1;
    if (leftMissing) return a.index - b.index;
    const order = typeof left === 'number' && typeof right === 'number'
      ? left - right : tableCollator.compare(String(left), String(right));
    return direction * order || a.index - b.index;
  }).map(({row}) => row);
}

const object = (value: unknown): UnknownRecord => value && typeof value === 'object' && !Array.isArray(value) ? value as UnknownRecord : {};
const number = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null;
const text = (value: unknown): string => typeof value === 'string' ? value : '';

/** Use measured fit metadata only; agent-written labels are not model evidence. */
function modelLabel(measured: UnknownRecord, replicate: UnknownRecord, threshold: number | null): string {
  const name = text(measured.model) || 'Model not recorded';
  const parameters = object(replicate.parameters);
  const preferred = ['penalty', 'solver', 'C', 'class_weight', 'n_estimators', 'max_depth', 'learning_rate'];
  const keys = [...preferred.filter(key => key in parameters),
    ...Object.keys(parameters).filter(key => !preferred.includes(key)).sort()];
  const parts = keys.map(key => `${key}=${JSON.stringify(parameters[key])}`);
  if (!keys.length) parts.push('parameters not recorded');
  if (threshold !== null) parts.push(`threshold=${threshold}`);
  return `${name} (${parts.join('; ')})`;
}

export function hypothesisSummaryRows(results: readonly unknown[]): HypothesisSummaryRow[] {
  const rows = results.flatMap(raw => {
    const result = object(raw), measured = object(result.evaluation), evaluation = object(measured.evaluation);
    const skills = object(measured.skills), hypotheses = Array.isArray(skills.hypothesis) ? skills.hypothesis : [];
    const hypothesisSkill = hypotheses.map(text).filter(Boolean).join(', ') || text(result.hypothesis_id) || 'Not recorded';
    const recorded = Array.isArray(evaluation.replicates) ? evaluation.replicates : [];
    const replicates = recorded.length ? recorded : [{auc: result.auc, seed: measured.seed, n_train: measured.n_train, n_test: measured.n_test}];
    const similarity = similarityExport(result as unknown as Result);
    return replicates.map((rawReplicate, index) => {
      const replicate = object(rawReplicate), performance = object(object(replicate.performance).test);
      const metrics = object(performance.metrics), matrix = object(performance.confusion_matrix), point = object(replicate.operating_point);
      const nTrain = number(replicate.n_train), nTest = number(replicate.n_test);
      const threshold = number(performance.threshold) ?? number(point.probability_cutoff);
      const counts = [number(matrix.tn) ?? number(point.true_negative), number(matrix.fp) ?? number(point.false_positive),
        number(matrix.fn) ?? number(point.false_negative), number(matrix.tp) ?? number(point.true_positive)];
      const validCounts = counts.every(v => v !== null && Number.isInteger(v) && v >= 0);
      const [tn, fp, fn, tp] = counts as number[];
      const balancedAccuracy = validCounts && tp + fn > 0 && tn + fp > 0
        ? (tp / (tp + fn) + tn / (tn + fp)) / 2 : null;
      return {
        balancedAccuracy,
        prAuc: number(metrics.pr_auc),
        runTag: text(result.run_tag), pipeline: text(result.pipeline_name) || text(result.run_tag) || 'Analysis',
        hypothesisSkill, scheduledReplicate: number(result.iteration), evaluationReplicate: index + 1,
        resultId: number(result.result_id), taskId: number(result.task_id), trial: number(result.trial),
        subjects: nTrain !== null && nTest !== null ? nTrain + nTest : null, nTrain, nTest,
        seed: number(replicate.seed) ?? number(measured.seed), model: modelLabel(measured, replicate, threshold),
        auroc: number(metrics.auroc) ?? number(replicate.auc) ?? number(result.auc),
        averagePrecision: number(metrics.average_precision) ?? number(replicate.average_precision),
        f1: number(metrics.f1) ?? number(replicate.f1),
        threshold,
        sensitivity: number(metrics.sensitivity) ?? number(point.sensitivity),
        specificity: number(metrics.specificity) ?? number(point.specificity),
        precision: number(metrics.precision) ?? number(point.precision),
        trueNegative: number(matrix.tn) ?? number(point.true_negative),
        falsePositive: number(matrix.fp) ?? number(point.false_positive),
        falseNegative: number(matrix.fn) ?? number(point.false_negative),
        truePositive: number(matrix.tp) ?? number(point.true_positive),
        hypothesis: text(result.hypothesis),
        resultUid: text(result.result_uid), pipelineNumber: number(result.pipeline_number), replicateNumber: number(result.replicate_number),
        interpretationOutputIds: Array.isArray(result.interpretation_output_ids)?result.interpretation_output_ids.map(text).filter(Boolean):[],
        explanationOutputIds: Array.isArray(result.explanation_output_ids)?result.explanation_output_ids.map(text).filter(Boolean):[],
        interpretationStatus: text(result.interpretation_status)||'not_loaded', explanationStatus: text(result.explanation_status)||'not_loaded',
        generationAuditId: text(result.generation_audit_id),
        hasLowSimilarity: similarity.has_low_similarity, similarity, similarityStatus: similarity.similarity_status,
        lowSimilarityCount: similarity.low_similarity_feature_count, minimumSimilarity: similarity.minimum_selected_similarity,
      };
    });
  });
  return rows.sort((left,right)=>left.hypothesisSkill.localeCompare(right.hypothesisSkill)
    || left.pipeline.localeCompare(right.pipeline)
    || (left.scheduledReplicate??Number.MAX_SAFE_INTEGER)-(right.scheduledReplicate??Number.MAX_SAFE_INTEGER)
    || left.evaluationReplicate-right.evaluationReplicate);
}

function quote(value: unknown): string {
  let rendered = value === null || value === undefined ? '' : String(publicEvidence(value));
  if (/^[\t\r ]*[=+\-@]/.test(rendered)) rendered = `'${rendered}`;
  return `"${rendered.replaceAll('"', '""')}"`;
}

export function hypothesisSummaryCsv(rows: readonly HypothesisSummaryRow[]): string {
  const fields: [string, keyof HypothesisSummaryRow][] = [
    ['Hypothesis Skill','hypothesisSkill'],['Pipeline','pipeline'],['Run Tag','runTag'],['Execution Loop','scheduledReplicate'],
    ['Model Fit within Result','evaluationReplicate'],['Result ID','resultId'],['Analysis Task ID (internal)','taskId'],['Trial Index (internal, zero-based)','trial'],
    ['Subjects','subjects'],['N Train','nTrain'],['N Test','nTest'],['Seed','seed'],['Model','model'],['AUROC','auroc'],['Balanced Accuracy','balancedAccuracy'],
    ['Average Precision','averagePrecision'],['F1','f1'],['Threshold','threshold'],['Sensitivity','sensitivity'],
    ['Specificity','specificity'],['Precision','precision'],['TN','trueNegative'],['FP','falsePositive'],['FN','falseNegative'],
    ['TP','truePositive'],['Hypothesis','hypothesis'],
    ['result_uid','resultUid'],['Pipeline Number','pipelineNumber'],['Pipeline Replicate','replicateNumber'],
    ['interpretation_output_ids','interpretationOutputIds'],['explanation_output_ids','explanationOutputIds'],
    ['interpretation_status','interpretationStatus'],['explanation_status','explanationStatus'],
    ['generation_audit_id','generationAuditId'],
  ];
  const cell = (v: unknown) => quote(Array.isArray(v) ? JSON.stringify(v) : v);
  return '\uFEFF' + [fields.map(([label])=>quote(label)).join(','),
    ...rows.map(row=>fields.map(([,key])=>cell(row[key])).join(','))].join('\r\n') + '\r\n';
}
