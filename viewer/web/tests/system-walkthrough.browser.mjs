// The browser locates "System workflow" and "No Knowledge" while checking this interaction.
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
const base=process.env.MEMSTARA_FIXTURE_URL||'http://127.0.0.1:4297';
const browser=await chromium.launch({headless:true});
try {
 for(const width of [1440,390]) {
  const p=await browser.newPage({viewport:{width,height:1000}});const errors=[],api=[];
  p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/'))api.push(r.url());});
  await p.goto(base+'/developer.html?file=viewer%2Fweb%2Fsrc%2FApp.tsx&view=walkthrough');
  await p.getByRole('heading',{name:'Architecture reference. Not an execution trace.'}).waitFor();
  assert.equal(await p.getByLabel('Source explorer',{exact:true}).count(),0);
  const buttons=p.getByRole('list',{name:'System workflow'}).getByRole('button');assert.equal(await buttons.count(),10);
  for(let i=0;i<10;i++){await buttons.nth(i).click();assert.equal(await buttons.nth(i).getAttribute('aria-current'),'step');assert.ok(await p.getByLabel('Animated script walkthrough').isVisible());}
  await buttons.nth(2).click();await p.getByText('Developer details: prompts, tools, inputs and outputs',{exact:true}).click();assert.match(await p.locator('.tour-condition').innerText(),/okf_browse/);
  await p.getByRole('button',{name:'No Knowledge',exact:true}).click();assert.match(await p.locator('.tour-condition').innerText(),/Do not retrieve OKF or inspect CSV/);
  await buttons.nth(4).click();assert.match(await p.locator('.tour-condition').innerText(),/same semantic matcher/);
  await p.getByText('What if this step fails or needs review?',{exact:true}).click();assert.ok(await p.getByText('Record issue + reason',{exact:true}).isVisible());
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'horizontal overflow');
  if(process.env.MEMSTARA_SCREENSHOT_DIR){await p.evaluate(()=>scrollTo(0,0));await p.screenshot({path:process.env.MEMSTARA_SCREENSHOT_DIR+`/system-tour-${width}.png`,fullPage:true});}
  await p.getByRole('button',{name:'Restart walkthrough'}).click();
  await p.clock.install();await p.getByRole('button',{name:'Play walkthrough'}).click();await p.clock.runFor(2500);assert.ok(await p.locator('.movie-stage').evaluate(el=>el.classList.contains('phase-1')));await p.clock.runFor(6700);
  assert.equal(await buttons.nth(1).getAttribute('aria-current'),'step');
  await p.getByRole('button',{name:'Pause walkthrough'}).click();await p.clock.runFor(9500);assert.equal(await buttons.nth(1).getAttribute('aria-current'),'step');
  await p.emulateMedia({reducedMotion:'reduce'});await p.waitForFunction(()=>document.querySelector('[aria-label="Play walkthrough"]')?.disabled);assert.ok(await p.getByRole('button',{name:'Play walkthrough'}).isDisabled());
  await p.getByRole('button',{name:'Next',exact:true}).click();assert.equal(await buttons.nth(2).getAttribute('aria-current'),'step');
  await p.getByRole('button',{name:'Open advanced code explorer'}).click();await p.getByLabel('Source explorer',{exact:true}).waitFor();
  await p.getByRole('button',{name:'Start here',exact:true}).click();await p.getByRole('heading',{name:'Architecture reference. Not an execution trace.'}).waitFor();
  await p.reload();await p.getByRole('heading',{name:'Architecture reference. Not an execution trace.'}).waitFor();
  assert.deepEqual(errors,[]);assert.deepEqual(api,[]);await p.close();
 }
 console.log('System walkthrough passed: default overview, ten steps, knowledge branches, controls, reduced motion, navigation, responsive layout and no API requests.');
} finally {await browser.close();}
