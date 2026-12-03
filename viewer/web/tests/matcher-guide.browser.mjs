// The browser locates "From a question concept to CSV candidates" and "Dependencies" while
// checking this interaction.
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
const base=process.env.MEMSTARA_FIXTURE_URL || 'http://127.0.0.1:4194';
const browser=await chromium.launch({headless:true});
try {
 for(const width of [1440,390]) {
  const page=await browser.newPage({viewport:{width,height:1000}});
  const errors=[];const requests=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/'))requests.push(r.url());});
  await page.goto(base+'/developer.html?file=src%2Fmemstara%2Fmcp_servers%2Fmatcher.py&view=dependencies#learn-knowledge');
  await page.getByRole('heading',{name:'From a question concept to CSV candidates'}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Dependencies',exact:true}).getAttribute('aria-pressed'),'true');
  await page.getByRole('button',{name:'3 Rank the catalog'}).click();
  await page.getByRole('heading',{name:'Rank the catalog',exact:true}).waitFor();
  await page.getByRole('button',{name:'Next workflow step'}).click();
  await page.getByRole('heading',{name:'Return candidates',exact:true}).waitFor();
  await page.getByText('Why a high score can still be a wrong mapping',{exact:true}).click();
  assert.ok(await page.getByText('The current matcher has no score floor.',{exact:false}).isVisible());
  await page.getByRole('button',{name:'3 Rank the catalog'}).click();
  await page.locator('.matcher-source').click();
  assert.equal(new URL(page.url()).searchParams.get('file'),'src/memstara/matcher/service.py');
  await page.reload();await page.getByRole('heading',{name:'From a question concept to CSV candidates'}).waitFor();
  assert.equal(new URL(page.url()).searchParams.get('view'),'dependencies');
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'page must fit viewport');
  assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);
  if(process.env.MEMSTARA_SCREENSHOT_DIR) await page.screenshot({path:process.env.MEMSTARA_SCREENSHOT_DIR+`/matcher-guide-${width}.png`,fullPage:false});
  await page.close();
 }
 console.log('Matcher guide: deep links, steps, source navigation, reload, responsive layout and read-only checks passed.');
} finally {await browser.close();}
