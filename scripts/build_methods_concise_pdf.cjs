// Follow build_methods_concise.py for the content used by this rendering step.
const path=require('path'),{execFileSync}=require('child_process');const root=path.resolve(__dirname,'..');
execFileSync('python3',[path.join(root,'scripts/build_methods_concise.py')],{stdio:'inherit'});
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(root,'.private-tmp/ci-browsers');const {chromium}=require(path.join(root,'viewer/web/node_modules/playwright'));
(async()=>{const browser=await chromium.launch();try{for(const lang of ['KR','EN']){const base=path.join(root,'docs','memstara_flowcharts','memstara_methods_concise_'+lang);const page=await browser.newPage();await page.goto('file://'+base+'.html');await page.evaluate(()=>document.fonts.ready);await page.pdf({path:base+'.pdf',preferCSSPageSize:true,printBackground:true});await page.close();console.log(lang,'concise edition rendered');}}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
