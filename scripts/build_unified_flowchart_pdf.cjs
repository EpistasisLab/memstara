// Follow prepend_methods_overview.py for the content used by this rendering step.
// Rebuild through: bash docs/build_pdf.sh --unified-flowchart
const fs=require('fs'),path=require('path');
const root=path.resolve(__dirname,'..');
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(root,'.private-tmp/ci-browsers');
const {chromium}=require(path.join(root,'viewer/web/node_modules/playwright'));
const bundle=process.env.MERMAID_BUNDLE||path.join(root,'.private-tmp/methods-visual/node_modules/mermaid/dist/mermaid.min.js');
(async()=>{const browser=await chromium.launch();try{
for(const lang of ['KR','EN']){
 const overview=process.argv.includes('--overview');
 const base=path.join(root,'docs','memstara_flowcharts',(overview?'memstara_flowchart_overview_':'memstara_unified_flowchart_')+lang);
 const md=fs.readFileSync(base+'.md','utf8');
 const title=md.split('\n')[0].replace(/^# /,'');
 const graph=md.match(/```mermaid\n([\s\S]*?)```/)[1];
 const note=md.split('\n\n')[1],notes=md.split('```')[2].trim().split('\n\n')[0];
 const page=await browser.newPage();await page.setContent('<html><head><meta charset="utf-8"></head><body><header><h1></h1><p></p></header><main></main><footer></footer></body></html>');
 await page.addStyleTag({content:'*{box-sizing:border-box}body{margin:0;padding:40px;font:18px/1.6 "Noto Sans CJK KR",sans-serif;color:#18364a;background:white}h1{font-size:38px;margin:0 0 12px}header{border-bottom:4px solid #168678;margin-bottom:25px}header p,footer{max-width:1500px}main svg{display:block;width:100%;height:auto;max-width:none!important}main p{font:inherit!important;margin:0!important}footer{margin-top:25px;border-top:2px solid #168678;padding-top:18px}'});
 await page.addScriptTag({path:bundle});
 const size=await page.evaluate(async({graph,title,note,notes})=>{
 document.querySelector('h1').textContent=title;document.querySelector('header p').textContent=note;document.querySelector('footer').textContent=notes;
 mermaid.initialize({startOnLoad:false,securityLevel:'strict',maxEdges:300,theme:'base',themeVariables:{fontFamily:'Noto Sans CJK KR, sans-serif',fontSize:'20px',lineColor:'#687e90',clusterBkg:'#f5f8fa',clusterBorder:'#9baebc'},flowchart:{htmlLabels:true,curve:'linear',rankSpacing:45,nodeSpacing:28,padding:14}});
 const {svg}=await mermaid.render('unified',graph);document.querySelector('main').innerHTML=svg;const v=document.querySelector('svg').viewBox.baseVal;return {width:v.width,height:v.height};
 },{graph,title,note,notes});
 const width=overview?1000:Math.ceil(Math.max(1600,size.width+80));await page.setViewportSize({width,height:1000});await page.evaluate(()=>document.fonts.ready);
 const height=await page.evaluate(()=>Math.ceil(document.documentElement.scrollHeight)+5);
 await page.evaluate(()=>document.querySelectorAll('script').forEach(e=>e.remove()));
 fs.writeFileSync(base+'.svg',await page.locator('main svg').evaluate(e=>e.outerHTML));
 fs.writeFileSync(base+'.html',await page.content());
 if(overview){await page.addStyleTag({content:'@page{size:A4;margin:12mm}body{padding:0;font-size:10px}h1{font-size:23px}header{margin-bottom:10px}header p{margin:6px 0}main svg{max-height:785px;width:auto!important;max-width:100%!important;margin:auto}footer{font-size:10px;margin-top:10px;padding-top:8px}'});await page.pdf({path:base+'.pdf',preferCSSPageSize:true,printBackground:true});}else{await page.pdf({path:base+'.pdf',width:width+'px',height:height+'px',printBackground:true,margin:{top:0,bottom:0,left:0,right:0}});}
 console.log(lang,JSON.stringify({width,height,svg:size}));await page.close();
}
}finally{await browser.close()}
require('child_process').execFileSync('python3',[path.join(root,'scripts/prepend_methods_overview.py')],{stdio:'inherit'});
})().catch(e=>{console.error(e);process.exit(1)});
