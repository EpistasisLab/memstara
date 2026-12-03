// The browser opens generation-audit.fixture.html; its entry script supplies the page used by
// these checks.
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser=await launchResponsiveBrowser();
try{
 const page=await browser.newPage({viewport:{width:390,height:900},acceptDownloads:true}),errors=[],requests=[];
 let mismatch=false;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route(/\/api\//,async route=>{
  assert.equal(route.request().method(),'GET');
  const url=new URL(route.request().url());requests.push(url.pathname);
  const id=url.pathname.includes('/2/')?2:1;
  return route.fulfill({json:{schema_version:'hypothesis_generation_audit_v1',audit_id:'gen-'+id,
   run_tag:mismatch?'wrong-run':url.searchParams.get('run_tag'),result_id:id,task_id:9,question_ids:id===1?[7]:[],
   condition:id===1?'general_knowledge_only':'okf_based',status:id===1?'recorded':'partial',
   question:'Recorded question '+id,hypothesis:'Recorded hypothesis',target:'fixed_target',
   missing:id===1?[]:['Verified step evidence unavailable.'],limitations:['No internal reasoning is inferred.'],
   predictor_evidence:[{column:'marker',concept:'Marker',rationale:'Explicit general-knowledge rationale',source_id:'',source_read_status:'not_applicable'}],
   calls:[{run_id:'call',stage:'hypothesis0',coverage:'verified_step_evidence',tools:[{tool:'create_task',success:false,arguments:{columns:['marker']},result:{error:'Mapping rejected'}}]}],
   boundary_review:{status:id===1?'no_recorded_violation_found':'not_assessed',flags:[]}}});
 });
 await page.goto((process.env.MEMSTARA_FIXTURE_URL||'http://127.0.0.1:4177')+'/tests/generation-audit.fixture.html');
 const toggle=page.getByText('Hypothesis generation audit',{exact:true});await toggle.waitFor();
 assert.equal(requests.length,0,'Closed audits must not read trace evidence');
 await toggle.click();await expect(page.getByText('Recorded question 1',{exact:true})).toBeVisible();
 assert.equal(requests.length,1);
 await page.getByText('hypothesis0 · 1 recorded tool calls · verified step evidence',{exact:true}).click();
 await page.getByText('1. create_task · Reported failure',{exact:true}).click();
 await expect(page.getByText('Mapping rejected',{exact:false})).toBeVisible();
 const downloading=page.waitForEvent('download');
 await page.getByRole('button',{name:'Download generation audit JSON'}).click();
 const download=await downloading,stream=await download.createReadStream(),chunks=[];
 for await(const chunk of stream)chunks.push(chunk);
 const saved=JSON.parse(Buffer.concat(chunks).toString());assert.equal(saved.result_id,1);assert.equal(saved.run_tag,'original');
 await page.getByRole('button',{name:'Select another result'}).click();
 await expect(page.getByText('Recorded question 1',{exact:true})).toHaveCount(0);
 assert.equal(requests.length,1);
 mismatch=true;await toggle.click();await expect(page.getByRole('alert')).toContainText('does not match');
 mismatch=false;await page.getByRole('button',{name:'Retry',exact:true}).click();
 await expect(page.getByText('Recorded question 2',{exact:true})).toBeVisible();
 await expect(page.getByText('Insufficient recorded evidence',{exact:false})).toBeVisible();
 for(const dark of [false,true]){
  await page.evaluate(d=>document.documentElement.classList.toggle('dark',d),dark);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
 }
 assert.deepEqual(errors,[]);
 console.log('Lazy audit reads, original execution binding, failed receipts, partial coverage, JSON download and mobile layout passed.');
}finally{await browser.close();}
