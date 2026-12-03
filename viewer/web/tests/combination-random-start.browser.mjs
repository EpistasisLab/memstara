// The browser locates "Experiments" and "All Combinations" while checking this interaction.
// Requests matching **/control/** or **/api/** are intercepted here; inspect the route handlers
// for the responses seen by the page.
import {preparedInputs,fixtureSkillId} from './current-research.fixture.mjs';
import {chromium,expect} from '@playwright/test';
import assert from 'node:assert/strict';
// All requests are mocked; no real pipeline or paid model run.
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
try {
 for(const width of [1440,390]) for(const theme of ['light','dark']) {
  const page=await browser.newPage({viewport:{width,height:1000}});page.setDefaultTimeout(20000);
  await page.addInitScript(()=>localStorage.setItem('memstara-draft-v1',JSON.stringify({stage_models:{non_explanation_agents:{provider:'openai',model:'qwen-old'},explanation_agent:{provider:'azure_foundry',model:'sonnet-old'}}})));
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  const roles=['hypothesis','data','ml','interpreter','report'],counts=[2,3,2,2,1];
  const skills=roles.flatMap((stage,i)=>Array.from({length:counts[i]},(_,n)=>({id:fixtureSkillId(stage,n),stage,title:`${stage} flavor ${n+1}`,hash:`${stage}-${n}`,content:'# Fixture',description:'Test instructions',source:'fixture'})));
  let rows=[],posted,runPosts=0;
  await page.route('**/control/**',async route=>{
   const url=new URL(route.request().url()),path=url.pathname;
   if(path==='/control/research-inputs')return route.fulfill({json:preparedInputs});
   if(path==='/control/playbooks')return route.fulfill({json:{catalog:skills,playbooks:skills.map(s=>s.id),stages:roles,references:[],max_hypotheses:4}});
   if(path==='/control/skills')return route.fulfill({json:{skills:[]}});
   if(path==='/control/pipelines') {
    if(route.request().method()==='GET')return route.fulfill({json:{pipelines:rows}});
    posted=route.request().postDataJSON();assert.equal(posted.action,'add');for(const key of ['provider','model','stage_models'])assert.equal(Object.hasOwn(posted.configuration,key),false);
    const item={id:'fixture-design',number:1,name:posted.name,configuration:posted.configuration};rows=[{...item,running:null,latest:null,progress:{}}];return route.fulfill({json:item});
   }
   if(path.endsWith('/combinations')) {
    const loop=Number(url.searchParams.get('loop')),combination=(22+loop-1)%24+1;let rest=combination-1;const agents=[];
    for(let i=4;i>=0;i--){agents.unshift({...skills.filter(s=>s.stage===roles[i])[rest%counts[i]]});rest=Math.floor(rest/counts[i]);}
    return route.fulfill({json:{run_tag:'frozen',total_loops:10,planned:{combination,repetition:1,start_combination:23,selection_policy:'random_start_then_cycle_v1',agents},calls:[]}});
   }
   if(path==='/control/runs'&&route.request().method()==='POST')runPosts++;
   return route.fulfill({json:{}});
  });
  await page.route('**/api/**',r=>r.fulfill({status:503,json:{error:'Fixture'}}));
  await page.goto(process.env.MEMSTARA_TEST_URL||'http://127.0.0.1:4175');await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
  await page.getByRole('navigation').getByRole('button',{name:'Experiments',exact:true}).first().click();await page.getByRole('button',{name:/Add experiment/i}).click();
  const dialog=page.getByRole('dialog',{name:'All Combinations',exact:true});await dialog.getByRole('button',{name:'Use CI dataset',exact:true}).click();await dialog.getByRole('button',{name:'Choose skills'}).click();
  const labels=['Hypothesis','Data','Machine learning','Interpretation','Explanation'];
  for(const [i,role] of roles.entries()){
   await dialog.getByRole('heading',{name:i===1?'Data settings':labels[i]+' skills',exact:true}).waitFor();
   const forward=dialog.getByRole('button',{name:i===4?'Review plan':'Next: '+labels[i+1],exact:true});
   assert(!(await forward.isDisabled()),'Default role must advance');
   await dialog.locator('.comb-skill-card input').first().waitFor({state:'visible'});
   for(const box of await dialog.locator('.comb-skill-card input').all())await box.check();
   assert(!(await forward.isDisabled()),'Selected role must advance');
   for(const box of await dialog.locator('.comb-skill-card input').all())await box.uncheck();
   assert.equal(await forward.isDisabled(),false);
   if(role==='data')await dialog.getByRole('radio',{name:'Use data skills',exact:true}).check();
   for(const box of await dialog.locator('.comb-skill-card input').all())await box.check();
   if(i<4){
    await forward.click();await dialog.getByRole('heading',{name:i===0?'Data settings':labels[i+1]+' skills',exact:true}).waitFor();
    await dialog.getByRole('button',{name:'Back',exact:true}).click();
    await dialog.locator('.comb-skill-card input').first().waitFor({state:'visible'});
    for(const box of await dialog.locator('.comb-skill-card input').all())assert(await box.isChecked());
    await forward.click();
   }
  }
  await dialog.getByRole('button',{name:'Review plan'}).click();await dialog.getByLabel('Name',{exact:true}).fill('Random capped exploration');
  const maximum=dialog.getByLabel('Replicates per pipeline',{exact:true});assert.equal(await maximum.inputValue(),'1');
  const consent=dialog.getByRole('checkbox',{name:/I reviewed/}),create=dialog.getByRole('button',{name:'Create combination design'});
  for(const invalid of ['0','10001','1.5','']){await maximum.fill(invalid);await consent.check();assert(await create.isDisabled());}
  await maximum.fill('10');await consent.check();await expect(dialog.getByRole('checkbox',{name:/Random Start/})).toHaveCount(0);
  await consent.check();assert(!(await create.isDisabled()));assert.match(await dialog.innerText(),/240 total runs/);
  assert(await dialog.evaluate(e=>e.scrollWidth<=e.clientWidth+2));await dialog.screenshot({path:`/tmp/random-start-${width}-${theme}.png`});
  await create.click();await dialog.waitFor({state:'hidden'});await page.getByRole('navigation').getByRole('button',{name:'Experiments',exact:true}).first().click();
  assert.equal(posted.configuration.combination_random_start,false);assert.equal(posted.configuration.combination_max_loops,null);assert.equal(posted.configuration.combination_repetitions,10);assert.equal(posted.configuration.waves,240);assert.equal(posted.configuration.continuous,false);assert.equal(runPosts,0);
  rows[0].latest={run_tag:'frozen',exit_code:0,configuration:{waves:10}};await page.reload();await page.getByRole('navigation').getByRole('button',{name:'Experiments',exact:true}).first().click();
  const studio=page.getByRole('region',{name:'Combination design',exact:true});await studio.waitFor();
  await page.getByText('Pipeline 23 · Replicate 1 · Latest execution',{exact:true}).waitFor();
  await expect(studio.locator('.cf-desk.is-selected').filter({hasText:'SHAP Interpretation'})).toHaveCount(1);
  rows[0].progress={iteration:2};await page.getByText('Pipeline 24 · Replicate 1 · Latest execution',{exact:true}).waitFor();
  await expect(studio.locator('.cf-desk.is-selected').filter({hasText:'LIME Interpretation'})).toHaveCount(1);
  assert.equal(await page.getByRole('button',{name:'Loop explorer',exact:true}).count(),0);
  assert.equal(await studio.getByRole('spinbutton',{name:'Combination Loop',exact:true}).count(),0);assert.deepEqual(errors,[]);assert.equal(runPosts,0);
  console.log(JSON.stringify({width,theme,limits:'pass',randomStartRemoved:'pass',frozenCurrentLoop:'pass',noRunOnCreate:'pass'}));await page.close();
 }
} finally {await browser.close();}
