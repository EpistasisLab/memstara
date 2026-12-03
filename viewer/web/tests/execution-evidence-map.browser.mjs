// The browser locates "Fixture study" and "match_concepts" while checking this interaction.
// Requests matching **/api/** are intercepted here; inspect the route handlers for the responses
// seen by the page.
import {expect} from '@playwright/test';
import assert from 'node:assert/strict';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser=await launchResponsiveBrowser();
const base=process.env.MEMSTARA_FIXTURE_URL||'http://127.0.0.1:4297';
try{
 for(const width of [1440,390]){
 const page=await browser.newPage({viewport:{width,height:1000}}),writes=[],errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',async route=>{
  const u=new URL(route.request().url());if(route.request().method()!=='GET')writes.push(route.request().method());
  const run=u.searchParams.get('run_id'),tag=u.searchParams.get('run_tag');
  const detail=u.searchParams.get('detail')==='true';
  if(u.pathname.endsWith('/catalog'))return route.fulfill({json:{experiments:[{name:'Fixture study',run_tag:'fixture'}]}});
  if(u.pathname.endsWith('/generation-results'))return route.fulfill({json:{run_tag:tag,run_tags:['fixture']}});
  if(u.pathname.endsWith('/continuation-events'))return route.fulfill({json:{run_tag:tag,total:0,next_offset:null,events:[]}});
  if(u.pathname.endsWith('/execution'))return route.fulfill({json:{run_tag:tag,calls:[{run_id:'hyp',stage:'hypothesis0',loop:1,pipeline_number:1,replicate_number:1,status:'completed',skill:{title:'Fixture OKF skill'}},{run_id:'data',stage:'data',loop:1,pipeline_number:1,replicate_number:1,status:'completed'}]}});
  if(u.pathname.endsWith('/call'))return route.fulfill({json:{run_tag:tag,run_id:run,record:{input:run==='hyp'?'Assigned question: recorded concept':'Prepared task: selected column',config_snapshot:{system_prompt:'Frozen skill and common role'},output:run==='hyp'?'Saved task 42':'Saved data reference'}}});
  if(u.pathname.endsWith('/steps'))return route.fulfill({json:{run_tag:tag,run_id:run,next_offset:null,steps:run==='hyp'?[{id:'step-1',sequence:1,phase:'act',...(detail?{tool_call:{tool_name:'match_concepts',arguments:{concepts:['recorded concept']},result:{candidates:[{column:'FEATURE_A',score:.91}],retrieval_id:'retrieval-1'}}}:{})}]:[]}});
  if(u.pathname.endsWith('/request-events'))return route.fulfill({json:{run_tag:tag,run_id:run,coverage:'recorded_events_only',next_offset:null,events:run==='hyp'?[{offset:0,event:{event:'input_saved'},...(detail?{receipts:{input_evidence:{status:'verified',record:{payload:{messages:[{role:'user',content:'Actual model request for recorded concept'}]}}},failure_evidence:{status:'unavailable_or_invalid',record:null}}}:{})}]:[]}});
  return route.fulfill({status:404,json:{detail:'Unexpected fixture route'}});
 });
 await page.goto(base+'/developer.html?file=viewer%2Fweb%2Fsrc%2FApp.tsx&view=overview');
 await expect(page.getByRole('heading',{name:'Trace one real execution'})).toBeVisible();
 await page.getByLabel('Experiment',{exact:true}).selectOption('fixture');
 const map=page.getByRole('region',{name:'Actual execution evidence map'});
 await expect(map).toBeVisible();
 await expect(page.locator('.replay-raw-details')).not.toHaveAttribute('open','');
 const journey=page.getByRole('navigation',{name:'Evidence journey'});
 await expect(journey.getByRole('button')).toHaveCount(8);
 await expect(map.getByText('Assigned question: recorded concept',{exact:true})).toBeVisible();
 await journey.getByRole('button',{name:/What instructions/}).click();
 await expect(map.getByText('system_prompt',{exact:true})).toBeVisible();
 await journey.getByRole('button',{name:/What reached the model/}).click();
 await expect(map.getByText(/Not available in this selected record/).first()).toBeVisible();
 await map.getByRole('button',{name:'Request: input_saved',exact:true}).click();
 await expect(map.getByText('input_evidence',{exact:true})).toBeVisible();
 await map.getByText('input_evidence',{exact:true}).click();
 await expect(map.getByText(/Actual model request for recorded concept/).first()).toBeVisible();
 await map.getByRole('button',{name:'Step 1: act',exact:true}).click();
 await expect(journey.getByRole('button',{name:/Which tool/})).toContainText('match_concepts');
 await expect(map.getByText(/recorded concept/, {exact:false}).first()).toBeVisible();
 await journey.getByRole('button',{name:/What came back/}).click();
 await map.getByText('candidates',{exact:true}).click();
 await expect(map.getByText(/FEATURE_A/)).toBeVisible();
 await expect(map.getByText(/0.91/)).toBeVisible();
 await journey.getByRole('button',{name:/Who runs this/}).click();
 await expect(map.getByRole('link',{name:/match_concepts/})).toHaveAttribute('href',/mcp_servers%2Fmatcher.py/);
 await journey.getByRole('button',{name:/next invocation receive/}).click();
 await expect(map.getByText(/Not available in this selected record/).first()).toBeVisible();
 await page.getByRole('button',{name:'Next event',exact:true}).click(); // request, depending on archive ordering
 // Playback is visual and inspecting a stop pauses it.
 await page.getByRole('button',{name:'Play records',exact:true}).click();
 await expect(map).toHaveClass(/is-playing/);
 await journey.getByRole('button',{name:/assigned task/}).click();
 await expect(page.getByRole('button',{name:'Play records',exact:true})).toBeVisible();
 await page.evaluate(()=>document.documentElement.setAttribute('data-theme','dark'));
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await page.screenshot({path:`.private-tmp/evidence-map-${width}.png`,fullPage:true});
 await page.emulateMedia({reducedMotion:'reduce'});
 assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);await page.close();
 }
 console.log('PASS actual evidence map: overview, exact prompt/tool/result, missing receipts, source links, playback pause, dark/mobile, read only');
}finally{await browser.close();}
