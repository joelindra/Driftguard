import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('quick start examples can be uploaded together, reviewed and rejected', async ({ page }) => {
  await page.goto('/#agents');
  await page.getByRole('button', { name: 'Open guide', exact: true }).click();
  await page.getByRole('button', { name: 'Go to data feeds' }).click();
  await page.getByRole('button', { name: 'Import batch', exact: true }).click();
  await page.getByLabel('Feed name').fill('files-' + Date.now());
  await page.getByLabel('Batch ID').fill('delivery-001');
  await page.getByLabel('Vendor source reference').fill('vendor-file-001');
  await page.getByLabel('Settlement source reference').fill('processor-file-001');
  await page.getByLabel('Synthetic data').check();
  await page.getByLabel('Vendor transactions file').setInputFiles('examples/orders.csv');
  await page.getByLabel('Settlement rows file').setInputFiles('examples/settlement.csv');
  await page.getByLabel('Declaration JSON file').setInputFiles('examples/declaration.json');
  await expect(page.getByLabel('Declaration JSON', { exact: true })).toHaveValue(
    /Synthetic CSV example/,
  );
  await page.getByRole('button', { name: 'Submit batch' }).click();
  const run = page.locator('.run-panel');
  await expect(run.locator('.runstatus')).toHaveText('Review required');
  await expect(run.locator('.feed-summary')).toContainText('$755.20');
  await expect(run.locator('.feed-summary')).toContainText('$56.64');
  await run.getByRole('button', { name: 'Reject', exact: true }).click();
  await run.getByLabel('Decision reason').fill('Testing rejection of a staged release.');
  await run.getByRole('button', { name: 'Confirm reject' }).click();
  await expect(run.locator('.runstatus')).toHaveText('Needs evidence');
  await expect(run.getByRole('button', { name: 'Approve release' })).toHaveCount(0);
});

test('review unlabelled delivery, inspect failed probe, publish, reuse, export, rollback', async ({
  page,
}) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto('/#feeds');
  await page.getByRole('button', { name: 'Import batch', exact: true }).click();
  await page.getByRole('button', { name: 'Load sample' }).click();
  const feed = await page.getByLabel('Feed name').inputValue();
  await page.getByRole('button', { name: 'Submit batch' }).click();
  const run = page.locator('.run-panel');
  await expect(run.getByText('Review required')).toBeVisible();
  await expect(run.getByText('Rejected', { exact: true })).toBeVisible();
  await expect(run.getByText(/Synthetic probe/).first()).toBeVisible();
  await page.screenshot({ path: 'artifacts/screenshots/feed-review.png', fullPage: true });
  await run.getByRole('button', { name: 'Approve release' }).click();
  await run.getByLabel('Decision reason').fill('Confirmed the published vendor contract.');
  await run.getByRole('button', { name: 'Confirm approve' }).click();
  await expect(run.locator('.runstatus')).toHaveText('Published');
  await run.getByRole('button', { name: 'Next batch' }).click();
  await page.getByRole('button', { name: 'Load follow-up sample' }).click();
  expect(await page.getByLabel('Feed name').inputValue()).toEqual(feed);
  await page.getByRole('button', { name: 'Submit batch' }).click();
  await expect(run.getByText('Verified with active mapping')).toBeVisible();
  await expect(run.getByText(/2 merchants and 6 transactions/)).toBeVisible();
  await run.getByRole('button', { name: 'Verify batch replay' }).click();
  await expect(run.getByText(/Replay matched/)).toBeVisible();
  const downloaded = page.waitForEvent('download');
  await run.getByRole('button', { name: 'Export evidence' }).click();
  expect((await downloaded).suggestedFilename()).toContain('RUN-');
  await run.getByRole('button', { name: 'Roll back release' }).click();
  await run.getByLabel('Decision reason').fill('Controlled rollback demonstration');
  await run.getByRole('button', { name: 'Confirm rollback' }).click();
  await expect(run.locator('.runstatus')).toHaveText('Rolled back');
  await page.getByRole('button', { name: 'View agents' }).click();
  await expect(page.locator('.agent-card')).toHaveCount(4);
  await page.screenshot({ path: 'artifacts/screenshots/agents.png', fullPage: true });
  expect(errors).toEqual([]);
});

test('CSV delivery held until vendor evidence arrives, accessible mobile review', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#feeds');
  await page.getByRole('button', { name: 'Import batch', exact: true }).click();
  const feed = 'csv-' + Date.now();
  await page.getByLabel('Feed name').fill(feed);
  await page.getByLabel('Batch ID').fill('in-001');
  await page.getByLabel('Vendor source reference').fill('folder/orders.csv');
  await page.getByLabel('Vendor transactions file').setInputFiles({
    name: 'orders.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(
      'transaction_id,merchant,currency,schema_version,price\nt1,"Market, Inc",USD,Z,1.00',
    ),
  });
  await page.getByLabel('Settlement source reference').fill('processor/report.csv');
  await page
    .getByLabel('Settlement rows', { exact: true })
    .fill(
      'transaction_id,merchant,currency,amount_cents,commission_cents\nt1,"Market, Inc",USD,100,8',
    );
  await page.getByLabel('Synthetic data').check();
  await page.getByRole('button', { name: 'Submit batch' }).click();
  const run = page.locator('.run-panel');
  await expect(run.locator('.runstatus')).toHaveText('Needs evidence');
  await run.getByRole('button', { name: 'Attach evidence' }).click();
  await page.getByLabel('Declaration JSON', { exact: true }).fill(
    JSON.stringify({
      reference: 'signed ticket 42',
      statement: 'Z records report prices in dollars.',
      effective_from: '2020-01-01T00:00:00Z',
      effective_until: '2099-01-01T00:00:00Z',
      rules: [{ version: 'Z', field: 'price', unit: 'major' }],
    }),
  );
  await page.getByRole('button', { name: 'Save evidence' }).click();
  await expect(run.locator('.runstatus')).toHaveText('Review required');
  await page.screenshot({ path: 'artifacts/screenshots/feed-mobile.png', fullPage: true });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBeTruthy();
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze();
  expect(
    result.violations.map((v) => [v.id, v.nodes.slice(0, 2).map((n) => n.failureSummary)]),
  ).toEqual([]);
});
