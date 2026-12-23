import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';

/** Where a table is in the window, and how high its name is there. */
const spot = (page: Page, key: string) =>
  page.evaluate((key) => {
    const [stage, { view, boxes, camera, width }] = [...window.lineage!.panes].at(-1)!;
    const area = stage.getBoundingClientRect();
    const by = area.width / width;
    const box = boxes[view.byKey.get(key)!];
    return {
      x: area.left + (box.x * camera.zoom + camera.x) * by,
      y: area.top + (box.y * camera.zoom + camera.y) * by,
      name: 25 * camera.zoom * by,
      by,
    };
  }, key);
const settled = async (page: Page, key: string) => {
  let last = '';
  await expect(async () => {
    const now = JSON.stringify(await spot(page, key));
    const same = now === last;
    last = now;
    expect(same).toBe(true);
  }).toPass({ intervals: [150] });
  return spot(page, key);
};
const choose = async (page: Page, size: string) => {
  await page.getByRole('button', { name: 'Settings' }).click();
  await page.getByRole('button', { name: size }).click();
  await page.keyboard.press('Escape');
};
const ORDERS = 'warehouse.silver.orders';

test('each size makes tables and buttons smaller, and it is kept', async ({ page }) => {
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  const find = page.getByRole('button', { name: 'Find a table' });
  const names = [(await settled(page, ORDERS)).name];
  const buttons = [(await find.boundingBox())!.width];
  for (const size of ['Medium', 'Small']) {
    await choose(page, size);
    names.push((await settled(page, ORDERS)).name);
    buttons.push((await find.boundingBox())!.width);
  }
  for (const list of [names, buttons]) {
    expect(list[1]).toBeLessThan(list[0] * 0.95);
    expect(list[2]).toBeLessThan(list[1] * 0.95);
  }
  await page.reload();
  await page.waitForFunction(() => window.lineage);
  expect((await settled(page, ORDERS)).name).toBeCloseTo(names[2], 1);
});

test('a small map is where the pointer is', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('size', '"small"'));
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  const before = await settled(page, ORDERS);
  await page.mouse.move(before.x, before.y);
  const tip = page.locator('.tip');
  await expect(tip).toContainText('orders');
  const box = (await tip.boundingBox())!;
  expect(Math.abs(box.y + box.height / 2 - before.y)).toBeLessThan(4);
  // the wheel zooms to the table under it
  await page.mouse.wheel(0, -300);
  const near = await settled(page, ORDERS);
  expect(near.name).toBeGreaterThan(before.name * 1.2);
  expect(Math.hypot(near.x - before.x, near.y - before.y)).toBeLessThan(2);
  // and the map goes as far as the pointer
  await page.mouse.move(700, 500);
  await page.mouse.down();
  await page.mouse.move(640, 470, { steps: 4 });
  await page.mouse.up();
  const dragged = await settled(page, ORDERS);
  expect(dragged.x - near.x).toBeCloseTo(-60, 0);
  expect(dragged.y - near.y).toBeCloseTo(-30, 0);
  await page.mouse.click(dragged.x, dragged.y);
  await expect(page.locator('.card h2')).toHaveText('slv_orders');
  // an edge follows the pointer too
  const card = page.locator('.card');
  const wide = (await card.boundingBox())!.width;
  const edge = (await page.getByRole('separator', { name: 'Width of the card' }).boundingBox())!;
  await page.mouse.move(edge.x + edge.width / 2, edge.y + edge.height / 2);
  await page.mouse.down();
  await page.mouse.move(edge.x + edge.width / 2 - 90, edge.y + edge.height / 2, { steps: 3 });
  await page.mouse.up();
  expect((await card.boundingBox())!.width - wide).toBeCloseTo(90, 0);
});

test('on a medium phone no name of a run starts off the screen', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('size', '"medium"'));
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto('/#graph=made-up-130&runs=1');
  await page.locator('.run.failed').first().click();
  await page.waitForFunction(() => window.lineage?.scene.view.kind === 'time');
  const left = () =>
    page.evaluate(() => {
      const { boxes, camera } = window.lineage!.scene;
      return Math.min(...boxes.map((b) => (b.x - b.width / 2) * camera.zoom + camera.x));
    });
  // the camera may still be on its way
  await expect.poll(left).toBeGreaterThanOrEqual(0);
});

for (const [graph, width, height] of [
  ['pplk8s', 393, 659],
  ['made-up-700', 393, 659],
  ['pplk8s', 820, 1106],
  ['made-up-700', 393, 852],
] as const)
  test(`a smaller size shows more of ${graph} at ${width} x ${height}, with names that can be read`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height });
    await page.goto(`/#graph=${graph}`);
    const shown = () =>
      page.evaluate(() => {
        const [[stage, { view, boxes, camera, picture, width }]] = [...window.lineage!.panes];
        const { stops, sheets } = picture.pages!;
        const far = (stop: number) => Math.abs(stop * camera.zoom + camera.x - width / 2);
        const on = sheets[stops.reduce((best, stop, i) => (far(stop) < far(stops[best]) ? i : best), 0)];
        const low = Math.max(...boxes.map((b) => (b.y + b.height / 2) * camera.zoom + camera.y));
        return {
          tables: on.tiles.filter((i) => !view.tiles[i].more).length,
          name: (25 * camera.zoom * stage.getBoundingClientRect().width) / width,
          clear: low <= (document.querySelector<HTMLElement>('.dock')?.offsetTop ?? stage.clientHeight) + 4,
        };
      });
    await page.waitForFunction(() => window.lineage);
    const { tables } = await shown();
    await choose(page, 'Small');
    await expect.poll(async () => (await shown()).tables).toBeGreaterThan(tables * 1.15);
    const small = await shown();
    expect(small.name).toBeGreaterThan(8);
    expect(small.clear).toBe(true);
  });

for (const size of ['Large', 'Small'])
  for (const rest of ['', '&only=-owner:Sales+team'])
    test(`all layers end above the buttons of a phone at size ${size}${rest && ' with a filter'}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: 375, height: 667 });
      await page.goto(`/#graph=made-up-700${rest}`);
      await page.waitForFunction(() => window.lineage);
      if (size !== 'Large') await choose(page, size);
      const over = () =>
        page.evaluate(() => {
          const { boxes, camera } = window.lineage!.scene;
          const low = Math.max(...boxes.map((b) => (b.y + b.height / 2) * camera.zoom + camera.y));
          return low - document.querySelector<HTMLElement>('.dock')!.offsetTop;
        });
      await expect.poll(over).toBeLessThan(6);
    });
