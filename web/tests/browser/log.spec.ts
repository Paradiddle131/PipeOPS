import { expect, test } from '@playwright/test';

test('a problem says whom it reaches, and a press on it leads to the lines of the log', async ({ page }) => {
  await page.goto('/#graph=made-up-130');
  await page.waitForFunction(() => window.lineage);
  await page.locator('.health .failed').click();
  await page.locator('.hit').first().hover();
  await expect(page.locator('.tip')).toContainText('team');
  await page.locator('.holds .broken button').first().click();
  await expect(page.locator('.log pre')).toContainText('Database Error');
  await expect(page.locator('.log p')).toContainText(/\d of \d+ lines/);
  await page.locator('button.reason').click();
  await expect(page.locator('.log pre')).toHaveCount(0);
});
