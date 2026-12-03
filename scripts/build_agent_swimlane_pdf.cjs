// Follow build_agent_swimlane.py for the content used by this rendering step.
const fs=require('fs'),path=require('path'),{execFileSync}=require('child_process');
const root=path.resolve(__dirname,'..');
execFileSync('python3',[path.join(root,'scripts/build_agent_swimlane.py')],{stdio:'inherit'});
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(root,'.private-tmp/ci-browsers');
const {chromium}=require(path.join(root,'viewer/web/node_modules/playwright'));
(async()=>{const browser=await chromium.launch();try{for(const lang of ['KR','EN']){
const base=path.join(root,'docs','memstara_flowcharts','memstara_agent_swimlane_'+lang);const page=await browser.newPage({viewport:{width:2360,height:1670}});
await page.goto('file://'+base+'.html');await page.evaluate(()=>document.fonts.ready);
const overflow=await page.evaluate(()=>[...document.querySelectorAll('text')].filter(e=>{const b=e.getBBox();return b.x<0||b.y<0||b.x+b.width>2360||b.y+b.height>1670}).map(e=>e.textContent));
if(overflow.length)throw Error('Outside page: '+JSON.stringify(overflow));
await page.pdf({path:base+'.pdf',preferCSSPageSize:true,printBackground:true});
await page.screenshot({path:path.join(root,'.private-tmp/methods-unified/swimlane_'+lang+'.png'),fullPage:true});console.log(lang,'rendered');await page.close();
}}finally{await browser.close()}
execFileSync('python3',[path.join(root,'scripts/prepend_methods_overview.py')],{stdio:'inherit'});
})().catch(e=>{console.error(e);process.exit(1)});
