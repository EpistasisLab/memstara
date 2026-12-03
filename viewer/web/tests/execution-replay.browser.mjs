// The browser locates "Experiment 9" and "Input processing output map" while checking this
// interaction.
// Requests matching **/api/** are intercepted here; inspect the route handlers for the responses
// seen by the page.
import {mkdir} from 'node:fs/promises';
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser = await launchResponsiveBrowser();
try {
 const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
 const writes = [], errors = [], reads = [];
 page.on('pageerror', e => errors.push(e.message));
 await page.route('**/api/**', async route => {
  const u = new URL(route.request().url()); reads.push(u);
  if (route.request().method() !== 'GET') writes.push(route.request().method());
  const tag = u.searchParams.get('run_tag'), run = u.searchParams.get('run_id'), offset = Number(u.searchParams.get('offset') || 0);
  if (u.pathname.endsWith('/catalog')) return route.fulfill({json: {experiments: [{name:'Experiment 9', run_tag:'new'}]}});
  if (u.pathname.endsWith('/generation-results')) return route.fulfill({json: {run_tag:tag, run_tags:['old','new']}});
  if (u.pathname.endsWith('/continuation-events')) return route.fulfill({json: {run_tag:tag, total:1, next_offset:null, events:[{event_id:'review1', at:'2026-11-11T06:25:00Z',event:'review_pending',identity:{wave:0},reason:'Insufficient predictors; preserved for review'}]}});
  if (u.pathname.endsWith('/execution')) return route.fulfill({json: {run_tag:tag,calls:[
   {run_id:'q',stage:'question0',loop:1,pipeline_number:1,replicate_number:1,status:'completed'},
   {run_id:'h',stage:'hypothesis0',loop:1,pipeline_number:1,replicate_number:1,status:'failed'},
   {run_id:'m',stage:'ml',loop:2,pipeline_number:2,replicate_number:1,status:'running'}]}});
  if (u.pathname.endsWith('/call')) return route.fulfill({json:{run_tag:tag,run_id:run,record:{input:`input-${tag}-${run}`,output:`output-${run}`,config_snapshot:{system_prompt:'Frozen prompt'}}}});
  if (u.pathname.endsWith('/steps')) {
   const n = run === 'q' ? 51 : 1;
   const detail = u.searchParams.get('detail') === 'true';
   const steps = Array.from({length:Math.max(0,Math.min(detail ? 1 : 50,n-offset))},(_,i)=>({id:`${run}-${offset+i}`,sequence:offset+i+1,phase:'act',started_at:'2026-11-11T06:23:00Z',...(detail?{input_data:'exact step input',output_data:'exact step output',tool_call:{result:'exact tool result'}}:{})}));
   return route.fulfill({json:{run_tag:tag,run_id:run,steps,next_offset:!detail&&offset+50<n?offset+50:null}});
  }
  if (u.pathname.endsWith('/request-events')) return route.fulfill({json:{run_tag:tag,run_id:run,coverage:'recorded_events_only',next_offset:null,events:[{offset:0,event:{event:'input_saved',at:'2026-11-11T06:22:59Z'},...(u.searchParams.get('detail')==='true'?{receipts:{evidence:{status:'verified',record:{payload:{messages:[{role:'user',content:'actual request prompt'}]}}}}}:{})}]}});
  return route.fulfill({status:404,json:{detail:'unexpected request'}});
 });
 await page.goto((process.env.MEMSTARA_FIXTURE_URL || 'http://127.0.0.1:4189')+'/developer.html?view=execution-replay');
 await page.getByLabel('Experiment',{exact:true}).selectOption('new');
 await expect(page.getByText(/52 saved steps indexed/)).toBeVisible();
 assert(reads.some(u=>u.pathname.endsWith('/steps')&&u.searchParams.get('offset')==='50'));
 await page.getByText('Advanced archive: all events, raw records, errors and recovery details',{exact:true}).click();
 await expect(page.locator('.replay-raw-details').getByText('input-new-q',{exact:true}).locator('visible=true')).toBeVisible();
 await expect(page.getByRole('region',{name:'Input processing output map'})).toBeVisible();
 await expect(page.getByRole('region',{name:'Invocation evidence index'})).toBeVisible();
 await expect(page.getByText(/complete call tracing is not recorded/)).toBeVisible();
 await page.getByText('Problems, recovery attempts and continuation decisions',{exact:true}).click();
 await page.getByText(/review pending · Loop 1/).click();
 await expect(page.getByText(/Insufficient predictors; preserved for review/)).toBeVisible();
 await mkdir('.private-tmp/replay-visuals',{recursive:true,mode:0o700});
 await page.screenshot({path:'.private-tmp/replay-visuals/desktop.png',fullPage:true});
 await page.getByRole('button',{name:/Request · input_saved/}).first().click();
 await expect(page.getByRole('region', {name: 'Recorded event detail'}).locator('section')
   .filter({has: page.getByRole('heading', {name: 'Request event and verified input/output receipts', exact: true})})
   .locator('pre')).toContainText('actual request prompt');
 await page.getByLabel('Find event').fill('Step 51');
 await page.getByRole('complementary').getByRole('button',{name:/Step 51/}).click();
 await expect(page.getByRole('region', {name: 'Recorded event detail'})
   .getByText('exact step output',{exact:true})).toBeVisible();
 await page.getByLabel('Find event').fill('');
 await page.getByRole('button',{name:/Output and next input/}).first().click();
 await expect(page.locator('.replay-raw-details').getByText('output-q',{exact:true}).locator('visible=true')).toBeVisible();
 await expect(page.getByText('input-new-h',{exact:true}).locator('visible=true')).toBeVisible();
 await page.getByRole('button',{name:'Play records'}).click();
 await expect(page.getByRole('button',{name:'Pause playback'})).toBeVisible();
 await page.getByRole('button',{name:'Pause playback'}).click();
 await page.getByLabel('Pipeline / replicate',{exact:true}).selectOption('2');
 await expect(page.locator('.replay-raw-details')).toContainText('input-new-m');
 await page.getByText('Advanced archive: all events, raw records, errors and recovery details',{exact:true}).click();
 await expect(page.locator('.replay-raw-details').getByText('input-new-m',{exact:true}).locator('visible=true')).toBeVisible();
 await expect(page.getByText('output-q',{exact:true})).toHaveCount(0);
 await page.getByLabel('Execution segment',{exact:true}).selectOption('old');
 await expect(page.locator('.replay-raw-details')).toContainText('input-old-q');
 await page.getByText('Advanced archive: all events, raw records, errors and recovery details',{exact:true}).click();
 await expect(page.locator('.replay-raw-details').getByText('input-old-q',{exact:true}).locator('visible=true')).toBeVisible();
 for (const width of [1440,390]) {await page.setViewportSize({width,height:1000});for(const theme of ['light','dark']) {await page.evaluate(v=>document.documentElement.dataset.theme=v,theme);await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth+2);}}
 assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);
 console.log('PASS: all 51 steps, request receipts, handoff comparison, playback, isolation, themes, read-only');
} finally {await browser.close();}
