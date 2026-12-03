// The browser locates "Study" and "Hypothesis evidence review" while checking this interaction.
// Requests matching **/api/** are intercepted here; inspect the route handlers for the responses
// seen by the page.
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser = await launchResponsiveBrowser();
const directory = new URL('../../../.private-tmp/developer-timeline/', import.meta.url);
await mkdir(directory, {recursive: true, mode: 0o700});
try {
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  page.setDefaultTimeout(15000);
  const reads = [], writes = [], errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/api/**', async route => {
    const u = new URL(route.request().url()); reads.push(u);
    if (route.request().method() !== 'GET') writes.push(route.request().method());
    const tag = u.searchParams.get('run_tag');
    if (u.pathname.endsWith('/catalog')) return route.fulfill({json: {experiments: [{name: 'Study', run_tag: 'retry'}]}});
    if (u.pathname.endsWith('/generation-results')) return route.fulfill({json: {run_tag: tag, run_tags: ['old', 'retry'], offset: 0, limit: 20, total: 0, results: []}});
    if (u.pathname.endsWith('/execution')) return route.fulfill({json: {run_tag: tag, calls: [
      {run_id: 'hyp', stage: 'hypothesis#1', loop: 1, pipeline_number: 1, replicate_number: 2, started_at: 200, status: 'failed'},
      {run_id: 'question', stage: 'question0-0', loop: 1, pipeline_number: 1, replicate_number: 2, started_at: 100, status: 'completed'},
      {run_id: 'ml', stage: 'ml#1', loop: 2, pipeline_number: 2, replicate_number: 2, started_at: 300, status: 'running'}]}});
    if (u.pathname.endsWith('/call')) return route.fulfill({json: {run_tag: tag, run_id: u.searchParams.get('run_id'), record: {
      input: `Exact input ${tag}`, output: 'Exact saved output', status: 'completed', token_usage: {input_tokens: 10}, config_snapshot: {model: 'recorded-model'}}}});
    if (u.pathname.endsWith('/steps')) return route.fulfill({json: {steps: u.searchParams.get('detail') === 'true' ? [
      {input_data: 'Step input unchanged', output_data: 'Step output unchanged', tool_call: {calls: [{tool: 'lookup_predictor_catalog', arguments: {column: 'LAB__CD4'}, result: {found: true}}]}}
    ] : [{id: 's1', sequence: 1, phase: 'act', started_at: '2026-11-11T00:00:00Z'}], next_offset: null}});
    return route.fulfill({status: 404, json: {detail: 'Unexpected test request'}});
  });
  await page.goto((process.env.MEMSTARA_FIXTURE_URL || 'http://127.0.0.1:4189') + '/developer.html?view=generation-review');
  await page.getByLabel('Experiment / continuation chain').selectOption('retry');
  await expect(page.getByRole('button', {name: /^1\. Question generation/})).toBeVisible();
  await expect(page.getByRole('button', {name: /^2\. Hypothesis/})).toContainText('failed');
  await expect(page.getByRole('heading', {name: 'Hypothesis evidence review'})).toHaveCount(0);
  assert.equal(reads.filter(u => u.pathname.endsWith('/call')).length, 0, 'No eager payload reads');
  await page.getByRole('button', {name: /^1\. Question generation/}).click();
  await expect(page.getByText('Exact input retry', {exact: true})).toBeVisible();
  await expect(page.getByText('Exact saved output', {exact: true})).toBeVisible();
  await page.getByText('2 · Processing — view steps and tool calls', {exact: true}).click();
  await page.getByRole('button', {name: /^Step 1/}).click();
  await expect(page.getByText('Step input unchanged', {exact: true})).toBeVisible();
  await expect(page.getByRole('heading', {name: 'Tool calls — recorded arguments and returned responses'})).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({width, height: 1000});
    for (const theme of ['light', 'dark']) {
      await page.evaluate(theme => document.documentElement.dataset.theme = theme, theme);
      await page.waitForFunction(() => document.documentElement.scrollWidth <= innerWidth + 2);
      await page.screenshot({path: new URL(`timeline-${width}-${theme}.png`, directory).pathname, fullPage: true});
    }
  }
  await page.getByLabel('Pipeline / replicate', {exact: true}).selectOption('2');
  await expect(page.getByText('Exact input retry', {exact: true})).toHaveCount(0);
  await expect(page.getByRole('button', {name: /^1\. ML/})).toBeVisible();
  await page.getByLabel('Execution segment (includes earlier resumed records)').selectOption('old');
  await page.getByRole('button', {name: /^1\. Question generation/}).click();
  await expect(page.getByText('Exact input old', {exact: true})).toBeVisible();
  assert.deepEqual(writes, []); assert.deepEqual(errors, []);
  console.log('PASS: sequential timeline, lazy exact payloads, replicate and continuation isolation, responsive themes, read-only');
} finally {await browser.close();}
