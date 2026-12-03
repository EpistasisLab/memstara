// The browser opens generation-audit.fixture.html; its entry script supplies the page used by
// these checks.
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser=await launchResponsiveBrowser();
try {
 for(const width of [1440,390]){
  const page=await browser.newPage({viewport:{width,height:900}});const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/api/**',async route=>{
   assert.equal(route.request().method(),'GET');
   const url=new URL(route.request().url()),id=url.pathname.includes('/2/')?2:1;
   await route.fulfill({json:{schema_version:'hypothesis_generation_audit_v1',audit_id:`gen-${id}`,
    run_tag:url.searchParams.get('run_tag'),result_id:id,question_ids:[1],condition:'okf_based',status:'recorded',
    question:'Saved question',hypothesis:'Saved hypothesis',missing:[],limitations:[],predictor_evidence:[],calls:[],
    boundary_review:{status:'not_assessed',flags:[]},
    path_provenance:id===1?{version:'path_provenance_v1',status:'partial_or_unknown',disclosure_required:true,
      features:[{column:'FEATURE_A',status:'attributed',links:[{concept:'Concept A',source_id:'source-A',path_id:'path-1',status:'predicted',validation:'source_validated_declared_use'}]},
                {column:'FEATURE_B',status:'unresolved',links:[]}],diagnostics:['unresolved_feature_attribution']}:null,
    path_disclosures:[{audit:{status:'review_required',findings:['prediction_origin_disclosure_not_detected'],blocking:false}}]}});
  });
  await page.goto((process.env.MEMSTARA_FIXTURE_URL||'http://127.0.0.1:4303')+'/tests/generation-audit.fixture.html');
  await page.getByText('Hypothesis generation audit',{exact:true}).click();
  await page.getByText('OKF path origins · partial_or_unknown',{exact:true}).click();
  await expect(page.getByRole('cell',{name:'FEATURE_A',exact:true})).toBeVisible();
  await expect(page.getByRole('cell',{name:'predicted',exact:true})).toBeVisible();
  await expect(page.getByRole('cell',{name:'unknown',exact:true})).toBeVisible();
  await page.getByText('Interpretation disclosure findings',{exact:true}).click();
  await expect(page.getByText(/prediction_origin_disclosure_not_detected/)).toBeVisible();
  for(const theme of ['light','dark']){
   await page.evaluate(t=>document.documentElement.setAttribute('data-theme',t),theme);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  }
  await page.getByRole('button',{name:'Select another result'}).click();
  await page.getByText('Hypothesis generation audit',{exact:true}).click();
  await page.getByText('OKF path origins · Not recorded',{exact:true}).click();
  await expect(page.getByText(/Historical evidence is not reconstructed/)).toBeVisible();
  await expect(page.getByRole('cell',{name:'FEATURE_A',exact:true})).toHaveCount(0);
  assert.deepEqual(errors,[]);await page.close();
 }
 console.log('PASS path origins: attributed/unresolved, disclosure findings, historical absence, dark/mobile and read only');
}finally{await browser.close();}
