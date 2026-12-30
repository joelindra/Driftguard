import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('semantic recovery, rejected counterexamples, evidence download, replay and rollback', async ({
  page,
}) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Good data. Guarded.' })).toBeVisible();
  await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Start simulation' }).click();
  await expect(page.getByText('Verified, staged, and recovered.')).toBeVisible();
  await page.getByRole('tab', { name: 'Patch candidates' }).click();
  await expect(page.getByText('Normalize the entire batch', { exact: true })).toBeVisible();
  await expect(page.getByText('Execution succeeded')).toHaveCount(2);
  await expect(page.getByText('Business checks rejected')).toBeVisible();
  await page.getByRole('button', { name: /counterexamples found/ }).click();
  await expect(page.getByRole('columnheader', { name: 'Expected amount' })).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Evidence bundle', exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/driftguard-INC-.*-evidence.zip/);
  await page.getByRole('button', { name: /Verify replay/ }).click();
  await expect(page.getByRole('button', { name: 'Verify replay (1)' })).toBeVisible();
  await page.getByRole('tab', { name: 'Data verification' }).click();
  await expect(page.getByText(/Replay proof:/)).toBeVisible();
  await expect(page.getByText('Matched', { exact: true })).toHaveCount(36);
  await page.getByRole('button', { name: 'Rollback', exact: true }).click();
  await page.getByRole('button', { name: 'Restore previous version' }).click();
  await expect(
    page.getByText('Previous verified version restored.', { exact: true }).first(),
  ).toBeVisible();
  expect(errors).toEqual([]);
});

test('ambiguous changes stop until human evidence is validated', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
  await page.getByRole('radio', { name: /The missing contract/ }).check();
  await page.getByRole('button', { name: 'Start simulation' }).click();
  await expect(page.getByText('Uncertainty is a reason to stop.')).toBeVisible();
  await page.getByRole('button', { name: 'Provide evidence' }).click();
  await page
    .getByLabel('Source reference and justification')
    .fill('Synthetic vendor confirmation: all unversioned amounts in this batch are USD cents.');
  await page.getByRole('button', { name: 'Record & revalidate' }).click();
  await expect(page.getByText('Verified, staged, and recovered.')).toBeVisible();
});

test('paused worker can resume and evaluation produces measured results', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
  await page.getByLabel('Resilience test').selectOption('worker_crash');
  await page.getByRole('button', { name: 'Start simulation' }).click();
  await expect(page.getByText('Worker interrupted. Progress is preserved.')).toBeVisible();
  await page.getByRole('button', { name: 'Resume recovery' }).click();
  await expect(page.getByText('Verified, staged, and recovered.')).toBeVisible();
  await page.getByRole('button', { name: 'Evaluation lab' }).click();
  await page.getByRole('button', { name: 'Run evaluation' }).first().click();
  await expect(page.getByText('3/3', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Decision quality' })).toBeVisible();
});

test('mobile navigation, modal keyboard, and layout', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Good data. Guarded.' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.getByRole('button', { name: 'Open navigation' }).click();
  await page.getByRole('button', { name: 'Data lineage', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Data lineage', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('workspace and simulator pass automated accessibility checks', async ({ page }) => {
  await page.goto('/');
  await page.waitForFunction(() => !document.querySelector('.connection-banner'));
  for (const view of ['Overview', 'Incidents', 'Data lineage', 'Evidence library', 'Settings']) {
    await page.getByRole('button', { name: view, exact: true }).click();
    await page.locator('.loading-detail').waitFor({ state: 'hidden' });
    const result = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
      .analyze();
    expect(result.violations, `Accessibility violations on ${view}`).toEqual([]);
  }
  await page.getByRole('button', { name: 'Simulate incident', exact: true }).click();
  await page.getByRole('dialog').evaluate(async (dialog) => {
    await Promise.all(dialog.getAnimations().map((animation) => animation.finished));
  });
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze();
  expect(result.violations).toEqual([]);
});
