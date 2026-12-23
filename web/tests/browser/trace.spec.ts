import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';
import type {} from '../../src/canvas/Painter.ts';

const look = (page: Page) =>
  page.evaluate(() => {
    const { view, camera, selected, stretch, head, run } = window.lineage!.scene;
    const name = selected === null ? null : view.tiles[selected].name;
    // a camera that went and came back is off by less than anyone can see
    const [x, y] = [Math.round(camera.x * 1000) / 1000, Math.round(camera.y * 1000) / 1000];
    return {
      ...camera,
      x,
      y,
      kind: view.kind,
      count: view.tiles.length,
      run: run?.run.name,
      name,
      stretch,
      head,
    };
  });
/** Where the first tile is that failed, or that has this key. */
const spot = (page: Page, key?: string) =>
  page.evaluate((key) => {
    const { view, boxes, camera } = window.lineage!.scene;
    const t =
      view.tiles.find((t) => (key ? t.key === key : t.status === 'failed' && !t.more)) ?? view.tiles[0];
    const b = boxes[t.index];
    return { key: t.key, x: b.x * camera.zoom + camera.x, y: b.y * camera.zoom + camera.y };
  }, key);
/** Presses the arrow beside what to look at until this table is open. */
async function goTo(page: Page, name: string) {
  const next = page.getByRole('button', { name: 'Next table to look at' });
  for (let i = 0; i < 20 && (await look(page)).name !== name; i++) await next.click();
  await expect(page.getByRole('complementary')).toContainText(name);
}
async function settle(page: Page) {
  let before = '';
  await expect
    .poll(async () => {
      const now = JSON.stringify([await look(page), await spot(page)]);
      const still = now === before;
      before = now;
      return still;
    })
    .toBe(true);
}
async function open(page: Page, hash: string) {
  await page.goto(`/${hash}`);
  await page.waitForFunction(() => window.lineage);
  await settle(page);
}
/** Opens the newest run of the first failed table, laid along time. */
async function openRun(page: Page, graph: string) {
  const list = await (await page.request.get(`/graphs/${graph}/traces.json`)).json();
  const run = list.traces.find((t: { status: string }) => t.status === 'failed');
  await open(page, `#graph=${graph}&run=${run.id}&time=1`);
  return run.id as string;
}

test('from a table to its run, along time, and back to the same place on the map', async ({ page }) => {
  await open(page, '#graph=made-up-130');
  const table = await spot(page);
  await page.mouse.click(table.x, table.y);
  await settle(page);
  const before = await look(page);
  await page.getByRole('group', { name: 'Runs of this table' }).getByRole('button').last().click();
  await expect(page.getByRole('region', { name: 'Open run' })).toBeVisible();
  await settle(page);
  // the map of a run has only what it worked on
  expect(await look(page)).toMatchObject({ kind: 'tables', name: before.name });

  await page.getByRole('button', { name: 'Time', exact: true }).click();
  await expect.poll(async () => (await look(page)).kind).toBe('time');
  await settle(page);
  expect((await look(page)).name).toContain(before.name!);
  const bar = await spot(page, table.key);
  const card = (await page.locator('.card').boundingBox())!;
  expect(bar.x).toBeLessThan(card.x);

  await page.getByRole('button', { name: 'Map', exact: true }).click();
  await expect.poll(async () => (await look(page)).kind).toBe('tables');
  await page.getByRole('button', { name: 'Back' }).click();
  await settle(page);
  expect(await look(page)).toMatchObject({ x: before.x, y: before.y, zoom: before.zoom, name: before.name });
});

test('a run opened under a chosen table keeps the path of that table clear of its card', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  const { traces } = await (await page.request.get('/graphs/made-up-700/traces.json')).json();
  const { id } = traces.find((t: { status: string }) => t.status === 'failed');
  await open(page, '#graph=made-up-700');
  await page.evaluate(() => {
    const { tiles } = window.lineage!.scene.view;
    location.hash += `&table=${encodeURIComponent(tiles.find((t) => t.name === 'int_quotes_joined')!.key)}`;
  });
  await settle(page);
  await page.evaluate((run) => void (location.hash += `&run=${run}`), id);
  await expect(page.getByRole('region', { name: 'Open run' })).toBeVisible();
  await settle(page);
  const end = await page.evaluate(() => {
    const { view, boxes, camera } = window.lineage!.scene;
    const { x, width } = boxes[view.tiles.find((t) => t.name === 'Quotes app')!.index];
    return (x + width / 2) * camera.zoom + camera.x;
  });
  expect(end).toBeLessThan((await page.locator('.card').boundingBox())!.x);
});

test('zooming a run stretches time and leaves names and rows alone', async ({ page }) => {
  await openRun(page, 'made-up-700');
  const [before, at] = [await look(page), await spot(page)];
  await page.mouse.move(700, 400);
  for (let i = 0; i < 4; i++) await page.mouse.wheel(0, -200);
  await settle(page);
  const after = await look(page);
  expect(after.stretch).toBeGreaterThan(2);
  expect(after.zoom).toBe(before.zoom);
  expect((await spot(page)).y).toBe(at.y);
  await page.mouse.wheel(0, 4000);
  await settle(page);
  expect((await look(page)).stretch).toBe(1);
});

test('a press on the name of a task fills the screen with it, and Escape goes back', async ({ page }) => {
  await openRun(page, 'made-up-130');
  const name = await page.evaluate(() => {
    const { picture, camera } = window.lineage!.scene;
    const { frames, x } = picture as import('../../src/trace/timeline.ts').TimePicture;
    const f = frames.find((f) => f.span?.name === 'extract')!;
    return [x(f.span!.start!, 1) * camera.zoom + camera.x + 20, (f.y + 20) * camera.zoom + camera.y];
  });
  await page.mouse.move(name[0], name[1]);
  await expect(page.locator('.tip')).toContainText('Press its name to zoom in');
  await page.mouse.click(name[0], name[1]);
  await settle(page);
  expect((await look(page)).stretch).toBeGreaterThan(1.1);
  await page.keyboard.press('Escape');
  await expect.poll(async () => (await look(page)).kind).toBe('lanes');
  await page.keyboard.press('Escape');
  await expect.poll(async () => (await look(page)).run).toBe(undefined);
});

test('dragging through a run fills the map as it happened, and nothing plays by itself', async ({ page }) => {
  const id = await openRun(page, 'made-up-130');
  await open(page, `#graph=made-up-130&run=${id}`);
  const done = () =>
    page.evaluate(() => {
      const { run, head } = window.lineage!.scene;
      return [...run!.run.visits.values()].filter((v) => v.end! <= (head ?? Infinity)).length;
    });
  const all = await done();
  const wall = page.getByRole('slider', { name: 'Moment in the run' });
  const { x, y, width } = (await wall.boundingBox())!;
  await page.mouse.click(x + width / 2, y + 20);
  await expect.poll(done).toBeLessThan(all);
  const half = await done();
  await page.waitForTimeout(500);
  expect(await done()).toBe(half);
  await wall.press('ArrowRight');
  await expect.poll(async () => (await look(page)).head).toBeGreaterThan(0);
  await page.mouse.dblclick(x + width / 2, y + 20);
  await expect.poll(async () => (await look(page)).head).toBeNull();
});

test('the link in a message says where it began and that it is over', async ({ page }) => {
  const { problems } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
  const [{ began, times }] = problems.filter((p: { text: string }) => p.text.includes('customer_id'));
  await open(page, `#graph=pplk8s&run=${times[0].runs[0]}&table=${began[0]}`);
  await expect(page.locator('.head .failed')).toHaveText(/^Began here, fixed 22 Dec/);
  await expect(page.locator('.body .reason')).toHaveText(/synthetic_orders has 1 row without customer_id/);
  if (page.viewportSize()!.width >= 760) await expect(page.locator('.why .over')).toHaveText(/^Fixed 22 Dec/);
});

test('a press on the reason goes to the table where it began', async ({ page }) => {
  const { traces } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
  const { id } = traces.find((t: { cause?: { text: string } }) => t.cause?.text.includes('is gone from'));
  await open(page, `#graph=pplk8s&run=${id}&time=1`);
  const reason = page.getByRole('button', { name: 'status is gone from synthetic_orders' });
  await reason.hover();
  await expect(page.locator('.tip')).toContainText('Press to go to where it began');
  await reason.click();
  await expect.poll(async () => (await look(page)).name).toBe('synthetic_orders');
});

test('the list of runs waits for the map when it is opened by its address', async ({ page }) => {
  await page.route('**/graphs/made-up-130.json*', async (route) => {
    await page.waitForResponse('**/graphs/made-up-130/traces.json*');
    await route.continue();
  });
  await page.goto('/#graph=made-up-130&runs=1');
  await expect(page.getByRole('region', { name: 'Runs' }).locator('.run').first()).toBeVisible();
});

test('all runs at a glance, and into one of them', async ({ page }) => {
  await open(page, '#graph=made-up-130');
  await page.getByRole('button', { name: /^Runs/ }).click();
  const runs = page.getByRole('region', { name: 'Runs' });
  const count = await runs.locator('.run').count();
  await runs
    .getByRole('button', { name: /^\+\d+ more$/ })
    .first()
    .click();
  expect(await runs.locator('.run').count()).toBeGreaterThan(count);
  await runs.locator('.run.failed').first().click();
  await expect.poll(async () => (await look(page)).kind).toBe('time');
  await page.getByRole('button', { name: 'Run before' }).click();
  await settle(page);
  expect((await look(page)).kind).toBe('time');
  await expect(page.getByRole('button', { name: 'Run after' })).toHaveAttribute('aria-disabled', 'false');
});

test.describe('map and time together', () => {
  const at = (page: Page, half: number, key: string) =>
    page.evaluate(
      ([half, key]) => {
        const [pane, { view, boxes, camera }] = [...window.lineage!.panes][half as number];
        const { left, top } = pane.getBoundingClientRect();
        const b = boxes[view.byKey.get(key as string)!];
        return [b.x * camera.zoom + camera.x + left, b.y * camera.zoom + camera.y + top];
      },
      [half, key],
    );
  const halves = (page: Page) =>
    page.evaluate(() =>
      [...window.lineage!.panes.values()].map(({ view, hovered, selected, height }) => {
        const name = (i: number | null) => (i === null ? null : view.tiles[i].key);
        return { kind: view.kind, height, hovered: name(hovered), selected: name(selected) };
      }),
    );

  test('pointing at a table finds it in the other half', async ({ page }) => {
    await openRun(page, 'made-up-130');
    await page.getByRole('button', { name: 'Both', exact: true }).click();
    await expect.poll(() => halves(page)).toMatchObject([{ kind: 'tables' }, { kind: 'time' }]);
    await page.waitForTimeout(400);
    const { key } = await spot(page);
    for (const half of [0, 1]) {
      const [x, y] = await at(page, half, key);
      await page.mouse.move(x, y);
      await expect.poll(() => halves(page)).toMatchObject([{ hovered: key }, { hovered: key }]);
      await expect(page.locator('.tie path')).toHaveAttribute('d', /^M/);
      await expect(page.locator('.tip')).toHaveCount(1);
      await page.mouse.move(700, 60);
    }
    const [x, y] = await at(page, 0, key);
    await page.mouse.click(x, y);
    await expect.poll(() => halves(page)).toMatchObject([{ selected: key }, { selected: key }]);
  });

  test('both halves open after someone asked to see everything', async ({ page }) => {
    await open(page, '#graph=made-up-130');
    await page.mouse.move(700, 400);
    await page.mouse.wheel(0, -400);
    await page.getByRole('button', { name: 'Fit everything' }).click();
    await page.getByRole('button', { name: /^Runs/ }).click();
    await page.locator('.pipeline button.run').first().click();
    await page.getByRole('button', { name: 'Both', exact: true }).click();
    await expect.poll(async () => (await halves(page)).length).toBe(2);
  });

  test('a map that cannot fill its half leaves the room to the time below it', async ({ page }) => {
    const { traces } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
    const heights = [];
    for (const name of ['sales_elt', 'finance_daily']) {
      const { id } = traces.find((t: { name: string }) => t.name === name);
      await page.goto('about:blank');
      await open(page, `#graph=pplk8s&run=${id}&both=1`);
      await expect.poll(async () => (await halves(page)).length).toBe(2);
      heights.push((await halves(page))[0].height);
    }
    // the first has three rows of tables, the second one table
    expect(heights[1]).toBeLessThan(heights[0] - 20);
  });

  test('a tablet held upright has both halves too, with the card below them', async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 1106 });
    const id = await openRun(page, 'made-up-130');
    await open(page, `#graph=made-up-130&run=${id}&both=1`);
    await expect.poll(async () => (await halves(page)).length).toBe(2);
    await settle(page);
    const wide = await page.evaluate(() =>
      [...window.lineage!.panes.values()].map(({ boxes, camera }) =>
        Math.max(...boxes.map((b) => (b.x + b.width / 2) * camera.zoom + camera.x)),
      ),
    );
    expect(Math.max(...wide)).toBeLessThan(821);
    const { key } = await spot(page);
    const [x, y] = await at(page, 0, key);
    await page.mouse.click(x, y);
    await expect.poll(() => halves(page)).toMatchObject([{ selected: key }, { selected: key }]);
    await settle(page);
    const card = (await page.locator('.card').boundingBox())!;
    expect((await at(page, 1, key))[1]).toBeLessThan(card.y);
  });

  test('all tables of a run are in sight on an upright tablet, and what they read from', async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 1106 });
    const { traces } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
    for (const name of ['recruitment_elt', 'customer_actions_elt', 'sales_elt']) {
      const { id } = traces.find((t: { name: string }) => t.name === name);
      await page.goto('about:blank');
      await open(page, `#graph=pplk8s&run=${id}&both=1`);
      await expect.poll(async () => (await halves(page)).length).toBe(2);
      const cut = () =>
        page.evaluate(() => {
          const { boxes, camera, width } = [...window.lineage!.panes.values()][0];
          const end = (b: (typeof boxes)[0], way: number) =>
            (b.x + (way * b.width) / 2) * camera.zoom + camera.x;
          return boxes.filter((b) => end(b, -1) < 0 || end(b, 1) > width).length;
        });
      // the map glides into its half
      await expect.poll(cut, name).toBe(0);
    }
  });

  test('a run opened while the map still moves begins at its first task', async ({ page }) => {
    await page.setViewportSize({ width: 852, height: 393 });
    await open(page, '#graph=pplk8s');
    await page.getByRole('button', { name: /^Runs/ }).click();
    await page.locator('.pipeline', { hasText: 'sales_elt' }).locator('button.run').first().click();
    await expect.poll(() => page.evaluate(() => window.lineage!.scene.view.kind)).toBe('time');
    await settle(page);
    const [first, top] = await page.evaluate(() => {
      const { boxes, camera, top } = window.lineage!.scene;
      return [Math.min(...boxes.map((b) => (b.y - b.height / 2) * camera.zoom + camera.y)), top];
    });
    expect(first).toBeGreaterThanOrEqual(top);
  });

  test('the divider gives one half more room, and the map comes back where it was', async ({ page }) => {
    const id = await openRun(page, 'made-up-130');
    await open(page, `#graph=made-up-130&run=${id}`);
    await page.mouse.move(700, 400);
    await page.mouse.wheel(0, -300);
    await settle(page);
    const before = await look(page);
    await page.getByRole('button', { name: 'Both', exact: true }).click();
    await expect.poll(async () => (await halves(page)).length).toBe(2);
    const [{ height }] = await halves(page);
    const divider = page.getByRole('separator', { name: 'Room for the map' });
    const { x, y, width } = (await divider.boundingBox())!;
    await page.mouse.move(x + width / 2, y + 12);
    await page.mouse.down();
    await page.mouse.move(x + width / 2, y - 38, { steps: 5 });
    await page.mouse.up();
    await expect.poll(async () => (await halves(page))[0].height).toBeCloseTo(height - 50, 0);
    await divider.press('ArrowDown');
    await expect.poll(async () => (await halves(page))[0].height).toBeGreaterThan(height - 40);
    await page.getByRole('button', { name: 'Map', exact: true }).click();
    await expect.poll(async () => (await halves(page)).length).toBe(1);
    await settle(page);
    expect(await look(page)).toMatchObject({ x: before.x, y: before.y, zoom: before.zoom });
  });
});

test('the strip of a run pulls up into its time, and all the way is time alone', async ({ page }) => {
  await openRun(page, 'made-up-130');
  await page.getByRole('button', { name: 'Map', exact: true }).click();
  await expect.poll(async () => (await look(page)).kind).toBe('tables');
  const divider = page.getByRole('separator', { name: 'Room for the map' });
  const pull = async (to: number) => {
    const { x, y, width, height } = (await divider.boundingBox())!;
    await page.mouse.move(x + width / 2, y + height / 2);
    await page.mouse.down();
    await page.mouse.move(x + width / 2, to, { steps: 8 });
    await page.mouse.up();
  };
  const count = () => page.evaluate(() => window.lineage!.panes.size);
  await pull(400);
  await expect.poll(count).toBe(2);
  await pull(20);
  await expect.poll(count).toBe(1);
  await expect.poll(async () => (await look(page)).kind).toBe('time');
  await pull(790);
  await expect.poll(async () => (await look(page)).kind).toBe('tables');
  // the same with keys alone
  await divider.press('ArrowUp');
  await expect.poll(count).toBe(2);
  for (let i = 0; i < 12 && (await count()) > 1; i++) await divider.press('ArrowUp');
  await expect.poll(async () => [await count(), (await look(page)).kind]).toEqual([1, 'time']);
});

test('a row of runs opens for large pictures, and folds again', async ({ page }) => {
  await open(page, '#graph=made-up-130&runs=1');
  const pictures = page.locator('.pipeline').first().locator('.run:not(.rest)');
  const wide = async () => (await pictures.first().boundingBox())!.width;
  const [before, count] = [await wide(), await pictures.count()];
  const name = page.locator('.unfold').first();
  await name.click();
  expect(await wide()).toBeGreaterThan(before * 1.5);
  expect(await pictures.count()).toBeGreaterThan(count);
  await name.click();
  expect(await wide()).toBeCloseTo(before, 0);
});

test('the name of a long row stays in sight, and under the pointer when it folds', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 500 });
  await open(page, '#graph=pplk8s&runs=1');
  const list = page.getByRole('region', { name: 'Runs' });
  const name = page.locator('.unfold', { hasText: 'finance_daily' });
  const high = async () => (await name.boundingBox())!.y;
  const closed = await high();
  await name.click();
  expect(await high()).toBeCloseTo(closed, 0);
  await list.evaluate((el) => (el.scrollTop += 500));
  const stuck = await high();
  expect(stuck).toBeGreaterThan(60);
  await name.click();
  expect(await high()).toBeCloseTo(stuck, 0);
});

test('the list of runs is left as it was after a look at one of them', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 500 });
  await open(page, '#graph=pplk8s&runs=1');
  const list = page.getByRole('region', { name: 'Runs' });
  await page.locator('.unfold').first().click();
  const run = list.locator('.run').last();
  await run.scrollIntoViewIfNeeded();
  const far = await list.evaluate((el) => el.scrollTop);
  expect(far).toBeGreaterThan(100);
  await run.click();
  await expect(list).toHaveCount(0);
  await page.goBack();
  await expect(page.locator('.unfold').first()).toHaveAttribute('aria-expanded', 'true');
  expect(await list.evaluate((el) => el.scrollTop)).toBe(far);
});

test('Escape closes one thing at a time, and opens nothing again', async ({ page }) => {
  await open(page, '#graph=made-up-130&domain=Marketing');
  const { x, y } = await spot(page);
  await page.mouse.click(x, y);
  await page.locator('.card .runs button').last().click();
  await expect(page.getByRole('region', { name: 'Open run' })).toBeVisible();
  await page.getByRole('button', { name: 'Time', exact: true }).click();
  await page.getByRole('button', { name: 'Map', exact: true }).click();
  const there = () =>
    page.evaluate(() => {
      const q = new URLSearchParams(location.hash.slice(1));
      return ['table', 'run', 'time', 'only'].filter((k) => q.has(k)).join(' ');
    });
  expect(await there()).toBe('table run only');
  for (const left of ['run only', 'only', '', '']) {
    await page.keyboard.press('Escape');
    await expect.poll(there).toBe(left);
  }
});

test('the canvas fills the screen after map and time together', async ({ page }) => {
  const id = await openRun(page, 'made-up-130');
  await open(page, `#graph=made-up-130&run=${id}&both=1`);
  await page.getByRole('button', { name: 'Time', exact: true }).click();
  const shape = () =>
    page.locator('.stage canvas').evaluate((c: HTMLCanvasElement) => {
      const { width, height } = c.getBoundingClientRect();
      return c.width / c.height - width / height;
    });
  await expect.poll(shape).toBeCloseTo(0, 1);
});

test('map and time together open with every table of the run in sight beside a card', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 860 });
  await open(page, '#graph=made-up-130');
  await page.getByRole('button', { name: /Failed$/ }).click();
  await page.getByText('ran out of memory').first().click();
  await expect(page.locator('.card')).toBeVisible();
  await expect(async () => {
    const card = (await page.locator('.card').boundingBox())!;
    const { top, right } = await page.evaluate(() => {
      const [map, time] = [...window.lineage!.panes.values()].sort((a) => (a.view.kind === 'time' ? 1 : -1));
      const { y, zoom } = map.camera;
      return {
        top: Math.min(...map.boxes.map((b) => (b.y - b.height / 2) * zoom + y)),
        right: [map, time].map(({ boxes, camera }) =>
          Math.max(...boxes.map((b) => (b.x + b.width / 2) * camera.zoom + camera.x)),
        ),
      };
    });
    const names = await page
      .locator('.stages > *')
      .evaluateAll((all) => all.map((e) => e.getBoundingClientRect().bottom));
    expect(top).toBeGreaterThan(Math.max(...names));
    expect(Math.max(...right)).toBeLessThan(card.x);
  }).toPass();
});

test('a second stays as wide as it was when a card takes its room from a closer look', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 860 });
  await open(page, '#graph=made-up-130');
  await page.getByRole('button', { name: /Failed$/ }).click();
  await page.getByText('ran out of memory').first().click();
  await page.getByRole('button', { name: 'Time', exact: true }).click();
  await page.keyboard.press('Escape');
  await expect(page.locator('.card')).toBeHidden();
  await settle(page);
  const { x, y } = await spot(page);
  await page.mouse.move(x, y);
  await page.mouse.wheel(0, -400);
  await settle(page);
  const bar = () =>
    page.evaluate(() => {
      const { view, boxes, camera, stretch } = window.lineage!.scene;
      const t = view.tiles.find((t) => t.status === 'failed' && !t.more)!;
      return { stretch, width: boxes[t.index].width * camera.zoom };
    });
  const before = await bar();
  expect(before.stretch).toBeGreaterThan(1.2);
  await page.mouse.click(x, y);
  await expect(page.locator('.card')).toBeVisible();
  await settle(page);
  const after = await bar();
  expect(after.stretch).toBeGreaterThan(before.stretch);
  expect(Math.abs(after.width - before.width)).toBeLessThan(2);
});

test('a platform without runs has no way in', async ({ page }) => {
  await open(page, '#graph=corner-shop');
  await expect(page.getByRole('button', { name: /^Runs/ })).toHaveCount(0);
});

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 760 }, hasTouch: true, isMobile: true });

  test('a run along time fits, and a tapped bar stays above its card', async ({ page }) => {
    await openRun(page, 'made-up-130');
    const wide = await page.evaluate(() => {
      const { boxes, camera } = window.lineage!.scene;
      return Math.max(...boxes.map((b) => (b.x + b.width / 2) * camera.zoom + camera.x));
    });
    expect(wide).toBeLessThan(391);
    const { x, y, key } = await spot(page);
    await page.touchscreen.tap(x, y);
    await expect(page.locator('.card')).toBeVisible();
    await settle(page);
    const card = (await page.locator('.card').boundingBox())!;
    expect((await spot(page, key)).y).toBeLessThan(card.y);
    await expect(page.getByRole('button', { name: 'Both', exact: true })).toHaveCount(0);
  });

  test('closing the card behind a message stays at the failure', async ({ page }) => {
    const { problems } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
    // the map opens on another domain than this one
    const { failed, times } = problems.find((p: { began: string[] }) =>
      p.began.includes('warehouse.silver.bookings'),
    );
    await open(page, `#graph=pplk8s&run=${times[0].runs[0]}&table=${failed[0]}`);
    await page.locator('.card').getByRole('button', { name: 'Close', exact: true }).click();
    const strip = page.getByRole('region', { name: 'Open run' });
    await expect(strip).toBeVisible();
    await settle(page);
    const { x, y } = await spot(page, failed[0]);
    expect(x > 0 && x < 390 && y > 90 && y < (await strip.boundingBox())!.y).toBe(true);
  });

  test('the card where it began leads to what broke', async ({ page }) => {
    const { problems } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
    const { began, times } = problems.find((p: { text: string }) => p.text.includes('customer_id'));
    await open(page, `#graph=pplk8s&run=${times[0].runs[0]}&table=${began[0]}`);
    await page.locator('.times').getByRole('button', { name: 'slv_orders', exact: true }).click();
    await expect.poll(async () => (await look(page)).name).toBe('slv_orders');
  });

  test('a press at the moment a run appears opens what is there now', async ({ page }) => {
    await page.route(/traces\/.*json/, async (route) => {
      await new Promise((later) => setTimeout(later, 500));
      await route.continue();
    });
    await open(page, '#graph=made-up-130');
    const { traces } = await (await page.request.get('./graphs/made-up-130/traces.json')).json();
    const run = traces.find((r: { status: string }) => r.status === 'failed').id;
    const picked = await page.evaluate(
      (run) =>
        new Promise((done) => {
          const stage = document.querySelector('.stage')!;
          new MutationObserver((_, observer) => {
            observer.disconnect();
            const { view, boxes, camera } = window.lineage!.scene;
            const area = stage.getBoundingClientRect();
            const on = (i: number) => ({
              clientX: boxes[i].x * camera.zoom + camera.x + area.left,
              clientY: boxes[i].y * camera.zoom + camera.y + area.top,
            });
            const seen = view.tiles.filter((t) => {
              const { clientX: x, clientY: y } = on(t.index);
              return !t.more && x > 0 && x < innerWidth && y > 100 && y < innerHeight - 100;
            });
            const last = seen[seen.length - 1];
            stage.dispatchEvent(new MouseEvent('click', { bubbles: true, ...on(last.index) }));
            done([view.kind, last.name]);
          }).observe(stage.parentElement!, { childList: true, subtree: true });
          location.hash += `&run=${run}&time=1`;
        }),
      run,
    );
    await expect.poll(async () => [(await look(page)).kind, (await look(page)).name]).toEqual(picked);
  });
});

test('a table says how new its data is, and opens the runs it came through', async ({ page }) => {
  await open(page, '#graph=pplk8s&table=warehouse.exposed.net_sales_daily');
  await page.getByRole('button', { name: /^As of .*, through 3 runs/ }).click();
  const strip = page.getByRole('region', { name: 'Open run' });
  await expect(strip).toContainText('exp_net_sales_daily');
  await expect.poll(() => page.evaluate(() => window.lineage!.panes.size)).toBe(2);
  await page.getByRole('button', { name: 'Time', exact: true }).click();
  await expect.poll(async () => (await look(page)).kind).toBe('time');
  // newer returns came after it was built
  await strip.getByRole('button', { name: /^Newer slv_returns came/ }).click();
  await expect.poll(async () => (await look(page)).name).toBe('slv_returns');
  // however it was looked at meanwhile, one step leads out of it
  await page.getByRole('button', { name: 'Back' }).click();
  await expect.poll(async () => (await look(page)).name).toBe('exp_net_sales_daily');
  await expect(strip).toBeHidden();
});

test('what comes late says when, and leads to what holds it up', async ({ page }) => {
  await page.goto('/#graph=made-up-130');
  await page.waitForFunction(() => window.lineage);
  await page.locator('.health .stale').click();
  const holds = page.getByRole('region', { name: 'What holds them up' });
  await expect(holds).toContainText('dbt_build of supply_daily waited 28 min to start');
  await expect(holds).toContainText(/11/);
  await page.evaluate(() => (location.hash += '&table=supply.output.suppliers'));
  const due = page.getByRole('button', { name: /^Usually there at \d\d:\d\d, now expected at \d\d:\d\d/ });
  await due.hover();
  await expect(page.locator('.tip')).toContainText('dbt_build of supply_daily waited 28 min to start');
  await due.click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText('supply_daily');
  await page.goBack();
  await expect(due).toBeVisible();
});

test('Runs has a red mark only for a failure that no count at the top is about', async ({ page }) => {
  const mark = page.getByRole('img', { name: 'with failures' });
  await page.goto('/#graph=pplk8s');
  await expect(page.getByRole('button', { name: '1 pipeline failed' })).toBeVisible();
  await expect(mark).toBeHidden();
  await page.goto('/#graph=pplk8s&only=domain:Sales');
  await expect(page.getByRole('button', { name: '1 pipeline failed' })).toBeHidden();
  await expect(mark).toBeVisible();
});

test('failures with one cause are one problem, which says since when and leads to its last run', async ({
  page,
}) => {
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  // nothing that builds tables reports on these, but every run that should have loaded them failed
  const failed = page.getByRole('button', { name: '1 pipeline failed' });
  await expect(page.locator('.health .blocked')).toHaveCount(0);
  await failed.hover();
  await expect(page.locator('.tip')).toContainText('8 tables did not run because of it');
  await failed.click();
  await expect(failed).toHaveAttribute('aria-pressed', 'true');
  const problems = page.getByRole('region', { name: 'What holds them up' });
  await expect(problems).toContainText(/8since 22 Dec$/);
  const problem = problems.getByRole('button', { name: /NYC taxi trip files did not answer$/ });
  await problem.hover();
  await expect(page.locator('.tip')).toContainText(/Since 22 Dec \d\d:\d\d, in 6 runs/);
  await problem.click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText('tlc_monthly');
  await expect(page.locator('.card')).toContainText('wait_published');
});

test('a card says why its table failed or waits, and leads to where that began', async ({ page }) => {
  await page.goto('/#graph=made-up-130&table=finance.mart.ledger_entries');
  const reason = page.locator('.card .reason');
  await expect(reason).toHaveText('raw_finance__ledger_entries ran out of memory');
  await page.goto('/#graph=made-up-130&table=finance.raw.ledger_entries');
  await expect(reason).toHaveText('Ran out of memory');
  await reason.click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText('finance_daily');
});

test('a pipeline that failed while no table waits for it leads to where it did', async ({ page }) => {
  await page.route('**/pplk8s.json', async (r) => {
    const graph = await (await r.fetch()).json();
    for (const n of graph.nodes) if (n.status === 'blocked') n.status = 'ok';
    await r.fulfill({ json: graph });
  });
  await page.route('**/pplk8s/traces.json', async (r) => {
    const file = await (await r.fetch()).json();
    for (const p of file.problems) p.held_up = [];
    await r.fulfill({ json: file });
  });
  await page.goto('/#graph=pplk8s');
  await page.getByRole('button', { name: '1 pipeline failed' }).click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText('tlc_monthly');
});

test('what went wrong since the last visit stands out', async ({ page }) => {
  const { problems } = await (await page.request.get('/graphs/made-up-130/traces.json')).json();
  const open = problems.filter((p: { times: { over?: string }[] }) => !p.times[0].over);
  const [before, newest] = open
    .map((p: { times: { since: string }[] }) => Date.parse(p.times[0].since))
    .sort((a: number, b: number) => a - b);
  const last = (made: number) =>
    page.evaluate((made) => {
      localStorage.setItem('visit of made-up-130', JSON.stringify({ at: 1, made }));
      location.reload();
    }, made);
  await page.goto('/#graph=made-up-130');
  const failed = page.locator('.health .failed');
  await expect(failed).toBeVisible();
  await expect(failed).not.toHaveClass(/new/);
  // one of the two went wrong the night before
  await last((before + newest) / 2);
  await expect(failed).toHaveClass(/new/);
  await failed.hover();
  await expect(page.locator('.tip')).toContainText('1 since you were last here');
  await failed.click();
  await expect(page.locator('.holds .why')).toHaveText([/since \d+ \w+$/, /new$/]);
  await last(newest + 1);
  await expect(failed).toBeVisible();
  await expect(failed).not.toHaveClass(/new/);
});

test('the name of a run shows where its time went', async ({ page }) => {
  await page.goto('/#graph=pplk8s&runs=1');
  // its loads had one place between them
  await page
    .getByRole('button', { name: /^marketing_elt, / })
    .first()
    .click();
  const name = page.getByRole('region', { name: 'Open run' }).locator('.which');
  await name.hover();
  await expect(page.locator('.spent')).toContainText('Queued');
});

test('a run says how long it ran, apart from how long it waited', async ({ page }) => {
  await page.goto('/#graph=pplk8s&runs=1');
  const sales = page.locator('.pipeline', { hasText: 'sales_elt' });
  await sales.locator('.unfold').click();
  const run = sales.getByRole('button', { name: /20 Dec/ });
  await expect(run.locator('em')).toHaveText('2 min 10 s');
  await run.click();
  await page.getByRole('region', { name: 'Open run' }).locator('.which').hover();
  const tip = page.locator('.tip', { hasText: 'Started' });
  await expect(tip).toContainText('ran 2 min 10 s, waited 26 min');
  await expect(tip).toContainText('Usually runs 2 min');
  await expect(tip.locator('.spent')).toContainText('Waiting to retry');
});

test('a table with an unusual number of rows says so on the map, and leads to the run that wrote it', async ({
  page,
}) => {
  await page.goto('/#graph=made-up-130');
  await page.waitForFunction(() => window.lineage);
  const pill = page.getByRole('button', { name: '6 to look at' });
  await pill.hover();
  await expect(page.locator('.tip')).toContainText('no rows, usually');
  const card = page.getByRole('complementary');
  // what needs nobody is not counted beside what does, unless someone comes for it
  await expect(page.getByRole('button', { name: 'Healthy' })).toHaveCount(0);
  await page.evaluate(() => (location.hash = '#graph=made-up-130&only=status:ok'));
  await page.getByRole('button', { name: '95 Healthy' }).click();
  await expect(page.getByRole('button', { name: 'Healthy' })).toHaveCount(0);
  // a press picks them out like any other count, and the arrow goes through them
  await pill.click();
  await expect(pill).toHaveAttribute('aria-pressed', 'true');
  expect(await page.evaluate(() => window.lineage!.scene.hits!.size)).toBeGreaterThan(1);
  await goTo(page, 'fct_cost_centers');
  await expect(card.locator('.head')).toContainText('Empty');
  await card.getByRole('button', { name: 'No rows, usually' }).click();
  await expect(page.getByRole('region', { name: 'Open run' })).toBeVisible();
  // a past run says it too, though the table has been fine since
  await page.goto('/#graph=pplk8s&run=a0553d2645e8479ecafe6e3cf11724b9&table=warehouse.silver.orders');
  await expect(card).toContainText('1,500,988 rows, usually 991');
  await expect(page.getByRole('button', { name: '1 to look at' })).toBeVisible();
});

test('a test that only warns says what it let through, and leads to its last run', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=warehouse.silver.bookings');
  await page.waitForFunction(() => window.lineage);
  const card = page.getByRole('complementary');
  await expect(card.locator('.head')).toContainText('2 of 9 tests warn');
  const warning = card.getByRole('button', { name: '13 rows without campaign_id' });
  await warning.hover();
  await expect(page.locator('.tip')).toContainText('5, 8, 13 in the last runs');
  await warning.click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText('marketing_elt');
});

test('a dashboard says which of its figures can be used', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=exposure.pplk8s.finance_dashboard');
  await page.waitForFunction(() => window.lineage);
  const card = page.getByRole('complementary');
  await expect(card.locator('.head')).toContainText('8 days missing in 3 of 5 columns');
  await card.getByRole('button', { name: 'partner_returns' }).hover();
  await expect(page.locator('.tip')).toContainText(
    '21–24, 26–29 Nov in net_revenue_eur, returns_count, returns_eur',
  );
  await page.evaluate(() => (location.hash = '#graph=pplk8s&table=dashboard:superset:1'));
  await expect(card.locator('.head')).toContainText('8 days missing in 1 of 3 charts');
  await expect(card.getByRole('button', { name: 'Returned value' }).getByRole('img')).toBeVisible();
  await expect(card.getByRole('button', { name: 'Orders per day' }).getByRole('img')).toHaveCount(0);
  // the same after a failure: one of its charts is old, the other is not
  await page.goto('/#graph=made-up-130&table=finance.output.ledger_entries');
  await expect(card.locator('.head')).toContainText('Waiting on a failure in 1 of 2 charts');
  await expect(card.getByRole('img', { name: 'Waiting on a failure' })).toHaveCount(1);
});

test('a table that lacks days says so on the map, and leads to where its runs stopped', async ({ page }) => {
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  const card = page.getByRole('complementary');
  await page.getByRole('button', { name: 'to look at' }).click();
  await goTo(page, 'partner_returns');
  await expect(card).toContainText('partner_returns');
  await expect(card.getByRole('img', { name: '8 of 32 days missing: 21–24, 26–29 Nov' })).toBeVisible();
  // what is built from it says so too, and leads back
  await page.evaluate(() => (location.hash = '#graph=pplk8s&table=warehouse.exposed.net_sales_daily'));
  await expect(card.locator('.head')).toContainText('8 days missing in 3 of 5 columns');
  await page.locator('.about').click();
  await expect(
    card.getByRole('button', { name: 'returns_eur' }).getByRole('img', { name: /^partner_returns/ }),
  ).toBeVisible();
  await expect(
    card.getByRole('button', { name: 'order_date' }).getByRole('img', { name: /^partner_returns/ }),
  ).toHaveCount(0);
  await card.locator('.times').getByRole('button', { name: 'partner_returns' }).click();
  await page.locator('.gap-days').click();
  const hole = page.getByRole('region', { name: 'Runs' }).getByText('26–29 Nov', { exact: true });
  await expect(hole).toBeInViewport();
  await hole.hover();
  await expect(page.locator('.tip')).toContainText('returns_file_arrival did not run');
  await page.goBack();
  await expect(card).toContainText('partner_returns');
});

test('a link from Airflow opens its run, or says that it is not here', async ({ page }) => {
  const path = '/graphs/pplk8s/traces.json';
  const list = await (await page.request.get(path)).json();
  const wanted = list.traces[3];
  await page.route(`**${path}*`, (r) => r.fulfill({ json: list }));
  const link = `/?graph=pplk8s&dag=${wanted.name}&dag_run=a%2Bb`;
  await page.goto(link);
  await expect(page.getByRole('status').filter({ hasText: 'not on this map' })).toBeVisible();
  wanted.run_id = 'a+b';
  await page.goto(link);
  await expect(page).toHaveURL(new RegExp(`#graph=pplk8s&run=${wanted.id}&both=1$`));
  await expect(page.getByText('not on this map')).toHaveCount(0);
});

test('a run that only tests opens along time, as there is no table to put on a map', async ({ page }) => {
  const { traces } = await (await page.request.get('/graphs/pplk8s/traces.json')).json();
  const { id } = traces.find((t: { status: string }) => t.status === 'failed');
  await page.route(`**/traces/${id}.json`, async (r) => {
    const file = await (await r.fetch()).json();
    for (const span of file.spans) delete span.writes;
    await r.fulfill({ json: { ...file, summary: { ...file.summary, tables: [] } } });
  });
  await page.route('**/pplk8s/traces.json', async (r) => {
    const file = await (await r.fetch()).json();
    file.traces.find((t: { id: string }) => t.id === id).tables = [];
    await r.fulfill({ json: file });
  });
  await open(page, `#graph=pplk8s&run=${id}&both=1`);
  await expect.poll(async () => (await look(page)).kind).toBe('time');
});

test('on a phone an open run is drawn once, and Runs counts the failures it leaves out', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 760 });
  const wall = page.locator('.strip .wall');
  const id = await openRun(page, 'pplk8s');
  await expect(page.locator('.strip')).toBeVisible();
  await expect(wall).toBeHidden();
  await open(page, '#graph=pplk8s');
  await open(page, `#graph=pplk8s&run=${id}`);
  await expect(wall).toBeVisible();
  await page.goto('/#graph=pplk8s');
  await page.goto('/#graph=pplk8s&runs=1');
  await expect(page.locator('.unfold .red').first()).toHaveText(/\d/);
  await expect(page.getByRole('button', { name: /^\+\d+ more/ })).toHaveCount(0);
});
