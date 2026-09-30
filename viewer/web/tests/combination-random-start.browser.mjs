import {chromium} from '@playwright/test';
import assert from 'node:assert/strict';
// All requests are mocked; no real pipeline or paid model run.
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
try {
 for(const width of [1440,390]) for(const theme of ['light','dark']) {
  const page=await browser.newPage({viewport:{width,height:1000}});page.setDefaultTimeout(20000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  const roles=['hypothesis','interpreter','report'],counts=[2,1,1];
  const skills=roles.flatMap((stage,i)=>Array.from({length:counts[i]},(_,n)=>({id:`${stage}_${n}`,stage,title:`${stage} flavor ${n+1}`,hash:`${stage}-${n}`,content:'# Fixture',description:'Test instructions',source:'fixture'})));
  let rows=[],posted,runPosts=0;
  await page.route('**/control/**',async route=>{
   const url=new URL(route.request().url()),path=url.pathname;
   if(path==='/control/playbooks')return route.fulfill({json:{catalog:skills,playbooks:skills.map(s=>s.id),stages:roles,references:[],max_hypotheses:4}});
   if(path==='/control/skills')return route.fulfill({json:{skills:[]}});
   if(path==='/control/pipelines') {
    if(route.request().method()==='GET')return route.fulfill({json:{pipelines:rows}});
    posted=route.request().postDataJSON();assert.equal(posted.action,'add');
    const item={id:'fixture-design',number:1,name:posted.name,configuration:posted.configuration};rows=[{...item,running:null,latest:null,progress:{}}];return route.fulfill({json:item});
   }
   if(path.endsWith('/combinations')) {
    const loop=Number(url.searchParams.get('loop')),combination=(1+loop-1)%2+1;let rest=combination-1;const agents=[];
    for(let i=roles.length-1;i>=0;i--){agents.unshift({...skills.filter(s=>s.stage===roles[i])[rest%counts[i]]});rest=Math.floor(rest/counts[i]);}
    return route.fulfill({json:{run_tag:'frozen',total_loops:10,planned:{combination,repetition:1,start_combination:2,selection_policy:'random_start_then_cycle_v1',agents},calls:[]}});
   }
   if(path==='/control/runs'&&route.request().method()==='POST')runPosts++;
   return route.fulfill({json:{}});
  });
  await page.route('**/api/**',r=>r.fulfill({status:503,json:{error:'Fixture'}}));
  await page.goto(process.env.MEMSTARA_TEST_URL||'http://127.0.0.1:4175');await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
  await page.getByRole('button',{name:/Add pipeline/i}).click();await page.getByRole('button',{name:'Advanced',exact:true}).click();await page.getByRole('button',{name:/Hypothesis specialties/}).click();
  const dialog=page.getByRole('dialog',{name:'Hypothesis specialties',exact:true});await dialog.getByRole('button',{name:'Choose skills'}).click();
  const labels=['Hypothesis','Interpretation','Explanation'];
  for(const [i,role] of roles.entries()){
   await dialog.getByRole('heading',{name:labels[i]+' skills',exact:true}).waitFor();
   const forward=dialog.getByRole('button',{name:i===roles.length-1?'Review plan':'Next: '+labels[i+1],exact:true});
   assert(await forward.isDisabled(),'Empty role must not advance');
   const choices=skills.filter(s=>s.stage===role);
   await dialog.locator('.comb-skill-picker > summary').click();
   for(const skill of choices)await dialog.getByRole(role==='hypothesis'?'checkbox':'radio',{name:new RegExp(skill.title)}).check();
   assert(!(await forward.isDisabled()),'Selected role must advance');
   for(const skill of choices)await dialog.getByRole('button',{name:'Remove '+skill.title,exact:true}).click();
   assert(await forward.isDisabled(),'Removing all choices must disable Next');
   for(const skill of choices)await dialog.getByRole(role==='hypothesis'?'checkbox':'radio',{name:new RegExp(skill.title)}).check();
   if(i<roles.length-1){
    await forward.click();await dialog.getByRole('heading',{name:labels[i+1]+' skills',exact:true}).waitFor();
    await dialog.getByRole('button',{name:'Back',exact:true}).click();
    await dialog.locator('.comb-skill-picker > summary').click();
    for(const skill of choices)assert(await dialog.getByRole(role==='hypothesis'?'checkbox':'radio',{name:new RegExp(skill.title)}).isChecked());
    await forward.click();
   }
  }
  await dialog.getByRole('button',{name:'Review plan'}).click();await dialog.getByLabel('Name',{exact:true}).fill('Random capped exploration');
  const maximum=dialog.getByLabel('Maximum Loops per execution',{exact:true});assert.equal(await maximum.inputValue(),'10');
  const consent=dialog.getByRole('checkbox',{name:/I reviewed/}),create=dialog.getByRole('button',{name:'Create specialty pipeline'});
  for(const invalid of ['0','10001','1.5','']){await maximum.fill(invalid);await consent.check();assert(await create.isDisabled());}
  await maximum.fill('10');await consent.check();await dialog.getByRole('checkbox',{name:/Random Start/}).check();assert(await create.isDisabled());
  await consent.check();assert(!(await create.isDisabled()));assert.match(await dialog.innerText(),/Specialties repeat after one full cycle/);
  assert(await dialog.evaluate(e=>e.scrollWidth<=e.clientWidth+2));await dialog.screenshot({path:`/tmp/random-start-${width}-${theme}.png`});
  await create.click();await dialog.waitFor({state:'hidden'});
  assert.equal(posted.configuration.combination_random_start,true);assert.equal(posted.configuration.combination_max_loops,10);assert.equal(posted.configuration.waves,10);assert.equal(posted.configuration.continuous,false);assert.equal(runPosts,0);
  rows[0].latest={run_tag:'frozen',exit_code:0,configuration:{waves:10}};await page.reload();
  const studio=page.getByRole('region',{name:'Specialty design',exact:true});await studio.waitFor();await page.getByRole('button',{name:'Specialty schedule and map guide',exact:true}).click();assert.equal(await page.getByRole('dialog').locator('dt').filter({hasText:'Maximum Loops'}).locator('xpath=following-sibling::dd[1]').innerText(),'10');await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Loop explorer',exact:true}).click();await studio.getByText('Specialty 2 · cycle 1 · Random start: 2',{exact:true}).waitFor();
  await studio.getByRole('button',{name:'Next specialty Loop',exact:true}).click();await studio.getByText('Specialty 1 · cycle 1 · Random start: 2',{exact:true}).waitFor();
  assert.equal(await studio.getByRole('spinbutton',{name:'Specialty Loop',exact:true}).getAttribute('max'),'10');assert.deepEqual(errors,[]);assert.equal(runPosts,0);
  console.log(JSON.stringify({width,theme,limits:'pass',savedRandomStart:'pass',frozenHistory:'pass',noRunOnCreate:'pass'}));await page.close();
 }
} finally {await browser.close();}
