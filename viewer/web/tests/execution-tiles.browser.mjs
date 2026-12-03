// The browser opens execution-tiles.fixture.html; its entry script supplies the page used by these
// checks.
// The browser identifies execution-outputs by test ID; those identifiers link the checks to the
// rendered components.
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {launchResponsiveBrowser} from './responsive-browser.mjs';

const original='# Original interpretation\n\nSHAP source text stays unchanged: 0.812345.\n\n| Confidence | Feature |\n|---|---|\n| Original label | age_years |';
const explanation='# Original explanation\n\nExplanation for P1 R2 only. Exact value: 42.12345.';
const plan={combinations:16,total_loops:32,repetitions:2,execution_order:'all_pipelines_first'};
const metric={calls:2,tokens:1234,tokens_status:'complete',cost:{usd:.125,status:'complete',missing_costs:0},seconds:42,duration_basis:'Recorded replicate boundaries',status:'completed'};
const result={result_id:17,trial:16,perspective:'',hypothesis:'Do not show research proposal',columns_used:['age_years','a_very_long_predictor_column_name_that_must_wrap_without_breaking_the_layout','outcome'],columns_missing:[],importance:{},okf_concept_ids:[],y_column:'outcome',auc:.812345,model:'Logistic regression',interpretation:original,evaluation:{interpretations:[{slot:1,skill:'SHAP',status:'done',text:original},{slot:2,skill:'LIME',status:'done',text:'LIME original output for P1 R2.'}]} };
const snapshot={run_tag:'selected',run_configuration:{pipeline_name:'Heart Failure study',trials:1,waves:32,combination_plan:plan,y_column:'outcome'},stale:false,health:{memstara:{up:true},core:{up:true}},results:[result,{...result,result_id:1,trial:0,interpretation:'OTHER REPLICATE',evaluation:undefined},{...result,result_id:32,trial:31,interpretation:'LAST COMPLETED RESULT',evaluation:undefined},{...result,result_id:2,trial:1,evaluation:{interpretations:[{slot:1,status:'in_progress',text:'UNFINISHED OUTPUT'}]}}],board:{tasks:[]},report:{status:'running',explanation_outputs:[{loop:17,result_id:17,status:'completed',text:explanation},{loop:1,result_id:1,status:'completed',text:'OTHER EXPLANATION'}]},agents:[],scene:{places:[],agents:[],flashes:[]},feed:[],access:{rows:[],windows:[]},runs:[]};
const totals={updated_at:'2026-10-28T01:00:00Z',executions:[{...metric,run_tag:'selected',model:'Recorded LLM',provider:'test',loops:Array.from({length:32},(_,i)=>({...metric,number:i+1,pipeline_number:i%16+1,replicate_number:Math.floor(i/16)+1,status:[1,17,32].includes(i+1)?'completed':i===2?'failed':'running'})),loop_summary:{},unassigned:{...metric,calls:0}}],pipelines:[],total:metric};
result.evaluation.model_results={logistic_regression:{evaluation:{replicates:[{seed:42,parameters:{C:.37,random_state:42,warm_start:false,n_jobs:null},operating_point:{probability_cutoff:.15}}]}}};
const browser=await launchResponsiveBrowser();
try {for(const width of [320,390,768,1440]) {
 const page=await browser.newPage({viewport:{width,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/telemetry/totals',route=>route.fulfill({json:totals}));
 await page.route('**/control/**',route=>route.fulfill({json:{pipelines:[],skills:[]}}));
 await page.goto(`${process.env.TEST_BASE_URL??'http://127.0.0.1:4177'}/tests/execution-tiles.fixture.html`);
 if(width===390)await page.evaluate(()=>document.documentElement.dataset.theme='dark');
 await page.evaluate(s=>window.deliverOutputs(s),snapshot);
 const panel=page.getByTestId('execution-outputs');
 const checkLayout=async()=>{
   const overflow=await panel.evaluate(el=>({own:el.scrollWidth>el.clientWidth+2,body:document.body.scrollWidth>innerWidth+2}));
   assert.deepEqual(overflow,{own:false,body:false});
 };
 await expect(panel.locator('.execution-output-tile')).toHaveCount(3);
 for (const view of ['Results','Conclusions','Usage']) {
   await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:view,exact:true}).click();
   const tile=panel.getByRole('article',{name:'Pipeline 1 · Replicate 2',exact:true});
   await expect(tile).not.toContainText('Recorded parameters');
   await expect(tile.locator('.output-predictor-meta')).toHaveCount(0);
   await expect(tile.locator('.output-tile-overview > div:last-child dd')).toHaveText('2');
   await expect(tile).toContainText('Rep: 2');
   await checkLayout();
 }
 await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:'Results',exact:true}).click();
 await checkLayout();
 await page.screenshot({path:join(tmpdir(),`memstara-execution-tiles-${width}.png`),fullPage:true});
 // Scroll restoration and keyboard activation use a tile well below the first row.
 const last=panel.getByRole('button',{name:'Open Results: Pipeline 16 · Replicate 2',exact:true});
 await last.scrollIntoViewIfNeeded();await last.focus();
 const scroll=await panel.evaluate(el=>el.scrollTop);
 await page.keyboard.press('Enter');
 await expect(panel.locator('.output-detail-header')).toContainText('Pipeline 16 · Replicate 2');
 await expect(panel).toContainText('LAST COMPLETED RESULT');
 await expect(panel.getByRole('navigation',{name:'Related execution views'}).getByRole('button',{name:'Conclusions'})).toBeDisabled();
 await panel.getByRole('button',{name:'Back to Results',exact:true}).click();
 await expect(last).toBeFocused();
 assert(Math.abs(await panel.evaluate(el=>el.scrollTop)-scroll)<5);
 await panel.getByRole('button',{name:'Open Results: Pipeline 1 · Replicate 2',exact:true}).click();
 await panel.locator('.output-data-details summary').click();
 await expect(panel.locator('.output-data-details')).toContainText('random_state=42');
 await expect(panel.locator('.output-data-details')).toContainText('Decision threshold: 0.15');
 await expect(panel.locator('.output-data-details')).toContainText('warm_start=false');
 await expect(panel.locator('.output-documents')).toContainText('SHAP source text stays unchanged: 0.812345.');
 await expect(panel.locator('.output-documents')).toContainText('LIME original output for P1 R2.');
 await expect(panel.getByText('Hypothesis generation audit',{exact:true})).toBeVisible();
 await expect(panel.getByText('Hypothesis generation audit',{exact:true}).locator('..')).not.toHaveAttribute('open','');
 await expect(panel.locator('.output-documents')).not.toContainText('OTHER REPLICATE');
 await expect(panel.locator('.output-documents')).not.toContainText('Do not show research proposal');
 await panel.locator('.output-data-details summary').click();
 await expect(panel.locator('.output-data-details')).toContainText('a_very_long_predictor_column_name');
 await checkLayout();
 await panel.getByRole('navigation',{name:'Related execution views'}).getByRole('button',{name:'Conclusions'}).click();
 await expect(panel.locator('.output-detail-header')).toContainText('Pipeline 1 · Replicate 2');
 await expect(panel.locator('.output-documents')).toContainText('Explanation for P1 R2 only. Exact value: 42.12345.');
 await expect(panel.locator('.output-documents')).not.toContainText('OTHER EXPLANATION');
 const downloadPromise=page.waitForEvent('download');
 await panel.getByRole('button',{name:'Download Markdown',exact:true}).click();
 const download=await downloadPromise;const stream=await download.createReadStream();const parts=[];for await(const part of stream)parts.push(part);
 assert.equal(Buffer.concat(parts).toString(),explanation);
 await panel.getByRole('navigation',{name:'Related execution views'}).getByRole('button',{name:'Usage'}).click();
 await expect(panel.locator('.output-detail-header')).toContainText('Pipeline 1 · Replicate 2');
 await expect(panel.locator('.telemetry-key-metrics')).toContainText('1,234');
 await expect(panel.getByLabel('Replicate to inspect')).toHaveCount(0);
 await checkLayout();
 // Both general Usage menus return to tiles even when a detail is selected.
 await page.getByRole('complementary',{name:'View navigation'}).getByRole('button',{name:'Usage',exact:true}).click();
 await expect(panel.locator('.execution-output-tile')).toHaveCount(3);
 await expect(panel.locator('.output-detail-header')).toHaveCount(0);
 await panel.getByRole('button',{name:'Open Usage: Pipeline 1 · Replicate 2',exact:true}).click();
 await expect(panel.locator('.telemetry-key-metrics')).toContainText('1,234');
 await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:'Usage',exact:true}).click();
 await expect(panel.locator('.execution-output-tile')).toHaveCount(3);
 await panel.getByRole('button',{name:'Open Usage: Pipeline 1 · Replicate 2',exact:true}).click();
 await panel.getByRole('button',{name:'Back to Usage',exact:true}).click();
 await expect(panel.locator('.execution-output-tile')).toHaveCount(3);
 await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:'Conclusions'}).click();
 await expect(panel.locator('.execution-output-tile')).toHaveCount(2);
 await expect(panel.getByRole('button',{name:'Open Conclusions: Pipeline 2 · Replicate 1',exact:true})).toHaveCount(0);
 await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:'Results',exact:true}).click();
 await expect(panel).not.toContainText('UNFINISHED OUTPUT');
 const completed=structuredClone(snapshot);
 completed.results.find(r=>r.result_id===2).evaluation.interpretations[0]={slot:1,status:'done',text:'NEWLY COMPLETED OUTPUT'};
 await page.evaluate(s=>window.deliverOutputs(s),completed);
 await expect(panel.locator('.execution-output-tile')).toHaveCount(4);
 await panel.getByRole('button',{name:'Open Results: Pipeline 2 · Replicate 1',exact:true}).click();
 await expect(panel.locator('.output-documents')).toContainText('NEWLY COMPLETED OUTPUT');
 // A dropped connection retains this run; a different run cannot inherit its detail.
 await page.evaluate(s=>window.deliverOutputs(s,'offline'),snapshot);
 await expect(panel.getByRole('status')).toContainText('last available records');
 // A failed first load must not masquerade as an endless loading operation.
 await page.evaluate(s=>window.deliverOutputs(s,'503 Service Unavailable','new-selection'),snapshot);
 await expect(panel.getByRole('alert')).toContainText('Could not load the selected execution');
 await expect(panel.getByRole('alert')).toContainText('503 Service Unavailable');
 await expect(panel.getByText('Loading the selected execution…',{exact:true})).toHaveCount(0);
 await expect(panel.locator('.output-documents')).toHaveCount(0);
 await page.route('**/api/output-summary?run_tag=new-selection',route=>route.fulfill({json:{...snapshot,run_tag:'new-selection'}}));
 await panel.getByRole('button',{name:'Retry loading',exact:true}).click();
 await expect(panel.getByRole('alert')).toHaveCount(0);
 await expect(panel.locator('.execution-output-tile')).toHaveCount(3);
 if(width===1440){
   const large={...snapshot,run_tag:'large-history',run_configuration:{...snapshot.run_configuration,waves:1200,
     combination_plan:{combinations:80,total_loops:1200,repetitions:15,execution_order:'all_pipelines_first'}},
     report:{explanation_outputs:[],run_tags:['original','retry','large-history']},
     results:Array.from({length:1200},(_,i)=>({...result,result_id:i+1000,trial:i,iteration:i+1,
       run_tag:i<366?'original':i<382?'retry':'large-history',interpretation:`Retained result ${i+1}`,
       evaluation:undefined}))};
   await page.evaluate(s=>window.deliverOutputs(s),large);
   await page.evaluate(()=>window.setExperimentProgress({status:'available',scheduled:1200,completed:1200,attempts:1202,retries:2},'large-history'));
   await expect(panel.getByLabel('Experiment completion')).toHaveText('1,200 / 1,200 completed');
   await expect(panel.locator('.execution-output-tile')).toHaveCount(100);
   await expect(panel.locator('.output-list-heading')).toContainText('1200 replicates');
   await panel.getByRole('button',{name:'Open Results: Pipeline 1 · Replicate 1',exact:true}).click();
   await expect(panel.locator('.output-documents')).toContainText('Retained result 1');
   await panel.getByRole('button',{name:'Back to Results',exact:true}).click();
   await panel.getByLabel('Output page',{exact:true}).selectOption({value:'11'});
   await panel.getByRole('button',{name:'Open Results: Pipeline 80 · Replicate 15',exact:true}).click();
   await expect(panel.locator('.output-documents')).toContainText('Retained result 1200');
   await panel.getByRole('button',{name:'Back to Results',exact:true}).click();
   // A degraded first response is unknown, never evidence of an empty experiment.
   await page.evaluate(s=>window.deliverOutputs({...s,results:[],stale:true,
     health:{memstara:{up:false,error:'Timed out'},core:{up:false}},report:null}),snapshot);
   await expect(panel.getByRole('alert')).toContainText('Saved outputs could not be loaded');
   await expect(panel.getByLabel('Experiment completion')).toContainText('1,200 / 1,200 completed');
   await expect(panel.getByText('No completed results yet.',{exact:false})).toHaveCount(0);
   await expect(panel.getByText('0 pipelines · 0 replicates',{exact:true})).toHaveCount(0);
 }
 await page.evaluate(s=>window.deliverOutputs({...s,run_tag:'different',results:[],report:{explanation_outputs:[]}}),snapshot);
 await expect(panel.locator('.execution-output-tile')).toHaveCount(0);
 await expect(panel.locator('.output-documents')).toHaveCount(0);
 assert.deepEqual(errors,[]);
 console.log(`PASS ${width}px: completed tiles only, live completion, detail ownership, cross-view navigation, Back, original download, responsive layout and run isolation`);
 await page.close();
 }}finally{await browser.close();}
