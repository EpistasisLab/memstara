// The browser opens execution-tiles.fixture.html; its entry script supplies the page used by these
// checks.
// The browser identifies execution-outputs by test ID; those identifiers link the checks to the
// rendered components.
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {launchResponsiveBrowser} from './responsive-browser.mjs';

const metric={calls:1,tokens:100,tokens_status:'complete',cost:{usd:.01,status:'complete',missing_costs:0},seconds:1,status:'completed'};
const results=Array.from({length:120},(_,i)=>({result_id:i+1,trial:i,iteration:i+1,run_tag:'selected',
  interpretation:`Interpretation ${i+1}`,auc:(i+1)/121,columns_used:['age','target'],y_column:'target',
  evaluation:{evaluation:{replicates:[{performance:{test:{threshold:.5,metrics:{pr_auc:.99,average_precision:i===59?.1187611068150119:i/2000,sensitivity:i/120,precision:(120-i)/120,f1:i===39?.99:i/200},confusion_matrix:{tn:120-i,fp:i,fn:0,tp:10}}}}]},selection_search:{version:'cosine_ranked_unique_combinations_v1',question_id:902,mappings:[{column:'age',concept:'age concept',matcher_query:'age query',retrieval_id:'receipt',similarity_score:i%2?.7:.8,rank:1,rationale:'Recorded selection reason'}]},skills:{hypothesis:[i%2?'whole':'no-knowledge']}}}));
const snapshot={run_tag:'selected',run_configuration:{trials:1,waves:120,books:{hypothesis:['whole','no-knowledge','unused']},
  combination_plan:{combinations:120,total_loops:120,repetitions:1}},results,
  report:{explanation_outputs:results.map(r=>({loop:r.iteration,result_id:r.result_id,status:'completed',text:`Explanation ${r.result_id}`}))},
  stale:false,health:{memstara:{up:true},core:{up:true}},board:{tasks:[]},scene:{places:[],agents:[],flashes:[]},agents:[],feed:[],access:{rows:[],windows:[]},runs:[]};
const totals={executions:[{...metric,run_tag:'selected',loops:results.map(r=>({...metric,number:r.iteration,pipeline_number:r.iteration,replicate_number:1})),unassigned:{...metric,calls:0}}],pipelines:[],total:metric};
const browser=await launchResponsiveBrowser();
try {for(const width of [390,1440]) {
  const page=await browser.newPage({viewport:{width,height:1000}});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/api/**',route=>route.fulfill({json:route.request().url().includes('/telemetry/totals')?totals:{}}));
  let curveRequests=0;
  await page.route('**/api/result/*/precision-recall?*',route=>{
    curveRequests++;
    const url=new URL(route.request().url()), fit=Number(url.searchParams.get('fit')), offset=Number(url.searchParams.get('offset'));
    const two=[{index:1,threshold:.2559838593006134,precision:104/854,recall:1,tp:104,fp:750,fn:0,ap_contribution:.0269327568,endpoint:false},
      {index:2,threshold:.2703966498374939,precision:81/687,recall:81/104,tp:81,fp:606,fn:23,ap_contribution:.09182835,endpoint:false},
      {index:3,threshold:null,precision:1,recall:0,tp:null,fp:null,fn:null,ap_contribution:0,endpoint:true}];
    const rows=fit?Array.from({length:53},(_,i)=>({...two[i===52?2:0],index:i+1,threshold:i===52?null:i/53})):two;
    return route.fulfill({json:{status:'available',fit,fit_count:2,model:'xgboost',models:[{key:'',label:'xgboost (primary)'}],model_key:'',origin:'historical_backfill',n_test:854,positives:104,prevalence:104/854,threshold_count:rows.length-1,point_count:rows.length,average_precision:.1187611068150119,stored_ap_matches:true,offset,limit:50,rows:rows.slice(offset,offset+50)}});
  });
  await page.route('**/control/**',route=>route.fulfill({json:{pipelines:[],skills:[]}}));
  await page.goto(`${process.env.TEST_BASE_URL??'http://127.0.0.1:4177'}/tests/execution-tiles.fixture.html`);
  await page.evaluate(s=>window.deliverOutputs(s),snapshot);
  const panel=page.getByTestId('execution-outputs');
  const tiles=panel.locator('.execution-output-tile');
  const filter=panel.getByLabel('Filter tiles by hypothesis skill');
  const sort=panel.getByLabel('Sort output tiles',{exact:true});
  const firstLoop=()=>tiles.first().locator('[data-loop]').getAttribute('data-loop');
  await expect(tiles).toHaveCount(100);
  await panel.getByLabel('Output page',{exact:true}).selectOption({value:'1'});
  await expect(panel.getByLabel('Output page',{exact:true})).toHaveValue('1');
  await expect(tiles).toHaveCount(20);
  for (const [key,label,first,last,value] of [['recall','Recall','120','1','0.992'],['precision','Precision','1','120','1.000'],['f1','F1-score','40','1','0.990']]) {
    await sort.selectOption(key+'_desc');
    assert.equal(await firstLoop(),first);
    await expect(tiles.first().locator('.output-tile-overview')).toContainText('Test '+label);
    await expect(tiles.first().locator('.output-tile-overview')).toContainText(value);
    await sort.selectOption(key+'_asc');
    assert.equal(await firstLoop(),last);
  }
  await sort.selectOption('ap_desc');
  await expect(tiles).toHaveCount(100);
  assert.equal(await firstLoop(),'60');
  await expect(tiles.first().locator('.output-tile-overview')).toContainText('Test PR-AUC (AP)');
  await expect(tiles.first().locator('.output-tile-overview')).toContainText('0.119');
  const context=tiles.first().getByLabel('AP calculation thresholds');
  await expect(context.getByRole('button',{name:'Show AP calculation thresholds'})).toBeVisible();
  assert.equal(curveRequests,0);
  await context.getByRole('button',{name:'Show AP calculation thresholds'}).click();
  await expect(context).toContainText('2 thresholds + 1 endpoint = 3 coordinates');
  await expect(context).toContainText('0.2559838593006134');
  await expect(context).toContainText('0.2703966498374939');
  await expect(context).toContainText('Endpoint (no threshold)');
  await expect(context).toContainText('0.118761');
  await expect(context).toContainText('permanent threshold evidence');
  await context.getByLabel('Model fit',{exact:true}).selectOption({value:'1'});
  await expect(context).toContainText('52 thresholds + 1 endpoint = 53 coordinates');
  await context.getByRole('button',{name:'Next thresholds'}).click();
  await expect(context).toContainText('51–53 / 53');
  await expect(context.locator('tbody tr')).toHaveCount(3);
  await context.getByLabel('Model fit',{exact:true}).selectOption('0');
  await expect(context.locator('tbody tr')).toHaveCount(3);
  for(const view of ['Conclusions','Usage','Results']) {
    await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:view,exact:true}).click();
    const toggle=tiles.first().getByRole('button',{name:/Show AP calculation thresholds/});
    if(await toggle.count()) await toggle.click();
    await expect(tiles.first().getByLabel('AP calculation thresholds')).toContainText('0.118761');
  }
  assert.equal(await panel.evaluate(el=>el.scrollWidth>el.clientWidth+2),false);
  await sort.selectOption('ap_asc');
  assert.equal(await firstLoop(),'1');
  await sort.selectOption('ba_desc');
  await expect(tiles).toHaveCount(100);
  assert.equal(await firstLoop(),'1');
  await expect(tiles.first().locator('.output-tile-overview')).toContainText('Test BA');
  await expect(tiles.first().locator('.output-tile-overview')).toContainText('1.000');
  await sort.selectOption('ba_asc');
  assert.equal(await firstLoop(),'120');
  await sort.selectOption('auroc_desc');
  await expect(tiles).toHaveCount(100);
  assert.equal(await firstLoop(),'120'); // Sort across all pages, not just the previous page.
  await filter.selectOption('whole');
  await expect(tiles).toHaveCount(60);
  assert.equal(await firstLoop(),'120');
  for(const view of ['Conclusions','Usage','Results']) {
    await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:view,exact:true}).click();
    await expect(filter).toHaveValue('whole');
    await expect(sort).toHaveValue('auroc_desc');
    await expect(tiles).toHaveCount(60);
    assert.equal(await firstLoop(),'120');
  }
  await sort.selectOption('auroc_asc');
  assert.equal(await firstLoop(),'2');
  await tiles.first().getByRole('button',{name:/Open Results/}).click();
  await expect(panel.locator('.output-documents')).toContainText('Interpretation 2');
  await panel.getByRole('button',{name:'Back to Results',exact:true}).click();
  await expect(filter).toHaveValue('whole');
  await filter.selectOption('unused');
  await expect(tiles).toHaveCount(0);
  await expect(panel).toContainText('No completed tiles match this hypothesis skill');
  await panel.getByRole('button',{name:'Reset tile view'}).click();
  await expect(tiles).toHaveCount(100);
  assert.equal(await firstLoop(),'1');
  for(const theme of ['light','dark']) {
    await page.evaluate(theme=>document.documentElement.dataset.theme=theme,theme);
    assert.equal(await panel.evaluate(el=>el.scrollWidth>el.clientWidth+2),false);
    const controls=panel.getByRole('region',{name:'Filter and sort output tiles'});
    await controls.scrollIntoViewIfNeeded();
    await controls.screenshot({path:join(tmpdir(), `output-tile-filters-${width}-${theme}.png`)});
  }
  for(const view of ['Conclusions','Usage','Results']) {
    await panel.getByRole('navigation',{name:'Output views'}).getByRole('button',{name:view,exact:true}).click();
    await expect(panel.getByLabel('Mapping similarity',{exact:true})).toHaveCount(0);
    await expect(panel.locator('.similarity-badge')).toHaveCount(0);
    await expect(tiles).toHaveCount(100);
  }
  await tiles.first().getByRole('button',{name:/Open Results/}).click();
  await expect(panel.locator('.similarity-review')).toHaveCount(0);
  await panel.getByRole('button',{name:'Back to Results',exact:true}).click();
  await panel.getByRole('button',{name:/Compare hypothesis results/}).click();
  await expect(panel.getByText('What do the downloads and columns mean?',{exact:true})).toHaveCount(0);
  const comparison=panel.getByRole('region',{name:'Scrollable hypothesis comparison'});
  await expect(comparison.getByText(/similarity/i)).toHaveCount(0);
  await expect(comparison.getByRole('button',{name:'AUROC: sort ascending'})).toBeVisible();
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(`PASS ${width}px: full-history sorting, skill filtering, shared three-view selection, details, reset and responsive themes`);
}} finally {await browser.close();}
