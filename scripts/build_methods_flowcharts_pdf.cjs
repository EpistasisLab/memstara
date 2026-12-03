// Follow prepend_methods_overview.py for the content used by this rendering step.
// Rebuild: bash docs/build_pdf.sh --methods-flowcharts [EN KR]
// Mermaid 11.12.0 and the existing Playwright browser are local dependencies.
const fs=require('fs'),path=require('path');
const root=path.resolve(__dirname,'..');
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(root,'.private-tmp/ci-browsers');
const {chromium}=require(path.join(root,'viewer/web/node_modules/playwright'));
const bundle=process.env.MERMAID_BUNDLE||path.join(root,'.private-tmp/methods-visual/node_modules/mermaid/dist/mermaid.min.js');
const langs=process.argv.slice(2);if(!langs.length)langs.push('EN','KR');
if(langs.some(x=>!['EN','KR'].includes(x)))throw Error('Use EN and/or KR');
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{for(const lang of langs){
  const base='memstara_methods_flowcharts_'+lang;
  const page=await browser.newPage({viewport:{width:794,height:1123}});
  await page.goto('file://'+path.join(root,'docs','memstara_flowcharts',base+'.html'));
  await page.addScriptTag({path:bundle});
  await page.addStyleTag({content:'.diagram p{font:inherit!important;margin:0!important;line-height:1.3!important}'});
  const graphs=[...fs.readFileSync(path.join(root,'docs','memstara_flowcharts',base+'.md'),'utf8').matchAll(/```mermaid\n([\s\S]*?)```/g)].map(m=>m[1]);
  if(graphs.length!==25)throw Error('Expected 25 flowcharts');
  await page.evaluate(async graphs=>{
   mermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'base',themeVariables:{fontFamily:'Noto Sans CJK KR, sans-serif',fontSize:'22px',lineColor:'#59788c',primaryColor:'#eaf5f2',primaryBorderColor:'#238a7d',primaryTextColor:'#18364a'},flowchart:{htmlLabels:true,curve:'linear',rankSpacing:16,nodeSpacing:18,padding:8}});
   for(let i=0;i<graphs.length;i++){
    const {svg}=await mermaid.render('algorithm'+i,graphs[i]);
    document.querySelectorAll('.diagram')[i].innerHTML=svg;
   }
  },graphs);
  // Persist standalone diagrams in the browser edition; no CDN or runtime scripts.
  await page.evaluate(()=>document.querySelectorAll('script').forEach(e=>e.remove()));
  fs.writeFileSync(path.join(root,'docs','memstara_flowcharts',base+'.html'),await page.content());
  await page.addStyleTag({content:`
   @page{size:A4;margin:14mm 15mm 17mm}body{background:white;font:10pt/1.55 "Noto Sans CJK KR",sans-serif;color:#18364a}main{max-width:none;padding:0}header,section{border:0;border-radius:0;margin:0;padding:0;break-inside:avoid}header{height:260mm;break-after:page;padding-top:4mm}h1{font-size:27pt;line-height:1.3;margin:8mm 0 6mm}header p{font-size:9pt;margin:4mm 0}.toc{columns:2;column-gap:8mm;font-size:8pt;line-height:1.5}.toc div{margin:1.5mm 0}.eyebrow{font-size:8pt}section{break-before:page}h2{font-size:19pt;line-height:1.3;margin:2mm 0 4mm}p{margin:3mm 0;font-size:9.5pt}.diagram{overflow:visible;margin:3mm 0 4mm}.diagram svg{width:auto!important;height:auto!important;max-width:100%!important;max-height:175mm!important;display:block;margin:auto}.rule{font-size:8.8pt;line-height:1.55;padding:2mm 3mm;margin:2mm 0;background:#f1f7f8!important;border-left:2px solid #168b7c}.sources{font-size:6.8pt;line-height:1.45;margin-top:3mm}table{font-size:9pt;line-height:1.5}td{padding:3mm}.nodeLabel{line-height:1.3!important}.diagram p{font:inherit!important;margin:0!important;line-height:1.3!important}
  `});
  await page.evaluate(()=>document.fonts.ready);
  await page.emulateMedia({media:'print'});
  const layout=await page.evaluate(()=>[...document.querySelectorAll('section')].map(e=>({id:e.id,height:Math.round(e.getBoundingClientRect().height)})));
  console.log(lang,JSON.stringify(layout));
  await page.pdf({path:path.join(root,'docs','memstara_flowcharts',base+'.pdf'),preferCSSPageSize:true,printBackground:true,displayHeaderFooter:true,headerTemplate:'<span></span>',footerTemplate:'<div style="font-family:sans-serif;font-size:8px;color:#627a8c;width:100%;padding:0 56px;display:flex;justify-content:space-between"><span>MEMSTARA · ALGORITHM ATLAS · 16 NOV 2026</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'});
  await page.close();console.log('Wrote '+base+'.pdf');
 }}finally{await browser.close()}
 require('child_process').execFileSync('python3',[path.join(root,'scripts/prepend_methods_overview.py')],{stdio:'inherit'});
})().catch(e=>{console.error(e);process.exit(1)});
