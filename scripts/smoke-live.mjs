/** Exercise only a fresh synthetic feed on the requested loopback instance. */
import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import assert from 'node:assert/strict';

const port = Number(process.argv[2] || 8010);
const origin = new URL('http://127.0.0.1:' + port);
const output = 'artifacts/live-' + port;
await mkdir(output, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({
  baseURL: origin.href,
  viewport: { width: 1440, height: 980 },
});
const errors = [];
page.on('pageerror', (err) => errors.push(err.message));
const get = async (path) => {
  const r = await page.request.get('/api/feeds' + path);
  assert.equal(r.status(), 200);
  return r.json();
};
const button = (name) => page.getByRole('button', { name, exact: true });
const panel = page.locator('.run-panel');
let feed;
async function delivery(batch) {
  const runs = (await get('')).runs;
  const run = runs.find((x) => x.feed === feed && x.batch === batch);
  assert.ok(run && run.synthetic);
  return get('/' + run.id);
}
try {
  assert.ok((await get('')).llama, 'Configure DRIFTGUARD_LLAMA_URL first');
  await page.goto('/#agents');
  await expect(page.locator('.agent-card')).toHaveCount(4);
  await page.goto('/#feeds');
  await button('Import batch').click();
  await button('Load sample').click();
  feed = await page.getByLabel('Feed name').inputValue();
  const first = await page.getByLabel('Batch ID').inputValue();
  assert.ok(!(await get('')).feeds.some((f) => f.feed === feed));
  await page.getByLabel('Agent mode').selectOption('llama');
  await button('Submit batch').click();
  await expect(panel.locator('.runstatus')).toHaveText('Review required', { timeout: 125000 });
  const review = await delivery(first);
  assert.equal(review.mode, 'llama');
  assert.deepEqual(
    new Set(review.trace.map((x) => x.agent)),
    new Set(['investigator', 'repair', 'challenger', 'planner']),
  );
  assert.equal(review.summary.revenue_cents, 75520);
  assert.equal(review.summary.commission_cents, 5664);
  assert.equal(review.summary.transactions, 3);
  assert.equal(review.attempts.at(-1).result.passed, true);
  await page.screenshot({ path: output + '/review.png', fullPage: true });
  await button('Approve release').click();
  await page
    .getByLabel('Decision reason')
    .fill('Synthetic smoke test. Verified three unique rows, USD 755.20 and commission 56.64.');
  await button('Confirm approve').click();
  await expect(panel.locator('.runstatus')).toHaveText('Published', { timeout: 10000 });
  await button('Verify batch replay').click();
  await expect(panel.getByText(/Replay matched/)).toBeVisible();
  const published = await delivery(first);
  assert.equal(published.replay.new_rows, 0);
  const pending = page.waitForEvent('download');
  await button('Export evidence').click();
  await (await pending).saveAs(output + '/evidence.zip');
  await page.screenshot({ path: output + '/published.png', fullPage: true });
  await button('Next batch').click();
  await button('Load follow-up sample').click();
  await page.getByLabel('Agent mode').selectOption('llama');
  const followup = await page.getByLabel('Batch ID').inputValue();
  await button('Submit batch').click();
  await expect(panel.getByText(/2 merchants and 6 transactions/)).toBeVisible({ timeout: 12000 });
  const next = await delivery(followup);
  assert.equal(next.base, published.id);
  assert.equal(next.reused, true);
  assert.equal(next.usage.calls, 0);
  await button('Roll back release').click();
  await page
    .getByLabel('Decision reason')
    .fill('Synthetic verification of previous mapping and release.');
  await button('Confirm rollback').click();
  await expect(panel.locator('.runstatus')).toHaveText('Rolled back', { timeout: 10000 });
  const active = (await get('')).feeds.find((f) => f.feed === feed);
  assert.equal(active.active, published.id);
  assert.deepEqual(active.mapping, published.mapping);
  assert.equal(
    active.dashboard.reduce((n, r) => n + r.revenue_cents, 0),
    75520,
  );
  assert.deepEqual(errors, []);
  const report = {
    at: new Date(),
    feed,
    id: published.id,
    synthetic: true,
    mode: published.mode,
    usage: published.usage,
    decisions: published.trace.map((t) => [t.agent, t.output.reason]),
    candidates: review.attempts.map((p) => ({
      passed: p.result.passed,
      probes: p.result.probes.length,
    })),
    summary: published.summary,
    replay: published.replay,
    reuse: { calls: next.usage.calls, postcheck: next.postcheck },
    rollbackRestored: active.active,
    errors,
  };
  await writeFile(output + '/report.json', JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
} catch (err) {
  await page.screenshot({ path: output + '/failure.png', fullPage: true });
  console.error((await panel.allTextContents()).join('').slice(0, 500));
  throw err;
} finally {
  await browser.close();
}
