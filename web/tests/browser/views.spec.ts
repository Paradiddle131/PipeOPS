import type { Page, Route } from '@playwright/test';
import { expect, test } from './test.ts';

const PAYROLL = 'demo.raw_people__payroll';
/** A small platform with one secret table, or without it, as for someone who is not cleared. */
const file = (cleared: boolean) => {
  const node = (id: string, stage: string, sensitivity: string) => ({
    ...{ id, name: id.split('.')[1], kind: 'model', stage, domain: 'people', status: 'ok', sensitivity },
    sensitivity_inherited: sensitivity,
  });
  return {
    schema_version: '1',
    platform: 'demo',
    generated_at: '2026-01-01T00:00:00Z',
    audience: cleared ? 'secret' : 'internal',
    nodes: [
      node('demo.headcount', 'mart', 'internal'),
      node('demo.teams', 'raw', 'internal'),
      ...(cleared ? [node(PAYROLL, 'raw', 'secret')] : []),
    ],
    edges: [
      { from: 'demo.teams', to: 'demo.headcount' },
      ...(cleared ? [{ from: PAYROLL, to: 'demo.headcount' }] : []),
    ],
  };
};
async function platform(page: Page, cleared: boolean) {
  await page.unrouteAll();
  const answer = (json: unknown) => (route: Route) => route.fulfill({ json });
  await page.route('**/graphs/index.json', answer([{ id: 'demo', name: 'Demo' }]));
  await page.route('**/graphs/demo.json', answer(file(cleared)));
}
const reload = async (page: Page, hash: string) => {
  await page.goto('about:blank');
  await page.goto(`/${hash}`);
  await page.waitForFunction(() => window.lineage);
};
const button = { name: 'Keep or share this view' };

test('a view of a secret table is kept, and its name is in no link and on no map that was cut', async ({
  page,
}) => {
  await platform(page, true);
  await reload(page, `#graph=demo&table=${PAYROLL}`);
  await expect(page.locator('.card')).toContainText('payroll');
  await expect.poll(() => page.url()).not.toContain('payroll');
  const link = new URL(page.url()).hash;
  await page.getByRole('button', button).click();
  await page.getByRole('button', { name: 'Keep', exact: true }).click();
  await expect(page.locator('.kept')).toHaveText(/payroll/);

  await reload(page, link);
  await expect(page.locator('.card')).toContainText('payroll');

  await platform(page, false);
  await reload(page, link);
  await expect(page.getByText('something that is not on this map')).toBeVisible();
  await page.getByRole('button', button).click();
  await expect(page.locator('.views')).toBeVisible();
  await expect(page.locator('.kept')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.locator('.views')).toBeHidden();
  await page.keyboard.press('/');
  await page.getByRole('textbox').fill('payroll');
  await expect(page.getByText('No table or column is called that')).toBeVisible();
  const said = await page.evaluate(() => document.documentElement.outerHTML);
  expect(said.replace('value="payroll"', '')).not.toContain('payroll');
});

test('a kept view opens as it was, also after a reload', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=owner:Sales+team&sort=slow');
  await page.getByRole('button', button).click();
  await page.getByRole('textbox', { name: 'Name of this view' }).fill('Monday');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Forget Monday' })).toBeVisible();
  await reload(page, '#graph=made-up-130');
  await page.getByRole('button', button).click();
  await page.getByRole('button', { name: 'Monday', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Only Sales team' })).toBeVisible();
  expect(page.url()).toContain('sort=slow');
  await page.goBack();
  await expect(page.getByRole('button', { name: 'Only Sales team' })).toBeHidden();
});

test('a card says who read a table, and a press shows everything they read', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=known:shows+more+than+its+label');
  const key = await page.evaluate(() => window.lineage!.scene.view.tiles[0].key);
  await reload(page, `#graph=made-up-130&table=${key}`);
  await expect(page.locator('.card')).toContainText('Internal, shows');
  const reader = page.locator('.readers button').first();
  await reader.hover();
  await expect(page.locator('.tip')).toContainText('@shop.example');
  await reader.click();
  await expect(page.getByRole('button', { name: /^Only .*@shop.example$/ })).toBeVisible();
  const read = await page.evaluate(() =>
    window.lineage!.scene.view.tiles.every((t) => t.more || t.access!.reads.length > 0),
  );
  expect(read).toBe(true);
  await page.getByRole('button', { name: 'Keep or share this view' }).click();
  await expect(page.locator('.views')).toContainText('which not everyone may know');
});

test('the tables nobody uses say what they cost, and a heavy query shows its SQL', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=known:nobody+uses+it');
  await expect(page.locator('.rules')).toContainText(/\d (s|min)/);
  await reload(page, '#graph=made-up-130&sort=ask');
  const key = await page.evaluate(() => {
    const heavy = window.lineage!.scene.view.tiles.filter((t) => t.access?.queries.length);
    return heavy[0].key;
  });
  await reload(page, `#graph=made-up-130&table=${key}`);
  await page.locator('.queries button').first().click();
  await expect(page.locator('.queries code')).toContainText('select');
});
