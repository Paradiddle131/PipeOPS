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
const button = { name: 'This view' };

test('a view of a secret table is kept, and its name is in no link and on no map that was cut', async ({
  page,
}) => {
  await platform(page, true);
  await reload(page, `#graph=demo&table=${PAYROLL}`);
  await expect(page.locator('.card')).toContainText('payroll');
  await expect.poll(() => page.url()).not.toContain('payroll');
  const link = new URL(page.url()).hash;
  await page.getByRole('button', button).click();
  await page.getByRole('button', { name: 'Save', exact: true }).click();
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
  await page.getByRole('combobox').fill('payroll');
  await expect(page.getByText('No table or column is called that')).toBeVisible();
  const said = await page.evaluate(() => document.documentElement.outerHTML);
  expect(said.replace('value="payroll"', '')).not.toContain('payroll');
});

test('a kept view opens as it was, also after a reload', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=owner:Sales+team&sort=slow');
  await page.getByRole('button', button).click();
  await page.getByRole('textbox', { name: 'Name of this view' }).fill('Monday');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Delete Monday' })).toBeVisible();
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
  await page.getByRole('button', { name: /^Read by \d/ }).click();
  const reader = page.locator('.readers button').first();
  await reader.hover();
  await expect(page.locator('.tip')).toContainText('@shop.example');
  await reader.click();
  await expect(page.getByRole('button', { name: /^Only .*@shop.example$/ })).toBeVisible();
  const read = await page.evaluate(() =>
    window.lineage!.scene.view.tiles.every((t) => t.more || t.access!.reads.length > 0),
  );
  expect(read).toBe(true);
  await page.getByRole('button', { name: 'This view' }).click();
  await expect(page.locator('.views')).toContainText('which not everyone may know');
});

test('one place says who saw personal data, and who else may', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=known:personal+data');
  const panel = page.getByRole('complementary', { name: 'Who reads it' });
  await expect(panel).toContainText(/\d+ saw it, \d+ more may/);
  const table = page.getByRole('row').nth(1);
  const name = await table.getByRole('rowheader').innerText();
  await expect(table.getByRole('img', { name: /may, but never did$/ }).first()).toBeVisible();
  await table
    .getByRole('img', { name: / saw it/ })
    .first()
    .hover();
  await expect(page.locator('.tip')).toContainText('Personal:');
  await table.getByRole('rowheader').getByRole('button').click();
  await expect(page.locator('.card h2')).toContainText(name.trim());
  await page.getByRole('button', { name: /^Read by .*\d more may/ }).click();
  await expect(page.locator('.readers .may').first()).toBeVisible();
  await page.getByRole('button', { name: 'Close' }).click();
  await panel.getByRole('columnheader').nth(0).getByRole('button').click();
  await expect(page.getByRole('button', { name: /^Only .*@shop.example$/ })).toBeVisible();
});

test('tables that are open to more than their label say to whom', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=known:open+to+more+than+its+label');
  await expect(page.getByRole('complementary', { name: 'Who reads it' })).toContainText('ivo.berg');
  await page.getByRole('button', { name: 'Close' }).click();
  await expect(page.locator('.crowd')).toBeHidden();
  expect(page.url()).not.toContain('known');
});

test('without the rights, who may read is not known', async ({ page }) => {
  await page.route('**/access.json', async (r) => {
    const { rights: _, ...access } = await (await r.fetch()).json();
    await r.fulfill({ json: access });
  });
  await reload(page, '#graph=made-up-130&only=known:personal+data');
  await expect(page.locator('.card')).toContainText('not known who may');
  await expect(page.locator('.did.may')).toHaveCount(1); // Only the one that explains it.
});

test('the tables nobody uses say what they cost', async ({ page }) => {
  await reload(page, '#graph=made-up-130&only=known:nobody+uses+it');
  await expect(page.locator('.rules')).toContainText(/\d (s|min)/);
});

test('the map opens with names and states alone, and remembers what someone switches on', async ({
  page,
}) => {
  const told = () =>
    page.evaluate(() => [...(window.lineage!.scene.view.tiles.find((t) => t.why)?.details ?? ['all'])]);
  await reload(page, '#graph=made-up-130');
  expect(await told()).toEqual([]);
  await page.getByRole('button', button).click();
  const reasons = page.getByRole('button', { name: 'Reasons', exact: true });
  await reasons.click();
  await expect.poll(told).toEqual(['reasons']);
  await reload(page, '#graph=made-up-130');
  expect(await told()).toEqual(['reasons']);
  // a link says what is on, whatever this device usually shows
  await reload(page, '#graph=made-up-130&show=');
  expect(await told()).toEqual([]);
  await reload(page, '#graph=made-up-130');
  await page.getByRole('button', button).click();
  await reasons.click();
  await expect.poll(told).toEqual([]);
  expect(page.url()).not.toContain('show');
});

test('a press on the failures draws what waits for them', async ({ page }) => {
  await reload(page, '#graph=made-up-700');
  // a folded group says no more than its tables do
  expect(
    await page.evaluate(() => window.lineage!.scene.view.tiles.every((t) => t.details?.size === 0)),
  ).toBe(true);
  await page.locator('.health .failed').click();
  await expect
    .poll(() => page.evaluate(() => window.lineage!.scene.view.tiles.some((t) => t.details?.has('waiting'))))
    .toBe(true);
});
