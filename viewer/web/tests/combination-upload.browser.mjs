// Browser regression: all writes are mocked; no pipeline or paid LLM call is started.
import {chromium} from '@playwright/test';
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
try {
 const page=await browser.newPage({viewport:{width:1300,height:900}});let uploads=[],skills=[];
 await page.route('**/control/**',async r=>{
  const path=new URL(r.request().url()).pathname;
  if(path==='/control/pipelines')return r.fulfill({json:{pipelines:[]}});
  if(path==='/control/playbooks'){
   if(r.request().method()==='GET')return r.fulfill({json:{catalog:skills,playbooks:[],stages:['hypothesis','interpreter','report'],references:[]}});
   const b=r.request().postDataJSON();uploads.push(b);
   if(b.name==='server-fail')return r.fulfill({status:500,json:{error:'Test upload rejected'}});
   const s={id:b.stage+'-'+b.name,stage:b.stage,title:b.name,content:b.content,description:'Custom',hash:b.stage+b.name,source:'Custom'};skills.push(s);return r.fulfill({json:s});
  }
  if(r.request().method()==='POST')throw Error('Unexpected mutation '+path);
  return r.continue();
 });
 await page.goto(process.env.MEMSTARA_TEST_URL || 'http://localhost:8070');await page.getByRole('button',{name:/Add pipeline/i}).click();await page.getByRole('button',{name:'Advanced',exact:true}).click();await page.getByRole('button',{name:/Hypothesis specialties/}).click();
 const d=page.getByRole('dialog',{name:'Hypothesis specialties',exact:true});await d.getByRole('button',{name:'Choose skills'}).click();
 for(let i=0;i<3;i++){
  await d.getByRole('navigation',{name:'Agent roles'}).getByRole('button').nth(i).click();
  await d.getByRole('button',{name:/^Upload or write/}).click();
  const input=d.getByLabel('Custom skill Markdown file');
  if(i>0){await input.setInputFiles({name:'single.md',mimeType:'text/markdown',buffer:Buffer.from('# Shared skill')});await d.getByText(/single.md · Uploaded/).waitFor();continue;}
  await input.setInputFiles([
   {name:'alpha.md',mimeType:'text/markdown',buffer:Buffer.from('# Alpha skill')},
   {name:'bad.txt',mimeType:'text/plain',buffer:Buffer.from('Invalid')},
   {name:'server-fail.md',mimeType:'text/markdown',buffer:Buffer.from('# Fails')},
   {name:'beta.md',mimeType:'text/markdown',buffer:Buffer.from('# Beta skill')},
  ]);
  await d.getByText(/beta.md · Uploaded/).waitFor();
  if(!await d.locator('.comb-selected-skills').getByRole('button',{name:'Remove alpha',exact:true}).isVisible()||!await d.locator('.comb-selected-skills').getByRole('button',{name:'Remove beta',exact:true}).isVisible())throw Error('Successes not selected');
  await d.getByRole('alert').filter({hasText:'Test upload rejected'}).waitFor();
 }
 if(uploads.length!==5||uploads.some(x=>x.name==='bad'))throw Error('Wrong upload validation');
 await d.getByRole('button',{name:'Review plan'}).click();await d.getByLabel('Maximum Loops per execution').fill('32');await d.getByText('Stops after at most 32 Loops.',{exact:true}).waitFor();
 console.log('All three LLM roles: multiple files selected, invalid extension rejected locally, server failure shown, later successes retained; 8 combinations. No real writes.');
} finally {await browser.close();}
