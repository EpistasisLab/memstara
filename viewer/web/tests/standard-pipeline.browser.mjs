import {chromium,expect} from '@playwright/test';
import assert from 'node:assert/strict';
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
try {
 for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:950}});let rows=[],writes=[];
  await page.route('**/control/**',async route=>{
   const req=route.request(),path=new URL(req.url()).pathname;
   if(path==='/control/playbooks')return route.fulfill({json:{catalog:[['hypothesis','treatment-toxicity'],['interpreter','interpreter_factual_observations'],['report','report_clinical_explanations']].map(([stage,id])=>({stage,id,title:id,hash:id,content:'# Instructions'})),stages:['hypothesis','interpreter','report'],playbooks:[],max_hypotheses:4}});
   if(path==='/control/skills')return route.fulfill({json:{skills:[]}});
   if(path==='/control/pipelines'){
    if(req.method()==='GET')return route.fulfill({json:{pipelines:rows}});
    const body=req.postDataJSON();writes.push(body);rows=[{id:'standard',number:1,name:body.name,configuration:body.configuration,running:null,latest:null,progress:{}}];return route.fulfill({json:rows[0]});
   }
   if(path==='/control/runs'&&req.method()==='POST'){writes.push(req.postDataJSON());return route.fulfill({json:{run_tag:'mock-standard',pid:1}});}
   return route.fulfill({json:{}});
  });
  await page.route('**/api/**',r=>r.fulfill({status:503,json:{error:'Fixture'}}));
  await page.goto(process.env.MEMSTARA_TEST_URL||'http://127.0.0.1:4175');
  await page.getByRole('button',{name:/Add pipeline/i}).click();
  const dialog=page.getByRole('dialog',{name:'Start a pipeline',exact:true});
  await expect(dialog.getByLabel('Pipeline replicates')).toHaveValue('1');
  await expect(dialog.getByRole('button',{name:'Go',exact:true})).toBeEnabled();
  await dialog.getByLabel('Pipeline replicates').fill('0');await expect(dialog.getByRole('button',{name:'Go',exact:true})).toBeDisabled();
  await dialog.getByLabel('Pipeline replicates').fill('3');
  await dialog.getByRole('button',{name:'Go',exact:true}).click();
  await expect.poll(()=>writes.length).toBe(2);
  assert.equal(writes[0].configuration.pipeline_replicates,3);assert.equal(writes[0].configuration.trials,1);assert.equal(writes[0].configuration.waves,3);assert.equal(writes[0].configuration.evaluation.replicates,1);
  assert.equal(writes[1].pipeline_id,'standard');
  await page.close();
 }
 console.log('Standard Go: default 1; invalid count blocked; create then start exactly once; pipeline repeats distinct from ML split evaluations; mobile and desktop.');
}finally{await browser.close();}
