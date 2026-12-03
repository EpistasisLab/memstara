// The browser locates "Experiments" and "Create a pipeline" while checking this interaction.
// Requests matching **/control/** or **/api/** are intercepted here; inspect the route handlers
// for the responses seen by the page.
import {openBuildModeFixture} from './build-mode.fixture.mjs';
import {corpusSkillBindings} from './corpus-skill-bindings.fixture.mjs';
import {chromium} from '@playwright/test';
import assert from 'node:assert/strict';
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
try {
 const page=await browser.newPage({viewport:{width:1400,height:1000}});
 const catalog=[['hypothesis_general','hypothesis'],['random_features','hypothesis'],...corpusSkillBindings.profiles.hiv.hypothesis.map(id=>[id,'hypothesis']),...corpusSkillBindings.profiles.heart_failure.hypothesis.map(id=>[id,'hypothesis']),['data_training_heavy','data'],['ml_logistic_regression','ml'],['ml_xgboost','ml'],['shared-shap','interpreter'],['shared-addiction','report'],['shared-hiv','report'],...corpusSkillBindings.profiles.heart_failure.report.filter(id=>!['shared-addiction','shared-hiv'].includes(id)).map(id=>[id,'report'])].map(([id,stage])=>({id,stage,title:id,hash:id,content:'# Fixture',description:'Fixture',source:'fixture'}));
 const inputs=['hiv','heart'].map(id=>({id,input_checks_passed:true,configuration:{name:id,knowledge_mode:'okf',data_mode:'dataset',target:{column:id==='hiv'?'HIV_DETECTABLE':'chronic_heart_failure',description:id+' target',prediction_time:'Before outcome'}}}));
 await page.route('**/control/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/control/health')return route.fulfill({json:{ok:true,bundle:{},llm:{provider:'openai',model:'fixture'},input_defaults:{dataset_available:false,knowledge_available:false,target_column:''}}});
  if(path==='/control/playbooks')return route.fulfill({json:{corpus_skill_bindings:corpusSkillBindings,catalog,stages:['hypothesis','data','ml','interpreter','report'],playbooks:catalog.map(x=>x.id),references:[]}});
  if(path==='/control/research-inputs')return route.fulfill({json:{inputs}});
  if(path==='/control/pipelines')return route.fulfill({json:{pipelines:[]}});
  return route.fulfill({status:503,json:{error:'No deployment defaults in this fixture'}});
 });
 await page.route('**/api/**',r=>r.fulfill({status:503,json:{error:'Fixture'}}));
 await page.goto(process.env.MEMSTARA_TEST_URL||'http://127.0.0.1:4175');await page.getByRole('navigation').getByRole('button',{name:'Experiments',exact:true}).first().click();
 await page.getByRole('button',{name:/Add experiment/i}).click();
 await openBuildModeFixture(page);
 const dialog=page.getByRole('dialog',{name:'Create a pipeline',exact:true});
 assert.equal(await dialog.getByRole('button',{name:'Next',exact:true}).isEnabled(),false);
 await dialog.getByRole('button',{name:'Use hiv',exact:true}).click();
 await dialog.getByRole('checkbox',{name:/Use .* for this pipeline/}).check();
 await dialog.getByRole('button',{name:'Next',exact:true}).click();
 const hivHyp=dialog.getByRole('combobox',{name:'Hypothesis skill',exact:true});
 assert.deepEqual((await hivHyp.locator('option').evaluateAll(options=>options.map(o=>o.value).filter(Boolean))).sort(),corpusSkillBindings.profiles.hiv.hypothesis.filter(id=>id!=='random_features').sort());
 await hivHyp.selectOption('hiv-psychiatric-or-substance-use');
 await dialog.getByRole('button',{name:'Back',exact:true}).click();
 await dialog.getByText('Change dataset',{exact:false}).click();
 await dialog.getByRole('button',{name:'Use heart',exact:true}).click();
 await dialog.getByRole('checkbox',{name:/Use .* for this pipeline/}).check();
 await dialog.getByRole('button',{name:'Next',exact:true}).click();
 const hyp=dialog.getByRole('combobox',{name:'Hypothesis skill',exact:true});
 assert.equal(await hyp.inputValue(),'heart-failure-cardiovascular');
 assert.deepEqual((await hyp.locator('option').evaluateAll(options=>options.map(o=>o.value).filter(Boolean))).sort(),corpusSkillBindings.profiles.heart_failure.hypothesis.filter(id=>id!=='random_features').sort());
 for(const id of corpusSkillBindings.profiles.hiv.hypothesis)assert.equal(await hyp.locator(`option[value="${id}"]`).count(),0);
 await dialog.getByRole('button',{name:'Next',exact:true}).click();
 await dialog.getByRole('button',{name:'Next',exact:true}).click();
 await dialog.getByText('Agent-configured selected model',{exact:true}).waitFor();
 assert.equal(await dialog.getByRole('combobox',{name:'ML model',exact:true}).count(),0);
 assert.equal(await dialog.getByRole('spinbutton',{name:'Hyperparameter candidates',exact:true}).count(),0);
 await dialog.getByRole('button',{name:'Next',exact:true}).click();
 await dialog.getByRole('button',{name:'Next',exact:true}).click();
 const report=dialog.getByRole('combobox',{name:'Explanation skill',exact:true});
 assert.equal(await report.inputValue(),'shared-hiv');
 assert.deepEqual((await report.locator('option').evaluateAll(options=>options.map(o=>o.value).filter(Boolean))).sort(),['shared-addiction','shared-hiv']);
 assert.equal(await report.locator('option[value="shared-heart-failure-cardiovascular"]').count(),0);
 console.log('HIV and HeartFailure hide Random even with an older server catalog; switching updates target and skills; source-bound skill menus remain compatible. Mocked HTTP, no execution.');
} finally {await browser.close();}
