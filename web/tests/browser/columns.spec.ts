import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';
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

test('from a number on a dashboard to the rows that came too late for it, and to their run', async ({
  page,
}) => {
  await open(page, `&table=${DASHBOARD}`);
  // it says what it is without a hover
  const asked = page.locator('.card').getByRole('group', { name: 'net_revenue_eur' });
  await expect(asked.getByRole('button')).toHaveText(['10,599.0320 Dec']);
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

test('a card marks the columns that hold personal data', async ({ page }) => {
  await open(page, '&table=warehouse.silver.customers');
  await page.locator('.about').click();
  const marked = page.locator('.sheet li').filter({ has: page.getByLabel('Personal data') });
  await expect(marked).toHaveText([/name/, /email/]);
  await marked.last().hover();
  await expect(page.locator('.tip')).toContainText('Personal data');
});

test('from a table to one of its columns, on to another, and back to the map', async ({ page }) => {
  await open(page, '&table=warehouse.exposed.net_sales_daily');
  await page.locator('.about').click();
  await page
    .locator('.card')
    .getByRole('button', { name: /net_revenue_eur/ })
    .click();
  await expect
    .poll(async () => (await tiles(page)).keys)
    .toContain('warehouse.ds_source.partner_returns|amount');
  const [x, y] = await middle(page, 'warehouse.gold.daily_sales|revenue_eur');
  await page.mouse.move(x, y);
  await expect(page.locator('.tip')).toContainText('revenue_eur of gld_daily_sales');
  await page.mouse.click(x, y);
  await page.locator('.card').getByRole('button', { name: 'Follow' }).click();
  await expect(page.getByRole('region', { name: 'Open column' })).toContainText('gld_daily_sales');
  await page.goBack();
  await expect(page.getByRole('region', { name: 'Open column' })).toContainText('exp_net_sales_daily');
  // the card first, then the column
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await expect.poll(async () => (await tiles(page)).kind).toBe('lanes');
});

test('a column is found by its name', async ({ page }) => {
  await open(page, '');
  await page.keyboard.press('/');
  await page.getByRole('combobox', { name: 'Find a table' }).fill('net_rev');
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

/** PipeOPS with a warehouse behind the page. It knows one number, and the rows it was asked for last. */
async function answer(page: Page) {
  const asked: { text?: string; in?: string; column?: string; hit?: string; beside?: string }[] = [];
  const place = { table: 'warehouse.exposed.net_sales_daily', column: 'net_revenue_eur' };
  const row = { order_date: '2026-12-20' };
  await page.route('**/graphs/index.json', async (r) => {
    const known: { id: string }[] = await (await r.fetch()).json();
    await r.fulfill({ json: known.map((g) => ({ ...g, ask: true })) });
  });
  await page.route('**/graphs/pplk8s/ask', async (r) => {
    const question = r.request().postDataJSON();
    asked.push(question);
    if (question.beside)
      return r.fulfill({
        json: {
          ...place,
          id: question.beside,
          at: '2028',
          row: { order_date: '2026-12-21' },
          value: '4970.02',
        },
      });
    if (question.hit === 'its-row')
      return r.fulfill({ json: { ...place, id: 'eaf065a98c924341', at: '2027', row, value: '10599.03' } });
    const hits = question.text === '1,234' ? [] : [{ ...place, hit: 'its-row', row }];
    return r.fulfill({ json: { hits, more: false, silent: 0 } });
  });
  return asked;
}

test('a number someone saw leads to its rows, also when Enter comes before the answer', async ({ page }) => {
  const asked = await answer(page);
  await open(page, '');
  await page.keyboard.press('/');
  await page.keyboard.type('10,599.03');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('region', { name: 'Open number' })).toContainText('10,599.03');
  expect(asked).toEqual([{ text: '10,599.03' }, { hit: 'its-row' }]);

  // and from there to another row of the same column
  await page.locator('button.which').click();
  await expect(page.getByRole('combobox', { name: 'Row of net_revenue_eur' })).toBeFocused();
  await page.getByRole('option', { name: '20 Dec' }).click();
  await expect(page.locator('.finder')).toHaveCount(0);
  const column = { in: 'warehouse.exposed.net_sales_daily', column: 'net_revenue_eur' };
  expect(asked.slice(2)).toEqual([{ text: '', ...column }, { hit: 'its-row' }]);
});

test('a number goes next to that of the day before, and one press shows where they part', async ({
  page,
}) => {
  const asked = await answer(page);
  let compared = false;
  await page.route(/values\/8de08872ab294e00\.json/, async (r) => {
    const { against, ...alone } = await (await r.fetch()).json();
    await r.fulfill({ json: compared ? { ...alone, against } : alone });
  });
  await open(page, '&value=8de08872ab294e00');
  const strip = page.getByRole('region', { name: 'Open number' });
  await expect(strip).toContainText('4,970.02');
  await expect(strip).not.toContainText('10,599.03');
  compared = true;
  const before = strip.getByRole('button', { name: 'Day before' });
  await before.click();
  await expect(strip).toContainText('15 fewer rows came in from synthetic_orders');
  expect(asked).toEqual([{ beside: '8de08872ab294e00', days: null }]);
  await expect(before).toHaveAttribute('aria-pressed', 'true');

  await strip.getByRole('button', { name: 'synthetic_orders' }).click();
  await expect(page.locator('.card')).toContainText('28 rows, and 42 on 20 Dec');

  await before.click();
  await expect(strip).not.toContainText('10,599.03');
});

test('a failed test shows the rows it refuses, a few at a time, and one leads to its source', async ({
  page,
}) => {
  await answer(page);
  const table = 'warehouse.exposed.net_sales_daily';
  await page.route('**/graphs/pplk8s.json', async (r) => {
    const file = await (await r.fetch()).json();
    const node = file.nodes.find((n: { id: string }) => n.id === table);
    const test = { is: 'unique', state: 'fail', test: 'one_row_a_day' };
    node.columns.find((c: { name: string }) => c.name === 'order_date').tests = [test];
    await r.fulfill({ json: file });
  });
  const asked: object[] = [];
  let left = 12;
  await page.route('**/graphs/pplk8s/ask', async (r) => {
    const question = r.request().postDataJSON();
    if (!question.refused) return r.fallback();
    asked.push(question);
    const rows = Array.from({ length: Math.min(10, left - question.skip) }, (_, i) => {
      const day = String(question.skip + i + 1).padStart(2, '0');
      return {
        hit: 'its-row',
        table,
        column: 'order_date',
        row: { order_date: `2026-12-${day}` },
        beside: {},
        times: 2,
      };
    });
    await r.fulfill({ json: { rows, all: left, most: 100 } });
  });
  await open(page, `&table=${table}`);
  const line = page.locator('.card').getByRole('button', { name: 'Rows with the same order_date' });
  await line.click();
  const rows = page.locator('.refused button');
  await expect(rows).toHaveCount(11);
  await rows.filter({ hasText: '+2 more' }).click();
  await expect(rows).toHaveCount(12);
  const question = { in: table, refused: 'one_row_a_day' };
  expect(asked).toEqual([
    { ...question, skip: 0 },
    { ...question, skip: 10 },
  ]);

  await line.click();
  await expect(rows).toHaveCount(0);
  left = 0;
  await line.click();
  await expect(page.locator('.refused')).toHaveText('None any more, as the table is now');
  left = 1;
  await line.click();
  await line.click();
  await rows.filter({ hasText: '1 Dec' }).click();
  await expect(page.getByRole('region', { name: 'Open number' })).toContainText('10,599.03');
});

test('a number that is not on a dashboard says so', async ({ page }) => {
  const asked = await answer(page);
  await open(page, `&table=${DASHBOARD}`);
  await page.locator('.card').getByRole('button', { name: 'A number' }).click();
  await page.keyboard.type('1,234');
  await expect(page.locator('.finder')).toContainText(
    'Not in Finance daily net sales dashboard, as a row or a total over days.',
  );
  expect(asked).toEqual([{ text: '1,234', in: DASHBOARD }]);
});

test('a number in a closed table is not said to be missing, and there is someone to ask', async ({
  page,
}) => {
  const closed = 'warehouse.gold.daily_sales';
  await answer(page);
  await page.route('**/graphs/pplk8s.json', async (r) => {
    const file = await (await r.fetch()).json();
    const node = file.nodes.find((n: { id: string }) => n.id === closed);
    Object.assign(node, { restricted: true, sensitivity: 'confidential', owner: 'Finance', columns: [] });
    await r.fulfill({ json: { ...file, audience: 'internal' } });
  });
  await open(page, `&table=${closed}`);
  await expect(page.locator('.card')).toContainText('Closed, ask Finance');
  await page.keyboard.press('/');
  await page.keyboard.type('1,234');
  await expect(page.locator('.finder')).toContainText('Not in what is open to you');
  await expect(page.locator('.finder')).toContainText('1 table closed to you, ask Finance');
});

test('a page with nothing behind it does not offer to look for numbers', async ({ page }) => {
  await open(page, `&table=${DASHBOARD}`);
  await expect(page.locator('.card').getByRole('button', { name: 'A number' })).toHaveCount(0);
  await page.keyboard.press('/');
  await page.keyboard.type('1,234');
  await expect(page.locator('.finder')).toContainText('No table or column is called that.');
});

test('a loaded column that could go empty unseen says so, and all of them can be found', async ({ page }) => {
  await open(page, '&table=warehouse.ds_source.synthetic_ad_spend');
  const card = page.locator('.card');
  await page.locator('.about').click();
  const sign = { name: 'No test would notice if its values stopped coming' };
  await expect(card.getByRole('button', { name: /clicks/ }).getByRole('img', sign)).toBeVisible();
  await expect(card.getByRole('button', { name: /\bspend$/ }).getByRole('img', sign)).toHaveCount(0);
  await open(page, '&only=known:gaps nobody would notice');
  await expect.poll(async () => (await tiles(page)).keys).toContain('warehouse.ds_source.synthetic_ad_spend');
  expect((await tiles(page)).keys).not.toContain('warehouse.silver.ad_spend');
});

test('who uses a column is named, and who may use it apart from them', async ({ page }) => {
  await open(page, '&column=warehouse.exposed.sales_by_country_daily|orders');
  await expect.poll(async () => (await tiles(page)).kind).toBe('path');
  const readers = () =>
    page.evaluate(() => {
      const { tiles } = window.lineage!.scene.view;
      return tiles.filter((t) => t.takes).map((t) => [t.name, t.takes!.unsure ?? t.takes!.names.join()]);
    });
  // both dashboards that read this table name their columns, and this is not one of them
  expect(await readers()).toEqual([]);
  await open(page, '&column=warehouse.silver.returns|reason');
  await expect.poll(readers).toContainEqual(['Sales overview', true]);
  const [x, y] = await middle(page, 'dashboard:superset:1');
  await page.mouse.move(x, y);
  await expect(page.locator('.tip')).toContainText('Nobody could tell which ones it reads');
  await page.mouse.click(x, y);
  await expect(page.locator('.card')).toContainText('Sales overview');
});

test('every column on a path says which table it is in, in a low window too', async ({ page }) => {
  await page.addInitScript(() => {
    const { fillText } = CanvasRenderingContext2D.prototype;
    CanvasRenderingContext2D.prototype.fillText = function (...a) {
      ((window as { written?: string[] }).written ??= []).push(a[0]);
      return fillText.apply(this, a);
    };
  });
  const written = () => page.evaluate(() => (window as { written?: string[] }).written);
  for (const [width, height] of [
    [393, 659],
    [852, 393],
  ]) {
    await page.setViewportSize({ width, height });
    await open(page, '&column=warehouse.silver.returns|reason');
    await page.reload();
    await expect.poll(written).toContain('slv_returns');
    expect(await written()).toContain('lgc_daily_net_sales');
  }
});

test('a total of many rows is asked for on its own when single rows fit too', async ({ page }) => {
  const asked = await answer(page);
  const over = { column: 'order_date', from: '2026-12-15', to: '2026-12-21' };
  const place = { table: 'warehouse.exposed.net_sales_daily', column: 'net_revenue_eur' };
  await page.route('**/graphs/pplk8s/ask', async (r) => {
    if (!r.request().postDataJSON().sums) return r.fallback();
    asked.push(r.request().postDataJSON());
    const hits = [{ ...place, hit: 'its-total', row: {}, over }];
    await r.fulfill({ json: { hits, more: false, silent: 0, summed: true } });
  });
  await open(page, '');
  await page.keyboard.press('/');
  await page.keyboard.type('45,695.44');
  await page.getByRole('button', { name: 'Look for a total' }).click();
  const hit = page.getByRole('option', { name: '15 Dec to 21 Dec' });
  await expect(hit).toContainText('net_revenue_eur added up in');
  await expect(page.getByRole('button', { name: 'Look for a total' })).toHaveCount(0);
  expect(asked).toEqual([{ text: '45,695.44' }, { text: '45,695.44', sums: true }]);
});
test('a metric is found by its name, and its card says what it is and lights what it is made of', async ({
  page,
}) => {
  await open(page, '');
  await page.keyboard.press('/');
  await page.keyboard.type('active customers');
  await expect(page.locator('.finder li')).toHaveText(/Active customers\s*Distinct customers/);
  await page.keyboard.press('Enter');
  const card = page.locator('.card');
  await expect(card.getByRole('heading')).toHaveText('Metrics agent');
  await expect(card).toContainText('8 days missing in 6 of 56 metrics');
  await expect(card.getByRole('button', { name: 'Active customers', pressed: true })).toBeVisible();
  await expect(card.locator('.defined')).toContainText('count_distinct(customer_id)');
  await expect(card.locator('.defined')).toBeInViewport();
  // those that lack days come first
  await expect(card.locator('.parts button').first()).toHaveText('Damaged-return share');
});

test('an agent says which of its answers used figures that were wrong right then', async ({ page }) => {
  await open(page, '&table=consumer:metrics_agent');
  const answers = page.getByRole('group', { name: 'Answers with wrong figures' });
  await expect(answers).toHaveText('4 of 7 answers used wrong figures');
  await answers.getByRole('button').click();
  await expect(answers.getByRole('button')).toHaveCount(5);
  await answers.getByRole('button', { name: 'Return rate' }).click();
  await expect(page.locator('.defined')).toBeInViewport();
});
