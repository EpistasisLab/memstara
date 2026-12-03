// The browser opens developer-mappings.fixture.html; its entry script supplies the page used by
// these checks.
import {chromium,expect} from '@playwright/test';
const browser=await chromium.launch({headless:true});
try {
 const page=await browser.newPage();
 for(const width of [1440,390]) for(const theme of ['light','dark']) {
  await page.setViewportSize({width,height:900});
  await page.goto(`${process.env.TEST_BASE_URL}/tests/developer-mappings.fixture.html`);
  await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
  const panel=page.getByRole('region',{name:'Developer concept-feature mappings'});
  await expect(panel.locator('tbody tr')).toHaveCount(3);
  await expect(panel.getByText('feature_a',{exact:true})).toHaveCount(2);
  await expect(panel).toContainText('0.9000');await expect(panel).toContainText('0.7000 · Below 0.8');
  await expect(panel.locator('tbody tr').last()).toContainText('Not recorded');
 }
 console.log('PASS developer mapping rows, duplicate connections, missing score, mobile and themes');
}finally{await browser.close();}
