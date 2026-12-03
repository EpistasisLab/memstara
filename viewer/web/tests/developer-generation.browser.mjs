// The browser locates "Study 8" and "Other study" while checking this interaction.
// Requests matching **/api/** are intercepted here; inspect the route handlers for the responses
// seen by the page.
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser = await launchResponsiveBrowser();
const artifact = new URL('../../../.private-tmp/developer-generation/', import.meta.url);
await mkdir(artifact, {recursive: true, mode: 0o700});
try {
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}, acceptDownloads: true});
  const errors = [], writes = [], auditRequests = [];
  let inFlight = 0, maximum = 0, fail = false;
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/api/**', async route => {
    if (route.request().method() !== 'GET') writes.push(route.request().method());
    const url = new URL(route.request().url());
    if (url.pathname === '/api/developer/execution') return route.fulfill({json: {run_tag: url.searchParams.get('run_tag'), calls: []}});
    if (url.pathname === '/api/developer/trends/catalog') return route.fulfill({json: {experiments: [
      {name: 'Study 8', run_tag: 'retry'}, {name: 'Other study', run_tag: 'other'}]}});
    if (url.pathname === '/api/developer/generation-results') {
      if (fail) return route.fulfill({status: 503, json: {detail: 'Synthetic index outage'}});
      const tag = url.searchParams.get('run_tag'), offset = Number(url.searchParams.get('offset'));
      const ids = tag === 'other' ? [99] : offset ? [21] : [1, 2, 3];
      return route.fulfill({json: {run_tag: tag, run_tags: tag === 'retry' ? ['old', 'retry'] : ['other'], total: tag === 'other' ? 1 : 21,
        offset, limit: 20, results: ids.map(id => ({result_id: id, task_id: id + 10, question_id: id + 20,
          run_tag: id === 1 ? 'old' : tag, pipeline_number: id, replicate_number: 2,
          perspective: `Question ${id}`, skill_titles: ['Psychiatric disorders']}))}});
    }
    if (url.pathname.endsWith('/generation-audit')) {
      auditRequests.push(url.search); maximum = Math.max(maximum, ++inFlight);
      await new Promise(resolve => setTimeout(resolve, 70)); inFlight--;
      const id = Number(url.pathname.split('/')[3]), tag = url.searchParams.get('run_tag');
      return route.fulfill({json: {schema_version: 'hypothesis_generation_audit_v1', audit_id: `gen-${tag}-${id}`, result_id: id,
        run_tag: tag, question_ids: [id + 20], task_id: id + 10, hypothesis: `Hypothesis ${id}`, condition: 'okf_based',
        status: 'recorded', missing: [], limitations: [], calls: [], boundary_review: {flags: [], status: 'no_recorded_violation_found'},
        predictor_evidence: [{column: 'marker', concept: 'Marker', source_id: 'doc', rationale: 'Recorded proxy rationale'}],
        concept_evidence_review: {version: 'concept_evidence_review_v1', status: 'reviewed', question_id: id + 20,
          reviewer_run_id: 'semantic-review-call', concepts: [{concept: 'Named drug member', status: 'not_supported',
            reason: 'The retrieved class statement does not identify an individual member.', evidence: []}]},
        submission_review: {version: 'nonblocking_evidence_v1', execution_effect: 'none',
          findings: [{code: 'proxy_mapping', column: 'marker', reason: 'Recorded approximate measurement.', status: 'review_needed'}],
          mappings: [{column: 'marker', declared_mapping_kind: 'proxy', evidence_quote: 'Exact recorded quote', quote_status: 'literal_match_only'}]},
        review: {version: 'generation_review_v1', reviewed_at: '2026-11-11T04:00:00Z', execution_effect: 'none', notice: 'Review annotations never block experiments.',
          counts: {confirmed_issue: 1, review_needed: 0, unable_to_verify: 0},
          findings: [{id: 'finding', status: 'confirmed_issue', reason: 'The submitted path ID was not returned.', column: null, source_id: 'doc',
            evidence: {submitted_path_id: 'invented'}, references: [{run_id: 'call', sequence: 3}]}],
          mappings: [{column: 'marker', source_id: 'doc', finding_ids: ['finding'], matcher_status: 'candidate_recorded',
            source_reads: [{reference: {run_id: 'read'}}], csv_catalog_reads: [],
            matcher_candidates: [{query_concept: 'Marker query', candidate: {feature_name: 'marker', similarity_score: .94}, reference: {run_id: 'match', sequence: 2}}]}]}}});
    }
    return route.fulfill({status: 404, json: {detail: 'Unexpected test request'}});
  });
  await page.goto((process.env.MEMSTARA_FIXTURE_URL || 'http://127.0.0.1:4189') + '/developer.html?view=generation-review');
  await expect(page.getByRole('heading', {name: 'Experiment inspector'})).toBeVisible();
  assert.equal(auditRequests.length, 0);
  await page.getByLabel('Experiment / continuation chain').selectOption('retry');
  await page.getByRole('button', {name: 'Show evidence review', exact: true}).click();
  await expect(page.getByText('Question 1', {exact: true})).toBeVisible();
  assert.equal(auditRequests.length, 0, 'Result identities must not eagerly read all traces');
  await page.getByRole('button', {name: 'Load reviews for this page', exact: true}).click();
  await expect(page.locator('tbody').getByText('Confirmed issue: 1')).toHaveCount(3);
  assert.equal(maximum, 2, 'At most two trace reads at a time');
  assert.ok(auditRequests.some(q => q.includes('run_tag=old')), 'Continuation rows retain original execution identity');
  await page.getByRole('button', {name: 'View reasons', exact: true}).first().click();
  await expect(page.getByRole('region', {name: 'Selected result review'})).toContainText('Pipeline 1 · Replicate 2 · Result 1');
  await expect(page.getByRole('region', {name: 'Recorded submission review'})).toContainText('Recorded approximate measurement.');
  await expect(page.getByRole('region', {name: 'Concept evidence review'})).toContainText('not supported');
  await expect(page.getByRole('region', {name: 'Concept evidence review'})).toContainText('does not identify an individual member');
  await page.getByText('Recorded concept-to-feature links', {exact: true}).click();
  await expect(page.getByText('Recorded similarity: 0.94', {exact: true})).toBeVisible();
  await expect(page.getByText('The submitted path ID was not returned.', {exact: true})).toBeVisible();
  const pending = page.waitForEvent('download');
  await page.getByRole('button', {name: 'Download review JSON', exact: true}).click();
  const download = await pending, stream = await download.createReadStream(), chunks = [];
  for await (const chunk of stream) chunks.push(chunk);
  const json = JSON.parse(Buffer.concat(chunks).toString());
  assert.equal(json.run_tag, 'old'); assert.equal(json.review.execution_effect, 'none');
  for (const width of [1440, 390]) {
    await page.setViewportSize({width, height: 1000});
    for (const theme of ['light', 'dark']) {
      await page.evaluate(theme => document.documentElement.dataset.theme = theme, theme);
      await page.waitForFunction(() => document.documentElement.scrollWidth <= innerWidth + 2);
      await page.screenshot({path: new URL(`review-${width}-${theme}.png`, artifact).pathname, fullPage: true});
    }
  }
  await page.getByRole('button', {name: 'Next page', exact: true}).click();
  await expect(page.getByText('Question 21', {exact: true})).toBeVisible();
  await expect(page.getByRole('region', {name: 'Selected result review'})).toHaveCount(0);
  await page.getByLabel('Experiment / continuation chain').selectOption('other');
  await expect(page.getByText('Question 99', {exact: true})).toBeVisible();
  await expect(page.getByText('Question 21', {exact: true})).toHaveCount(0);
  fail = true; await page.getByRole('button', {name: 'Refresh results', exact: true}).click();
  await expect(page.getByRole('alert')).toContainText('Synthetic index outage');
  await expect(page.getByText('Question 99', {exact: true})).toBeVisible();
  assert.deepEqual(errors, []); assert.deepEqual(writes, []);
  console.log('Developer review: lazy reads, bounded concurrency, continuation identity, reasons, matcher links, downloads, paging and responsive themes passed.');
} finally {await browser.close();}
