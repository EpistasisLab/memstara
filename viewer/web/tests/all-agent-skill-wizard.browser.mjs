// The browser locates "Experiments" and "Use CI dataset" while checking this interaction.
// Requests matching **/api/** or **/control/** are intercepted here; inspect the route handlers
// for the responses seen by the page.
import {corpusSkillBindings} from './corpus-skill-bindings.fixture.mjs';
import {preparedInputs,fixtureSkillId} from './current-research.fixture.mjs';
import {openBuildModeFixture} from './build-mode.fixture.mjs';
// Mock every API write and generation: exercise UI contracts without paid model calls.
import {chromium, expect} from '@playwright/test';
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
const roles=['hypothesis','data','ml','interpreter','report'];
const labels=['Hypothesis','Data','Machine learning','Interpretation','Explanation'];
try {
 for(const mode of ['Selected Pipelines','All Combinations']) {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[],calls=[],saves=[];
  page.on('pageerror',e=>errors.push(e.message));
  let releaseModels;
  const inputs=structuredClone(preparedInputs);
  const bindings={...corpusSkillBindings,research:{'ci-data':'heart_failure'}};
  if(mode==='All Combinations')inputs.inputs[0].configuration.knowledge_mode='okf';
  let catalog=roles.map(stage=>({id:stage==='hypothesis'&&mode==='All Combinations'?'heart-failure-cardiovascular':fixtureSkillId(stage),stage,title:stage,content:'# Default',hash:stage,source:'Default'}));
  await page.route('**/api/**',r=>r.fulfill({status:503,json:{error:'Offline fixture'}}));
  await page.route('**/control/**',async r=>{
   const url=new URL(r.request().url());const path=url.pathname;
   if(path==='/control/model-defaults')return r.fulfill({json:{profiles:[],current_allowed:true,setup_required:false,source:'saved_connection',connection:{id:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',provider:'azure_foundry',model:'selected-model',api_base:'https://example.services.ai.azure.com/anthropic'}}});
  if(path==='/control/research-inputs')return r.fulfill({json:inputs});
   if(path==='/control/pipelines')return r.fulfill({json:{pipelines:[]}});
if(path==='/control/skills')return r.fulfill({json:{skills:[]}});
   if(path==='/control/skill-drafts/models'){
    if(mode==='All Combinations'&&url.searchParams.get('model_connection_id')!=='bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb')throw Error('Experiment connection not passed to model lookup');
    await new Promise(resolve=>{releaseModels=resolve;});
    return r.fulfill({json:{model_connection_id:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',agents:Object.fromEntries(['question','hypothesis','data','ml','interpretation','explanation'].map(role=>[role,{provider:'azure_foundry',model:'selected-model'}]))}});
   }
   if(path==='/control/skill-drafts'){calls.push(r.request().postDataJSON());return r.fulfill({status:202,json:{id:String(calls.length),status:'generating'}});}
   if(path.startsWith('/control/skill-drafts/'))return r.fulfill({json:{status:'ready',content:'# Draft',model:'selected-model',provider:'azure_foundry'}});
   if(path==='/control/playbooks'){
    if(r.request().method()==='GET')return r.fulfill({json:{catalog,playbooks:catalog.map(s=>s.id),stages:roles,references:[],corpus_skill_bindings:bindings}});
    const q=r.request().postDataJSON();saves.push(q);let title=q.display_name||q.name;let suffix=2;while(catalog.some(s=>s.stage===q.stage&&s.title===title))title=`${q.display_name} (${suffix++})`;const skill={...q,id:'user-'+q.stage+'-'+saves.length,title,hash:'hash-'+saves.length,source:'User'};catalog.push(skill);return r.fulfill({json:skill});
   }
   if(r.request().method()!=='GET')throw Error('Unexpected mutation '+path);
   return r.fulfill({json:{}});
  });
  const base=process.env.MEMSTARA_TEST_URL||'http://127.0.0.1:8070';
  const dist=new URL('../dist/',import.meta.url);
  await page.route(base+'/',r=>r.fulfill({path:new URL('index.html',dist).pathname,contentType:'text/html'}));
  await page.route('**/assets/**',r=>{const name=new URL(r.request().url()).pathname.split('/').at(-1);return r.fulfill({path:new URL('assets/'+name,dist).pathname,contentType:name.endsWith('.css')?'text/css':'application/javascript'});});
  await page.goto(base);await page.getByRole('navigation').getByRole('button',{name:'Experiments',exact:true}).first().click();await page.getByRole('button',{name:/Add experiment/i,exact:true}).click();await openBuildModeFixture(page,mode);
  const d=page.getByRole('dialog',{name:mode==='Selected Pipelines'?'Create a pipeline':'All Combinations',exact:true});
  await d.getByRole('button',{name:'Use CI dataset',exact:true}).click();
if(mode==='Selected Pipelines'){await d.getByRole('checkbox',{name:/Use .* for this pipeline/}).check();await d.getByRole('button',{name:'Next',exact:true}).click();}
  else await d.getByRole('button',{name:'Choose skills',exact:true}).click();
  for(let i=0;i<roles.length;i++) {
   if(mode==='All Combinations'){
    await d.getByRole('navigation',{name:'Agent roles'}).getByRole('button',{name:new RegExp('^'+labels[i])}).click();
    {await d.getByLabel('Search skills').fill('unmatched old search');await d.getByRole('button',{name:/^Create with AI/}).click();}
   }

   if(mode==='Selected Pipelines')await d.getByRole('button',{name:'Create a skill with AI',exact:true}).click();
   else await expect(d.getByRole('button',{name:'Create a skill with AI',exact:true})).toHaveCount(0);
   const assistant=d.locator('.hypothesis-skill-wizard:visible');
   await expect(assistant.getByLabel('Generation model / deployment')).toBeDisabled();
   await expect.poll(()=>typeof releaseModels).toBe('function');
   releaseModels();releaseModels=undefined;
   await expect(assistant.getByLabel('Generation model / deployment')).toBeEnabled();
   for(const input of await assistant.locator('fieldset').first().locator('textarea').all())await input.fill('General research priorities');
   await expect(assistant.getByLabel('Generation model / deployment')).toHaveValue('selected-model');
   await expect(assistant.getByLabel('Generation model / deployment')).not.toBeEditable();
   const policy=i===1?'data_balanced_stratified':i===2?'ml_xgboost':undefined;
   if(policy)await assistant.getByRole('combobox',{name:i===1?'Data split for this skill':'ML algorithm for this skill'}).selectOption(policy);
   await assistant.getByRole('button',{name:'Generate skill draft',exact:true}).click();
   await expect(assistant.getByLabel('Generated Markdown skill')).toHaveValue('# Draft');
   const save=assistant.getByRole('button',{name:mode==='Selected Pipelines'?'Save and select for this pipeline':'Save and add to combinations'});
   await expect(save).toBeDisabled();await expect(assistant.getByLabel('Skill name',{exact:true})).toHaveValue('');await assistant.getByLabel('Skill name',{exact:true}).fill('Clinical 연구 '+roles[i]);
   await assistant.getByLabel('Generated Markdown skill').fill('# Edited '+roles[i]);
   await assistant.getByRole('checkbox',{name:'I reviewed these instructions and want to use this skill.'}).check();await save.click();await expect(assistant.getByText(/^Saved to Skill library as/)).toBeVisible();await expect(save).toBeDisabled();
   if(calls.at(-1).model_connection_id!=='bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'||calls.at(-1).base_skill!==policy||saves.at(-1).base_skill!==policy)throw Error('Model connection or execution policy was not preserved');
   if(calls.at(-1).stage!==roles[i]||saves.at(-1).stage!==roles[i]||calls.at(-1).model!=='selected-model'||saves.at(-1).content!=='# Edited '+roles[i])throw Error(JSON.stringify({role:roles[i],call:calls.at(-1),save:saves.at(-1)}));
   if(mode==='Selected Pipelines')await expect(d.getByRole('combobox',{name:labels[i]+' skill',exact:true})).toHaveValue('user-'+roles[i]+'-'+saves.length);
   else {
    await expect(d.locator('.comb-skill-card').filter({hasText:'Clinical 연구 '+roles[i]}).locator('input[type=checkbox]')).toBeChecked();await expect(d.locator('.comb-selected-skills')).toHaveCount(0);
    await assistant.getByRole('button',{name:new RegExp('^Create another')}).click();await assistant.getByRole('button',{name:'Generate skill draft',exact:true}).click();
    await expect(assistant.getByLabel('Generated Markdown skill')).toHaveValue('# Draft');await assistant.getByLabel('Skill name',{exact:true}).fill('Clinical 연구 '+roles[i]);
    await assistant.getByRole('checkbox',{name:'I reviewed these instructions and want to use this skill.'}).check();await save.click();await expect(assistant.getByText(/^Saved to Skill library as/)).toBeVisible();await expect(save).toBeDisabled();
    await expect(d.locator('.comb-skill-card').filter({hasText:'Clinical 연구 '+roles[i]+' (2)'}).locator('input[type=checkbox]')).toBeChecked();await expect(d.locator('.comb-selected-skills')).toHaveCount(0);
    await expect(assistant.getByText(/^Saved to Skill library as/)).toContainText('Clinical 연구 '+roles[i]+' (2)');
    await d.getByRole('button',{name:'Skill library',exact:true}).click();
    await expect(d.locator('.comb-skill-card strong').filter({hasText:'Clinical 연구 '+roles[i]+' (2)'})).toBeVisible();
    if(saves.at(-1).stage!==roles[i])throw Error('Second skill role mismatch');
   }
   if(mode==='All Combinations'&&i>=3){
    await d.getByRole('button',{name:'Upload or write',exact:true}).click();
    await d.getByLabel('Custom skill Markdown file').setInputFiles({name:roles[i]+'-uploaded.md',mimeType:'text/markdown',buffer:Buffer.from('# Uploaded '+roles[i])});
    await expect(d.getByText(roles[i]+'-uploaded.md · Uploaded to your skill library.')).toBeVisible();
    if(saves.at(-1).stage!==roles[i]||saves.at(-1).content!=='# Uploaded '+roles[i])throw Error('Upload role/content mismatch');
    await d.getByText('Write a custom skill',{exact:true}).click();
    await d.getByLabel('New skill name').fill(roles[i]+'-written');
    await d.getByLabel('New skill instructions').fill('# Written '+roles[i]);
    await d.getByRole('button',{name:'Save and select skill',exact:true}).click();
    await expect(d.getByText('Saved and selected. Apply the agent settings or finish creating the pipeline.',{exact:true})).toBeVisible();
    if(saves.at(-1).stage!==roles[i]||saves.at(-1).content!=='# Written '+roles[i])throw Error('Written role/content mismatch');
    await d.getByRole('button',{name:'Skill library',exact:true}).click();
    for(const name of [roles[i]+'-uploaded',roles[i]+'-written'])await expect(d.locator('.comb-skill-card').filter({hasText:name}).locator('input[type=checkbox]')).toBeChecked();
   }
   for(const theme of ['light','dark'])for(const width of [1440,390,320]){
    await page.setViewportSize({width,height:900});await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
    const v=await d.evaluate(el=>{const f=el.querySelector('footer,.comb-footer').getBoundingClientRect();const nav=el.querySelector('.comb-roles');return {overflow:el.scrollWidth>el.clientWidth+2,footer:f.bottom<=innerHeight,navGrid:!nav||innerWidth>640||getComputedStyle(nav).display==='grid'};});
    if(v.overflow||!v.footer||!v.navGrid)throw Error(JSON.stringify({mode,i,width,theme,v}));
   }
   if(i===4)await page.screenshot({path:'/tmp/all-agent-skills-'+(mode==='Selected Pipelines'?'selected':'combinations')+'.png'});
   await page.setViewportSize({width:1440,height:1000});
   if(mode==='Selected Pipelines')await d.getByRole('button',{name:'Next',exact:true}).click();
  }
  if(mode==='Selected Pipelines')await expect(d.getByRole('textbox',{name:'Pipeline name',exact:true})).toBeVisible();
  if(mode==='All Combinations'){
   await d.getByRole('button',{name:'Close pipeline details',exact:true}).click();
   await page.getByRole('button',{name:/Add experiment/i,exact:true}).click();
   await d.getByRole('button',{name:'Use CI dataset',exact:true}).click();
   await d.getByRole('button',{name:'Choose skills',exact:true}).click();
   await expect(d.locator('.comb-skill-card strong').filter({hasText:'Clinical 연구 hypothesis (2)'})).toBeVisible();
   await expect(d.getByLabel('Search skills')).toHaveValue('');
  }
  if(errors.length)throw Error(errors.join('\n'));
  console.log(JSON.stringify({mode,editableRoles:5,suppliedOnlyRoles:0,generations:calls.length,saves:saves.length,responsiveChecks:30,errors}));
  await page.unrouteAll({behavior:'ignoreErrors'});await page.close();
 }
}finally{await browser.close();}
