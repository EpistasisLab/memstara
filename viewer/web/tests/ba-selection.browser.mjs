// The browser opens ba-explorer.fixture.html and hypothesis-metrics.fixture.html; its entry script
// supplies the page used by these checks.
import {expect} from '@playwright/test';
import {launchResponsiveBrowser} from './responsive-browser.mjs';
const browser=await launchResponsiveBrowser();
try {
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(`${process.env.TEST_BASE_URL??'http://127.0.0.1:4177'}/tests/hypothesis-metrics.fixture.html`);
 const make=(id,auc,cm)=>({result_id:id,run_tag:'ba-test',auc,evaluation:{evaluation:{replicates:[{auc,performance:{test:{confusion_matrix:cm}}}]}}});
 const rows=[make(1,.9,{tn:0,fp:90,fn:0,tp:10}),make(2,.7,{tn:80,fp:10,fn:2,tp:8}),make(3,.8,{tn:90,fp:0,fn:0,tp:0})];
 await page.evaluate(rows=>window.deliverMetricResults(rows),rows);
 await page.getByRole('button',{name:/Compare hypothesis results/}).click();
 const table=page.getByRole('region',{name:'Scrollable hypothesis comparison'});
 await page.getByLabel('Table performance metric').selectOption('balancedAccuracy');
 await expect(table.locator('tbody tr td:nth-child(5)')).toHaveText(['0.500','0.844','—']);
 await table.getByRole('button',{name:'BA: sort ascending',exact:true}).click();
 await table.getByRole('button',{name:'BA: sort descending',exact:true}).click();
 await expect(table.locator('tbody tr td:nth-child(5)')).toHaveText(['0.844','0.500','—']);
 await page.getByLabel('Table performance metric').selectOption('auroc');
 await expect(table.locator('tbody tr td:nth-child(5)')).toHaveText(['0.900','0.800','0.700']);
 await page.getByLabel('Table performance metric').selectOption('balancedAccuracy');
 await page.evaluate(rows=>window.deliverMetricResults(rows),[...rows,make(4,.6,{tn:90,fp:0,fn:0,tp:10})]);
 await expect(table.locator('tbody tr td:nth-child(5)')).toHaveText(['1.000','0.844','0.500','—']);
 await page.goto(`${process.env.TEST_BASE_URL??'http://127.0.0.1:4177'}/tests/ba-explorer.fixture.html`);
 await page.evaluate(rows=>window.deliverMetricResults(rows),rows.map(r=>({...r,created_at:'2026-11-17T00:00:00Z',columns_used:[],hypothesis:'Test question',perspective:''})));
 await page.getByLabel('Explorer performance metric').selectOption('ba');
 await page.getByLabel('Sort results').selectOption('auc');
 await expect(page.locator('.result-picker-metrics strong')).toHaveText(['BA 0.844','BA 0.500','BA not recorded']);
 await expect(page.locator('.result-summary-grid').last()).toContainText('0.844');
 await page.getByLabel('Explorer performance metric').selectOption('auroc');
 await expect(page.locator('.result-picker-metrics strong')).toHaveText(['AUROC 0.900','AUROC 0.800','AUROC 0.700']);
 if(errors.length)throw Error(errors.join('\n'));console.log('PASS: BA counts, missing class, sort, metric switch and live updates');
}finally{await browser.close();}
