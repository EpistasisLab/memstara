import {chromium} from '@playwright/test';
import assert from 'node:assert/strict';
// All requests are mocked; no real pipeline or paid model run.
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
try {
 for(const width of [1440,390]) for(const theme of ['light','dark']) {
  const page=await browser.newPage({viewport:{width,height:1000}});page.setDefaultTimeout(20000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  const roles=['hypothesis','interpreter','report'],counts=[2,2,2];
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
   const offered=skills.filter(s=>s.stage===role);
   const choices=role==='hypothesis'?offered:offered.slice(-1);
   await dialog.locator('.comb-skill-picker > summary').click();
   // Hold a passive help popover over the checkbox to reproduce the CI obstruction
   // without depending on hover timers or automatic scrolling between controls.
   if(i===0){
    const first=dialog.getByRole('checkbox',{name:new RegExp(choices[0].title)});
    await first.scrollIntoViewIfNeeded();
    await first.evaluate(input=>{
     const r=input.getBoundingClientRect(),tip=document.createElement('div');
     tip.id='selection-help-fixture';tip.className='interface-context-help';
     tip.setAttribute('role','tooltip');tip.setAttribute('popover','manual');
     tip.textContent='Selection help remains visible while choosing a skill.';
     Object.assign(tip.style,{left:`${r.left-4}px`,top:`${r.top-4}px`,width:'220px',height:'80px'});
     input.closest('dialog').append(tip);tip.showPopover();
    });
   }
   for(const skill of choices)await dialog.getByRole(role==='hypothesis'?'checkbox':'radio',{name:new RegExp(skill.title)}).check();
   await page.locator('#selection-help-fixture').evaluateAll(elements=>elements.forEach(e=>e.remove()));
   if(role!=='hypothesis'){
    await dialog.getByRole('radio',{name:new RegExp(offered[0].title)}).check();
    assert.equal(await dialog.locator('.comb-selected-skills > span').count(),1,'Only one downstream skill');
    await dialog.getByRole('radio',{name:new RegExp(choices[0].title)}).check();
    assert.equal(await dialog.locator('.comb-selected-skills > span').count(),1,'Replacement must not append a skill');
   }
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
  await dialog.getByRole('button',{name:'Review plan'}).click();
  await dialog.getByRole('heading',{name:'Review before creating'}).waitFor();
  assert(await dialog.evaluate(e=>e.scrollWidth<=e.clientWidth+2));
  assert.deepEqual(errors,[]);assert.equal(runPosts,0);
  console.log(JSON.stringify({width,theme,stepNavigation:'pass',selectionRetained:'pass',noRun:'pass'}));await page.close();
 }
} finally {await browser.close();}
