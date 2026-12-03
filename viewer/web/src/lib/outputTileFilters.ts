// To trace how this module is used, follow its import in ../store/outputNavigation.ts and
// ../panels/ExecutionOutputsPanel.tsx.
// For concrete inputs and expected outcomes, see ../../tests/low-similarity.test.mjs and
// ../../tests/output-tile-filters.test.mjs.
import {hypothesisSummaryRows} from './hypothesisSummary.ts';
import {similarityReview, type SimilarityFilter} from './lowSimilarity.ts';
import type {Snapshot} from '../types.ts';
import type {ExecutionTile} from './executionTiles.ts';
import {tileSkillConfiguration, tileSkillStages} from './tileSkills.ts';
import {skillLabel} from './displayText.ts';

export type TestThresholdMetric = 'recall' | 'precision' | 'f1';
export type TileSort = 'schedule' | 'auroc_desc' | 'auroc_asc' | 'ba_desc' | 'ba_asc' | 'ap_desc' | 'ap_asc' | `${TestThresholdMetric}_desc` | `${TestThresholdMetric}_asc`;
export type TileFilters = {skill: string; sort: TileSort; similarity?: SimilarityFilter};
export const DEFAULT_TILE_FILTERS: TileFilters = {skill: '', sort: 'schedule', similarity: 'all'};
export const UNRECORDED_SKILL = '__unrecorded__';
export type TileFilterMetadata = {skills: string[]; auroc: number | null; ba?: number | null; averagePrecision?: number | null; recall?: number | null; precision?: number | null; f1?: number | null};

export function resultTestBa(result: unknown): number | null {
  const values = hypothesisSummaryRows([result]).map(row => row.balancedAccuracy);
  return values.length && values.every(value => value !== null)
    ? (values as number[]).reduce((sum, value) => sum + value, 0) / values.length : null;
}

/** Read the primary model's saved Test AP, including legacy Test AP; never trapezoidal area or validation scores. */
export function resultTestAveragePrecision(result: unknown): number | null {
  const values = hypothesisSummaryRows([result]).map(row => row.averagePrecision);
  return values.length && values.every(value => value !== null && value >= 0 && value <= 1)
    ? (values as number[]).reduce((sum, value) => sum + value, 0) / values.length : null;
}

/** Use recorded Test threshold metrics; do not substitute training or validation scores. */
export function resultTestThresholdMetric(result: unknown, metric: TestThresholdMetric): number | null {
  const values = hypothesisSummaryRows([result]).map(row => row[metric === 'recall' ? 'sensitivity' : metric]);
  return values.length && values.every(value => value !== null && value >= 0 && value <= 1)
    ? (values as number[]).reduce((sum, value) => sum + value, 0) / values.length : null;
}

export function tileScoreMetric(sort: TileSort) {
  if (sort.startsWith('recall_')) return 'recall';
  if (sort.startsWith('precision_')) return 'precision';
  if (sort.startsWith('f1_')) return 'f1';
  if (sort.startsWith('ap_')) return 'ap';
  return sort.startsWith('ba_') ? 'ba' : 'auroc';
}

/** Read frozen execution choices and result evidence, never the current library. */
export function outputTileFilterIndex(snapshot: Snapshot, tiles: ExecutionTile[]) {
  const titles = new Map<string, string>();
  for (const config of [...Object.values(snapshot.skill_configurations ?? {}), snapshot.run_configuration]) {
    for (const skill of config?.combination_plan?.skills?.hypothesis ?? []) {
      if (!titles.has(skill.id)) titles.set(skill.id, skillLabel(skill.id, skill.title));
    }
    for (const id of config?.books?.hypothesis ?? []) if (!titles.has(id)) titles.set(id, skillLabel(id));
  }
  const metadata = new Map<number, TileFilterMetadata>();
  let unknown = false;
  for (const tile of tiles) {
    const ids = new Set<string>();
    const sources = tile.results.length ? tile.results.map(result => ({tag: result.run_tag ?? snapshot.run_tag, result}))
      : [...new Set([...tile.explanations.map(output => output.run_tag ?? snapshot.run_tag),
        ...(tile.usage?.run_tags ?? []), tile.record_run_tag])].map(tag => ({tag, result: undefined}));
    for (const {tag, result} of sources) {
      const recorded = result?.evaluation?.skills?.hypothesis;
      const chosen = tileSkillStages(tileSkillConfiguration(snapshot, tag), tile.loop, result ? [result] : [])[0].selected;
      for (const id of recorded?.length ? recorded : chosen ? [chosen.id] : []) {
        ids.add(id);
        if (!titles.has(id)) titles.set(id, skillLabel(id, chosen?.id === id ? chosen.title : undefined));
      }
    }
    if (!ids.size) unknown = true;
    const scores = tile.results.map(result => result.auc).filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
    const baValues = tile.results.map(resultTestBa);
    const ba = baValues.length && baValues.every(value => value !== null)
      ? (baValues as number[]).reduce((sum, value) => sum + value, 0) / baValues.length : null;
    const prValues = tile.results.map(resultTestAveragePrecision);
    const averagePrecision = prValues.length && prValues.every(value => value !== null)
      ? (prValues as number[]).reduce((sum, value) => sum + value, 0) / prValues.length : null;
    const thresholdMetrics = Object.fromEntries((['recall', 'precision', 'f1'] as const).map(metric => {
      const values = tile.results.map(result => resultTestThresholdMetric(result, metric));
      return [metric, values.length && values.every(value => value !== null)
        ? (values as number[]).reduce((sum, value) => sum + value, 0) / values.length : null];
    }));
    metadata.set(tile.loop, {...thresholdMetrics, ba, averagePrecision, skills: [...ids], auroc: scores.length ? scores.reduce((sum, value) => sum + value, 0) / scores.length : null});
  }
  const options = [...titles].map(([id, title]) => ({id, title})).sort((a, b) => a.title.localeCompare(b.title) || a.id.localeCompare(b.id));
  if (unknown) options.push({id: UNRECORDED_SKILL, title: 'Skill not recorded'});
  return {metadata, options};
}

/** Filter and rank the full list before pagination. Original records stay untouched. */
export function filterOutputTiles(tiles: ExecutionTile[], metadata: Map<number, TileFilterMetadata>, filters: TileFilters) {
  const selected = tiles.filter(tile => {
    if (filters.similarity && filters.similarity !== 'all' && similarityReview(tile.results).status !== filters.similarity) return false;
    if (!filters.skill) return true;
    const skills = metadata.get(tile.loop)?.skills ?? [];
    return filters.skill === UNRECORDED_SKILL ? !skills.length : skills.includes(filters.skill);
  });
  if (filters.sort === 'schedule') return selected;
  const direction = filters.sort.endsWith('_desc') ? -1 : 1;
  const selectedMetric = tileScoreMetric(filters.sort);
  const metric = selectedMetric === 'ap' ? 'averagePrecision' : selectedMetric;
  return selected.map((tile, index) => ({tile, index})).sort((a, b) => {
    const left = metadata.get(a.tile.loop)?.[metric] ?? null, right = metadata.get(b.tile.loop)?.[metric] ?? null;
    if (left === null || right === null) return left === right ? a.index - b.index : left === null ? 1 : -1;
    return (left - right) * direction || a.index - b.index;
  }).map(item => item.tile);
}
