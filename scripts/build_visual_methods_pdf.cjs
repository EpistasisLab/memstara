// When the printed figure differs from the source, inspect the rendering and pagination steps in
// this script.
// Build both editions: bash docs/build_pdf.sh --visual-methods
// Requires viewer/web Playwright and Mermaid 11.12.0 (MERMAID_BUNDLE may override).
// No network access or model calls occur during rendering.
const fs=require('fs'),path=require('path');
const root=path.resolve(__dirname,'..');
if(!process.env.PLAYWRIGHT_BROWSERS_PATH)process.env.PLAYWRIGHT_BROWSERS_PATH=path.join(root,'.private-tmp/ci-browsers');
const {chromium}=require(path.join(root,'viewer/web/node_modules/playwright'));
const bundle=process.env.MERMAID_BUNDLE||path.join(root,'.private-tmp/methods-visual/node_modules/mermaid/dist/mermaid.min.js');
const tmp=path.join(root,'.private-tmp/methods-visual');
const locales=process.argv.slice(2);if(!locales.length)locales.push('EN','KR');
if(locales.some(x=>!['EN','KR'].includes(x)))throw Error('Use EN and/or KR');
(async()=>{
 fs.mkdirSync(tmp,{recursive:true});
 const browser=await chromium.launch({headless:true});
 try{for(const lang of locales){
 const kr=lang==='KR',base='memstara_visual_methods_'+lang;
 const page=await browser.newPage({viewport:{width:794,height:1123}});
 await page.goto('file://'+path.join(root,'docs','memstara_flowcharts',base+'.html'));
 await page.addScriptTag({path:bundle});
 const graphs=fs.readFileSync(path.join(root,'docs','memstara_flowcharts',base+'.md'),'utf8').split(/^## /m).slice(1).map(section=>section.match(/```mermaid\n([\s\S]*?)```/)?.[1]||null);
 await page.evaluate(async({graphs,kr})=>{
  mermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'base',themeVariables:{fontFamily:'Noto Sans CJK KR, sans-serif',fontSize:'17px',primaryColor:'#e8f5f2',primaryTextColor:'#18364a',primaryBorderColor:'#268f84',lineColor:'#607d91',secondaryColor:'#e9f1fa',tertiaryColor:'#fff4df'},flowchart:{htmlLabels:true,curve:'basis',nodeSpacing:24,rankSpacing:26,padding:12}});
  let figureNumber=0;
  for(let i=0;i<graphs.length;i++){
   if(!graphs[i])continue;
   figureNumber++;
   // Portrait print: keep a readable vertical flow instead of shrinking a wide strip.
   const section=document.querySelectorAll('section')[i];
   const graph=section.id==='s5'||section.classList.contains('react-case') ? graphs[i] : graphs[i].replace(/^flowchart LR/,'flowchart TD');
   const {svg}=await mermaid.render('figure'+i,graph);
   const flow=section.querySelector('.flow');flow.outerHTML='<figure>'+svg+'<figcaption>'+(kr?'그림 ':'Figure ')+figureNumber+' · '+section.querySelector('h2').textContent.replace(/^\d+\. /,'')+'</figcaption></figure>';
   section.querySelectorAll('.boundary,.recur').forEach(x=>x.remove());
  }
  document.querySelectorAll('details').forEach(x=>x.open=true);
  const header=document.querySelector('header');header.querySelector('nav').remove();
  const toc=document.createElement('div');toc.className='cover-toc';
  toc.innerHTML='<h2>'+(kr?'문서 구성':'Inside this document')+'</h2>'+[...document.querySelectorAll('section h2')].map((x,i)=>'<div><b>'+String(i+1).padStart(2,'0')+'</b> '+x.textContent+'</div>').join('');header.appendChild(toc);
  document.querySelector('footer').remove();
 },{graphs,kr});
 await page.addStyleTag({content:`
 @page{size:A4;margin:16mm 16mm 18mm}html,body{background:white;font-family:"Noto Sans CJK KR",sans-serif;font-size:10pt;line-height:1.65}body{color:#183247}header{background:white!important;color:#183247!important;padding:15mm 0 0;height:258mm;break-after:page}header h1{font-size:33pt;line-height:1.3;margin-top:12mm}header p{color:#455e70!important;font-size:11pt}header .eyebrow{color:#078476;font-size:10pt}header .badge{background:#eaf5f3;color:#086f64;margin:6mm 0}.cover-toc{border-top:2px solid #178b7d;margin-top:12mm;padding-top:6mm}.cover-toc h2{font-size:14pt}.cover-toc div{font-size:10pt;margin:3mm 0}.cover-toc b{display:inline-block;width:10mm;color:#078476}main{padding:0;max-width:none}section{border:0;border-radius:0;padding:0;margin:0;break-before:page;break-inside:avoid;min-height:0}section h2{font-size:19pt;line-height:1.4;margin:3mm 0 6mm}.number{font-size:9pt}p{margin:0 0 4mm}figure{margin:5mm 0;text-align:center;break-inside:avoid}figure svg{max-width:100%;height:auto;max-height:139mm!important;width:auto!important;display:block;margin:auto}figcaption{font-size:8pt;color:#607889;margin:3mm 0}.note{font-size:9pt;line-height:1.7;padding:4mm;background:#f3f7fa!important;border-left:3px solid #368b84}.cite{font-size:8pt;line-height:1.6;overflow-wrap:anywhere}details{padding:3mm 0}summary{font-size:10pt}li{margin-bottom:2mm}a{color:#14637c}#s7 p{font-size:11pt;line-height:1.9}#s8 h2{margin-bottom:4mm}#s8 p{font-size:9pt}#s8 ul{padding-left:5mm}#s8 .cite{font-size:7.6pt}.nodeLabel{line-height:1.45!important}.react-case table{font-size:8.5pt;line-height:1.5;table-layout:fixed;margin:4mm 0}.react-case td,.react-case th{padding:2.3mm;overflow-wrap:anywhere}.react-case th:first-child{width:16%}.react-case p{font-size:9.5pt}.react-case .note{font-size:9pt}.react-case figure svg{max-height:60mm!important}.react-case figcaption{font-size:7.5pt}.cover-toc div{font-size:8.5pt;margin:1.8mm 0}.cover-toc h2{margin-bottom:4mm}
 `});
 await page.evaluate(()=>document.fonts.ready);
 const layout=await page.evaluate(()=>[...document.querySelectorAll('section')].map(s=>({id:s.id,height:s.getBoundingClientRect().height,width:s.scrollWidth,available:s.clientWidth})));
 // Screen metrics approximate print; actual PDF page count is checked downstream.
 console.log(lang,JSON.stringify(layout));
 fs.writeFileSync(path.join(tmp,base+'_print.html'),await page.content());
 await page.pdf({path:path.join(root,'docs','memstara_flowcharts',base+'.pdf'),format:'A4',printBackground:true,preferCSSPageSize:true,displayHeaderFooter:true,headerTemplate:'<span></span>',footerTemplate:'<div style="width:100%;font-family:sans-serif;font-size:8px;color:#64788b;padding:0 60px;display:flex;justify-content:space-between"><span>MEMSTARA · METHODS REVIEW · 16 NOV 2026</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'});
 await page.close();console.log('Wrote docs/'+base+'.pdf');
 }}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
