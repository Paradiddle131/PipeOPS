import { expect, test, type Page } from '@playwright/test';
import type {} from '../../src/canvas/Painter.ts';

const DASHBOARD = 'exposure.pplk8s.finance_dashboard';
const tiles = (page: Page) =>
  page.evaluate(() => {
    const { view, selected } = window.lineage!.scene;
    return {
      kind: view.kind,
      keys: view.tiles.map((t) => t.key),
      selected: selected === null ? null : view.tiles[selected].key,
    };
  });
/** Once nothing moves any more, the middle of a tile. */
async function middle(page: Page, key: string) {
  const read = () =>
    page.evaluate((key) => {
      const { view, boxes, camera } = window.lineage!.scene;
      const b = boxes[view.byKey.get(key)!];
      return [b.x * camera.zoom + camera.x, b.y * camera.zoom + camera.y];
    }, key);
  let before = '';
  await expect
    .poll(async () => {
      const now = String(await read());
      const still = now === before;
      before = now;
      return still;
    })
    .toBe(true);
  return (await read()) as [number, number];
}
async function open(page: Page, hash: string) {
  await page.goto(`/#graph=pplk8s${hash}`);
  await page.waitForFunction(() => window.lineage);
}

let problems: string[];
test.beforeEach(({ page }) => {
  problems = [];
  page.on('pageerror', (e) => problems.push(e.message));
  page.on('console', (m) => m.type() === 'error' && problems.push(m.text()));
});
test.afterEach(() => expect(problems).toEqual([]));

test('from a number on a dashboard to the rows that came too late for it, and to their run', async ({
  page,
}) => {
  await open(page, `&table=${DASHBOARD}`);
  await page.locator('.card').getByRole('button', { name: '10,599.03' }).click();
  await expect.poll(() => tiles(page)).toMatchObject({ kind: 'path' });
  await page.getByRole('button', { name: /5 rows of partner_returns came too late/ }).click();
  await expect
    .poll(() => tiles(page))
    .toMatchObject({ selected: 'warehouse.ds_source.partner_returns|amount' });
  await expect(page.locator('.cells li.late')).toHaveCount(5);
  await expect(page.locator('.cells li').filter({ hasText: 'Loaded again since' })).toHaveText(/144\.03/);
  await page.getByRole('button', { name: 'Open its run' }).click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText('returns_file_arrival');
  await page.goBack();
  await expect.poll(() => tiles(page)).toMatchObject({ kind: 'path' });
});

test('from a table to one of its columns, on to another, and back to the map', async ({ page }) => {
  await open(page, '&table=warehouse.exposed.net_sales_daily');
  await page.locator('.card').getByRole('button', { name: 'net_revenue_eur', exact: true }).click();
  await expect
    .poll(async () => (await tiles(page)).keys)
    .toContain('warehouse.ds_source.partner_returns|amount');
  const [x, y] = await middle(page, 'warehouse.gold.daily_sales|revenue_eur');
  await page.mouse.move(x, y);
  await expect(page.locator('.tip')).toContainText('revenue_eur of gld_daily_sales');
  await page.mouse.click(x, y);
  await page.locator('.card').getByRole('button', { name: 'Follow' }).click();
  await expect(page.getByRole('region', { name: 'Open column' })).toContainText('gld_daily_sales');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('region', { name: 'Open column' })).toContainText('exp_net_sales_daily');
  await page.getByRole('button', { name: 'Close' }).last().click();
  await expect.poll(async () => (await tiles(page)).kind).toBe('lanes');
});

test('a column is found by its name', async ({ page }) => {
  await open(page, '');
  await page.keyboard.press('/');
  await page.getByRole('textbox', { name: 'Find a table' }).fill('net_rev');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('region', { name: 'Open column' })).toContainText('net_revenue_eur');
});

test('a number with personal data shows its way and none of its values', async ({ page }) => {
  await open(page, '&table=warehouse.exposed.outreach_activation');
  await page.locator('.card .number').click();
  await expect(page.getByRole('region', { name: 'Open number' })).toContainText('email');
  const [x, y] = await middle(page, 'warehouse.silver.partner_contacts|email');
  await page.mouse.click(x, y);
  await expect(page.locator('.card')).toContainText('left out because it is personal');
});
