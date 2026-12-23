import { expect, test } from './test.ts';

const ORDERS = '/#graph=pplk8s&table=warehouse.silver.orders';

test('a press on what a table is draws its columns, with their tests on hover', async ({ page }) => {
  await page.goto(ORDERS);
  const card = page.locator('.card');
  const line = card.getByRole('button', { name: /^One row per order/ });
  await expect(card.locator('.sheet li')).toHaveCount(0);
  await line.click();
  await expect(line).toHaveAttribute('aria-expanded', 'true');
  const customer = card.locator('.sheet').getByRole('button', { name: /^123 customer_id/ });
  await expect(customer.getByRole('img')).toHaveCount(2);
  await customer.hover();
  const tip = page.locator('.tip');
  await expect(tip).toContainText('integer');
  await expect(tip).toContainText('Always one of slv_customers');
  await expect(card.getByRole('link', { name: 'Open its SQL' })).toHaveAttribute(
    'href',
    /github\.com\/.+\/blob\/[0-9a-f]{40}\/.+slv_orders\.sql$/,
  );
  await customer.click();
  await expect(page).toHaveURL(/column=/);
});

test('the search also finds a table and a column by what is said about them, last', async ({ page }) => {
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  await page.keyboard.press('/');
  await page.getByRole('combobox').fill('latest load');
  const found = page.locator('.finder li');
  await expect(found.filter({ hasText: 'One row per order, latest load wins' })).toHaveCount(1);
  await page.getByRole('combobox').fill('cancelled');
  await expect(found.first()).toContainText('Cancelled orders');
  await expect(found.nth(1)).toContainText('orders_cancelled');
  await expect(found.filter({ hasText: 'placed, shipped or cancelled' }).first()).toContainText('status');
});

test('a table that is called what someone types comes first, and changes to the code take one line', async ({
  page,
}) => {
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  await page.keyboard.press('/');
  await page.getByRole('combobox').fill('orders');
  await expect(page.locator('.finder li').first()).toContainText('slv_orders');
  await page.getByRole('combobox').fill('daily');
  const chips = page.getByRole('group', { name: 'Show only tables with' }).getByRole('button');
  await expect(chips.first()).toContainText('“daily” in the name');
  await expect(chips).toHaveCount(2);
  await chips.last().click();
  await expect(chips).toHaveCount(4);
});

test('all layers have names of one size', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 860 });
  await page.goto('/#graph=made-up-700');
  await page.waitForFunction(() => window.lineage);
  const names = page.locator('.stages > div');
  await expect(names).toHaveCount(6);
  const sizes = await names.evaluateAll((all) => all.map((el) => getComputedStyle(el).fontSize));
  expect(new Set(sizes).size).toBe(1);
});
