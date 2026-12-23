import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';

const keys = (page: Page) =>
  page.evaluate(() => window.lineage!.scene.view.tiles.flatMap((t) => t.more?.keys ?? t.key).sort());
const END = 'people.output.employees';
const START = 'finance.source.invoices';

async function open(page: Page, rest: string) {
  await page.goto(`/#graph=made-up-700&follow=${END}${rest}`);
  await page.waitForFunction(() => window.lineage);
}

test('finding a second table while one is followed shows only what lies between', async ({ page }) => {
  await open(page, '');
  const around = await keys(page);
  await page.keyboard.press('/');
  await page.getByRole('combobox').fill('stripe invoices');
  await expect(page.getByRole('option', { name: /^Stripe invoices daily/ })).toContainText('Not connected');
  const row = page.getByRole('option', { name: /^Stripe invoices ?Before/ });
  const count = Number(/(\d+) between/.exec((await row.textContent())!)![1]);
  await row.click();
  await expect.poll(async () => (await keys(page)).length).toBe(count + 2);
  const way = await keys(page);
  expect(way).toEqual(expect.arrayContaining([START, END]));
  expect(page.url()).toContain(`to=${START}`);

  // the address alone leads there too
  await page.reload();
  await page.waitForFunction(() => window.lineage);
  expect(await keys(page)).toEqual(way);
  await page.getByRole('button', { name: 'Show all around Employees dashboard' }).click();
  await expect.poll(() => keys(page)).toEqual(around);
  await page.goBack();
  await expect.poll(() => keys(page)).toEqual(way);
  await page.keyboard.press('Escape');
  await expect.poll(() => keys(page)).toEqual(around);
});

test('on a phone the card of a second table opens the way to it', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 780 });
  await open(page, '&before=5&table=finance.staging.invoices');
  await page.locator('.card').getByRole('button', { name: '2 between' }).click();
  await expect.poll(async () => (await keys(page)).length).toBe(4);
  await expect(page.locator('.card')).toBeHidden();
});

test('two tables that are not connected are said to be so', async ({ page }) => {
  await open(page, '&to=finance.source.invoices_daily');
  await expect(page.locator('.lost')).toContainText('Nothing leads from one');
  await page.getByRole('button', { name: 'Close this message' }).click();
  await expect(page.locator('.lost')).toBeHidden();
  expect(page.url()).toContain(`follow=${END}`);
  expect(page.url()).not.toContain('to=');
});
