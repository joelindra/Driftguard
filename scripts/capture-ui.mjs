import { chromium } from '@playwright/test';
import { mkdir } from 'node:fs/promises';

await mkdir('artifacts/screenshots', { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({
  viewport: { width: 1440, height: 1050 },
  deviceScaleFactor: 1,
});
await page.emulateMedia({ reducedMotion: 'reduce' });
await page.goto('http://127.0.0.1:8000');
await page
  .getByRole('button', { name: 'Simulate incident', exact: true })
  .waitFor({ state: 'visible' });
await page.waitForFunction(() => document.querySelector('.connection-banner') === null);
await page.screenshot({ path: 'artifacts/screenshots/overview.png', fullPage: true });
await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
await page.screenshot({ path: 'artifacts/screenshots/simulator.png' });
await page.getByRole('button', { name: 'Start simulation' }).click();
await page.getByText('Verified, staged, and recovered.').waitFor({ timeout: 20000 });
await page.screenshot({ path: 'artifacts/screenshots/investigation.png', fullPage: true });
await page.getByRole('tab', { name: 'Patch candidates' }).click();
await page.getByRole('button', { name: /counterexamples found/ }).click();
await page.screenshot({ path: 'artifacts/screenshots/patches.png', fullPage: true });
await page.getByRole('button', { name: 'Overview', exact: true }).click();
await page.evaluate(() => window.scrollTo(0, 0));
await page
  .locator('.toast button')
  .click()
  .catch(() => {});
await page.screenshot({ path: 'artifacts/screenshots/overview-recovered.png', fullPage: true });
const mobile = await browser.newPage({
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 1,
});
await mobile.emulateMedia({ reducedMotion: 'reduce' });
await mobile.goto('http://127.0.0.1:8000');
await mobile.waitForFunction(() => !document.querySelector('.connection-banner'));
await mobile.screenshot({ path: 'artifacts/screenshots/mobile.png', fullPage: true });
await browser.close();
console.log('Screenshots saved in artifacts/screenshots');
