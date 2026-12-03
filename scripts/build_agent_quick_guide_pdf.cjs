// Follow build_agent_quick_guide.py for the content used by this rendering step.
const path = require('path');
const {execFileSync} = require('child_process');
const {pathToFileURL} = require('url');
const root = path.resolve(__dirname, '..');
execFileSync('python3', [path.join(__dirname, 'build_agent_quick_guide.py')], {stdio:'inherit'});
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(root, '.private-tmp/ci-browsers');
const {chromium} = require(path.join(root, 'viewer/web/node_modules/playwright'));
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport:{width:1000,height:1200}});
    const base = path.join(root, 'docs/memstara_flowcharts/memstara_agent_quick_guide_KR');
    await page.goto(pathToFileURL(base+'.html').href);
    await page.evaluate(() => document.fonts.ready);
    const collisions = await page.evaluate(() => [...document.querySelectorAll('.page')].flatMap((p,i) => {
      const footer = p.querySelector('footer').getBoundingClientRect();
      return [...p.querySelectorAll('.box,.work,.note,.source')].filter(e => e.getBoundingClientRect().bottom > footer.top).map(e => ({page:i+1,text:e.textContent.slice(0,60)}));
    }));
    if (collisions.length) throw Error(JSON.stringify(collisions));
    await page.pdf({path:base+'.pdf',preferCSSPageSize:true,printBackground:true});
    await page.locator('.page').nth(1).screenshot({path:path.join(root,'.private-tmp/agent-quick-guide-preview.png')});
    console.log('Six-page PDF rendered; no footer collisions.');
  } finally { await browser.close(); }
})().catch(e => {console.error(e);process.exit(1);});
