import { expect, test } from './test.ts';

test('a card says which tables join this one, on what, and which of them dbt declares', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=warehouse.silver.orders');
  const joins = page.locator('.joins');
  await expect(joins.locator('li')).toHaveCount(0);
  await page.getByRole('button', { name: /^One row per order.*Joins 3/ }).click();
  await expect(joins.locator('li')).toHaveText([/slv_customers\s*customer_id/, /order_id/, /order_id/]);

  const declared = joins.getByRole('img', { name: 'Declared in dbt' });
  await expect(declared).toHaveCount(2);
  const customers = joins.locator('li').first().getByRole('button');
  await customers.hover();
  await expect(page.locator('.tip')).toContainText('Declared in dbt, and in the SQL of 2 tables');
  await joins.getByRole('button', { name: /brz_partner_returns/ }).hover();
  await expect(page.locator('.tip')).toContainText('Not declared, only seen in the SQL of 1 table');

  await customers.click();
  await expect(page.locator('.card h2')).toHaveText('slv_customers');
  await expect(joins.locator('li')).toHaveCount(0);
});
