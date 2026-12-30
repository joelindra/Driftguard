import { chromium } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { writeFile, mkdir } from 'node:fs/promises';

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
await page.goto('http://127.0.0.1:8000');
await page.waitForFunction(() => !document.querySelector('.connection-banner'));
const results = [];
for (const view of ['Overview', 'Incidents', 'Data lineage', 'Evidence library', 'Settings']) {
  await page.getByRole('button', { name: view, exact: true }).click();
  await page.locator('.loading-detail').waitFor({ state: 'hidden' });
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze();
  results.push({
    view,
    violations: result.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      description: v.description,
      nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary })),
    })),
  });
}
await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
await page.getByRole('dialog').evaluate(async (dialog) => {
  await Promise.all(dialog.getAnimations().map((animation) => animation.finished));
});
const modal = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
results.push({
  view: 'Simulator',
  violations: modal.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary })),
  })),
});
await mkdir('artifacts', { recursive: true });
await writeFile('artifacts/accessibility.json', JSON.stringify(results, null, 2));
for (const result of results) console.log(result.view, JSON.stringify(result.violations));
await browser.close();
process.exitCode = results.some((r) => r.violations.length) ? 1 : 0;
