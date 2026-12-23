import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';

const PHONE = { viewport: { width: 390, height: 760 }, hasTouch: true, isMobile: true };

/** What is painted, because tiles are not elements in the page. */
const look = (page: Page) =>
  page.evaluate(() => {
    const { view, picture, camera, selected } = window.lineage!.scene;
    return {
      kind: view.kind,
      count: view.tiles.length,
      vertical: picture.vertical,
      selected: selected === null ? null : view.tiles[selected].name,
      ...camera,
    };
  });
const spot = (page: Page, which: 'failed' | 'more' | 'any' = 'failed') =>
  page.evaluate((which) => {
    const { view, boxes, camera } = window.lineage!.scene;
    const places = view.tiles
      .filter((t) => which === 'any' || (which === 'more' ? t.more : t.status === 'failed'))
      .map((t) => {
        const b = boxes[t.index];
        return { key: t.key, x: b.x * camera.zoom + camera.x, y: b.y * camera.zoom + camera.y };
      });
    // a large map runs on past the edge of a phone
    return places.find((p) => p.x > 5 && p.x < innerWidth - 5 && p.y > 130 && p.y < innerHeight - 100)!;
  }, which);
/** Waits until the camera has stopped moving. */
async function settle(page: Page) {
  await expect
    .poll(async () => {
      const a = await look(page);
      await page.waitForTimeout(150);
      const b = await look(page);
      return a.x === b.x && a.y === b.y && a.zoom === b.zoom && a.kind === b.kind;
    })
    .toBe(true);
}
async function open(page: Page, hash = '#graph=made-up-130') {
  await page.goto(`/${hash}`);
  await page.waitForFunction(() => window.lineage);
  await settle(page);
}

/** Where the first and the last tile end on the screen. */
const edges = (page: Page) =>
  page.evaluate(() => {
    const { boxes, camera } = window.lineage!.scene;
    const at = (b: (typeof boxes)[number], side: number) =>
      (b.x + (side * b.width) / 2) * camera.zoom + camera.x;
    return {
      left: Math.min(...boxes.map((b) => at(b, -1))),
      right: Math.max(...boxes.map((b) => at(b, 1))),
    };
  });

test('from the platform to a domain to one table, and back out again', async ({ page }) => {
  await open(page);
  expect((await look(page)).kind).toBe('lanes');
  await page.getByRole('button', { name: 'Finance' }).click();
  await expect.poll(async () => (await look(page)).kind).toBe('tables');
  await settle(page);
  await expect(page.locator('.rule')).toContainText('Finance');
  expect(await page.evaluate(() => window.lineage!.scene.view.tiles.some((t) => t.guest))).toBe(true);

  const table = await spot(page);
  await page.mouse.click(table.x, table.y);
  await page.getByRole('button', { name: 'Follow' }).click();
  await expect.poll(async () => (await look(page)).kind).toBe('follow');
  const few = (await look(page)).count;
  await page.getByRole('button', { name: 'Fewer steps after' }).click();
  await expect.poll(async () => (await look(page)).count).toBeLessThan(few);

  await page.goBack();
  await expect.poll(async () => (await look(page)).kind).toBe('tables');
  await page.goBack();
  await expect.poll(async () => (await look(page)).kind).toBe('lanes');
});

test('a double click follows a table, and Escape climbs out', async ({ page }) => {
  await open(page);
  const { x, y } = await spot(page);
  await page.mouse.dblclick(x, y);
  await expect.poll(async () => (await look(page)).kind).toBe('follow');
  await page.keyboard.press('Escape');
  await expect(page.locator('.card')).toBeHidden();
  expect((await look(page)).kind).toBe('follow');
  await page.keyboard.press('Escape');
  await expect.poll(async () => (await look(page)).kind).toBe('lanes');
});

test('a double click follows a table that its card covers', async ({ page }) => {
  await open(page);
  const { x, y } = await page.evaluate(() => {
    const { boxes, camera } = window.lineage!.scene;
    const last = boxes.reduce((a, b) => (b.x > a.x ? b : a));
    return { x: last.x * camera.zoom + camera.x, y: last.y * camera.zoom + camera.y };
  });
  await page.mouse.click(x, y);
  const card = (await page.locator('.card').boundingBox())!;
  expect(card.x < x && card.y < y && card.y + card.height > y).toBe(true);
  await page.keyboard.press('Escape');
  await settle(page);
  await page.mouse.dblclick(x, y);
  await expect.poll(async () => (await look(page)).kind).toBe('follow');
});

test('another table can be read while one is followed', async ({ page }) => {
  await open(page);
  const { x, y } = await spot(page);
  await page.mouse.dblclick(x, y);
  await expect.poll(async () => (await look(page)).kind).toBe('follow');
  await settle(page);
  const { count, selected } = await look(page);
  const other = await page.evaluate(() => {
    const { view, boxes, camera } = window.lineage!.scene;
    const t = view.tiles.find((t) => !t.more && t.index !== view.centre)!;
    return { x: boxes[t.index].x * camera.zoom + camera.x, y: boxes[t.index].y * camera.zoom + camera.y };
  });
  await page.mouse.click(other.x, other.y);
  await expect.poll(async () => (await look(page)).selected).not.toBe(selected);
  expect((await look(page)).count).toBe(count);
  await page.getByRole('button', { name: 'Follow' }).click();
  await expect(page.getByRole('button', { name: 'Follow' })).toBeHidden();
  await page.goBack();
  await expect.poll(async () => (await look(page)).count).toBe(count);
});

test('the map can be dragged by the name of a domain, but not off the screen', async ({ page }) => {
  await open(page);
  const { width, height, x, y } = (await page.getByRole('button', { name: 'Finance' }).boundingBox())!;
  const before = await look(page);
  const drag = async (far: number) => {
    await page.mouse.move(x + width / 2, y + height / 2);
    await page.mouse.down();
    await page.mouse.move(x + width / 2 + far, y + height / 2 + far / 3, { steps: 5 });
    await page.mouse.up();
  };
  await drag(120);
  expect((await look(page)).x).toBeCloseTo(before.x + 120, 0);
  expect((await look(page)).kind).toBe('lanes');
  await page.mouse.move(700, 400);
  for (let i = 0; i < 4; i++) await page.mouse.wheel(0, 100);
  await page.mouse.down();
  await page.mouse.move(1400, 800, { steps: 3 });
  await page.mouse.up();
  await page.mouse.move(100, 100);
  await page.mouse.down();
  await page.mouse.move(1400, 800, { steps: 3 });
  await page.mouse.up();
  const left = await page.evaluate(() => {
    const { boxes, camera, width } = window.lineage!.scene;
    return width - Math.min(...boxes.map((b) => (b.x - b.width / 2) * camera.zoom + camera.x));
  });
  expect(left).toBeGreaterThan(60);
});

test('a "+20" tile opens in place, and folds again', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  const before = await look(page);
  const more = await spot(page, 'more');
  await page.mouse.click(more.x, more.y);
  await expect.poll(async () => (await look(page)).count).toBeGreaterThan(before.count);
  expect((await look(page)).kind).toBe('lanes');
  await settle(page);
  const less = await spot(page, 'more');
  expect(less.key).toBe(more.key);
  await page.mouse.click(less.x, less.y);
  await expect.poll(async () => (await look(page)).count).toBe(before.count);
});

test('a stage name opens every group of that stage, and stays where it was', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  const before = (await look(page)).count;
  const name = page.getByRole('button', { name: 'Silver', exact: true });
  const { x, y } = (await name.boundingBox())!;
  await name.click();
  await expect.poll(async () => (await look(page)).count).toBeGreaterThan(before + 50);
  const now = (await name.boundingBox())!;
  expect(Math.hypot(now.x - x, now.y - y)).toBeLessThan(2);
});

test('hovering says more about tiles, names and buttons', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  const tip = page.locator('.tip');
  const { x, y } = await spot(page);
  await page.mouse.move(x, y);
  await expect(tip).toContainText(/ran .* ago|Waiting|Failed|Late/);
  await page.getByRole('button', { name: /Failed$/ }).hover();
  await expect(tip).toContainText('did not run because of it');
  await page.getByRole('button', { name: 'Finance' }).hover();
  await expect(tip).toContainText('waiting on a failure');
  await expect(page.getByRole('button', { name: 'Fit everything' })).toBeHidden();
  await page.mouse.move(700, 400);
  await page.mouse.wheel(0, -400);
  await page.getByRole('button', { name: 'Fit everything' }).hover();
  await expect(tip).toContainText('Fit everything');
  await page.getByRole('button', { name: 'Fit everything' }).click();
  await expect(page.getByRole('button', { name: 'Fit everything' })).toBeHidden();
});

for (const [device, size] of Object.entries({ desktop: { width: 1440, height: 860 }, phone: PHONE.viewport }))
  for (const graph of ['corner-shop', 'made-up-130', 'made-up-700'])
    test(`${graph} opens with a readable name on every table on a ${device}`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.addInitScript(() => {
        const painted: { text: string; px: number }[] = [];
        Object.assign(window, { painted });
        const fill = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function (text, x, y) {
          const px =
            (parseFloat(this.font.match(/([\d.]+)px/)![1]) * this.getTransform().a) / devicePixelRatio;
          painted.push({ text, px });
          fill.call(this, text, x, y);
        };
      });
      await open(page, `#graph=${graph}`);
      const { smallest, unnamed, seen } = await page.evaluate(() => {
        const { painted } = window as unknown as { painted: { text: string; px: number }[] };
        const { view, boxes, camera } = window.lineage!.scene;
        const starts = new Set(painted.map((p) => p.text.slice(0, 3)));
        const seen = view.tiles.filter((t) => {
          const [x, y] = [
            boxes[t.index].x * camera.zoom + camera.x,
            boxes[t.index].y * camera.zoom + camera.y,
          ];
          return x > 0 && y > 0 && x < innerWidth && y < innerHeight;
        });
        return {
          seen: seen.length,
          smallest: Math.min(...painted.map((p) => p.px)),
          unnamed: seen.filter((t) => !t.more && !starts.has(t.label.slice(0, 3))).map((t) => t.name),
        };
      });
      expect(seen).toBeGreaterThan(8);
      expect(smallest).toBeGreaterThan(10.9);
      expect(unnamed).toEqual([]);
    });

test('from far away a group is one block, and a press on it goes back in', async ({ page }) => {
  // too low for the whole map with its names
  await page.setViewportSize({ width: 1000, height: 360 });
  await open(page, '#graph=made-up-700');
  const near = await look(page);
  await page.mouse.move(600, 250);
  for (let i = 0; i < 6; i++) await page.mouse.wheel(0, 120);
  await settle(page);
  expect((await look(page)).zoom).toBeLessThan(near.zoom * 0.7);
  const { x, y } = await spot(page);
  await page.mouse.move(x, y);
  await expect(page.locator('.tip')).toContainText('Press to go there');
  await page.mouse.click(x, y);
  await settle(page);
  expect((await look(page)).zoom).toBeGreaterThan(near.zoom);
  expect((await look(page)).selected).toBeNull();
});

test('the wheel with Ctrl zooms step by step, and never so close that only a table or two are left', async ({
  page,
}) => {
  await open(page);
  const { zoom } = await look(page);
  await page.mouse.move(700, 400);
  await page.keyboard.down('Control');
  await page.mouse.wheel(0, -120);
  await settle(page);
  const next = (await look(page)).zoom / zoom;
  expect(next).toBeGreaterThan(1.1);
  expect(next).toBeLessThan(1.5);
  for (let i = 0; i < 12; i++) await page.mouse.wheel(0, -120);
  await page.keyboard.up('Control');
  await settle(page);
  expect((await look(page)).zoom).toBeLessThanOrEqual(2);
});

test('nothing moves on its own', async ({ page }) => {
  await open(page);
  const picture = () => page.locator('.stage canvas').evaluate((c: HTMLCanvasElement) => c.toDataURL());
  const before = await picture();
  await page.waitForTimeout(700);
  expect(await picture()).toBe(before);
});

/** On every frame until `stop`, counts tiles that should be on screen but are not painted there. */
const watch = (page: Page) =>
  page.evaluate(() => {
    const canvas = document.querySelector<HTMLCanvasElement>('.stage canvas')!;
    const copy = document.createElement('canvas');
    [copy.width, copy.height] = [innerWidth, innerHeight];
    const pen = copy.getContext('2d', { willReadFrequently: true })!;
    const seen = { frames: 0, missing: 0, watching: true };
    (window as unknown as { seen: typeof seen }).seen = seen;
    const look = () => {
      if (!seen.watching) return;
      requestAnimationFrame(look);
      const { view, boxes, camera } = window.lineage!.scene;
      const at = canvas.getBoundingClientRect();
      pen.clearRect(0, 0, innerWidth, innerHeight);
      pen.drawImage(canvas, at.x, at.y, at.width, at.height);
      const { data } = pen.getImageData(0, 0, innerWidth, innerHeight);
      seen.frames++;
      for (const t of view.tiles) {
        if (t.status !== 'ok' || t.more) continue;
        const { x, y, width, height } = boxes[t.index];
        const px = Math.round((x - width * 0.2) * camera.zoom + camera.x);
        const py = Math.round((y - height * 0.38) * camera.zoom + camera.y);
        if (px < 2 || py < 2 || px > innerWidth - 2 || py > innerHeight - 2) continue;
        const i = 4 * (py * innerWidth + px);
        if (data[i] + data[i + 1] + data[i + 2] < 150) seen.missing++;
      }
    };
    requestAnimationFrame(look);
  });
const watched = (page: Page) =>
  page.evaluate(() => {
    const { seen } = window as unknown as { seen: { frames: number; missing: number; watching: boolean } };
    seen.watching = false;
    return seen;
  });

test('dragging and zooming never leave part of the map unpainted', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  await page.mouse.move(500, 300);
  await watch(page);
  for (const step of [-60, 60]) {
    for (let i = 0; i < 20; i++) {
      await page.mouse.wheel(0, step);
      await page.waitForTimeout(16);
    }
    await page.mouse.down();
    for (let i = 0; i < 20; i++) await page.mouse.move(500 + step * i * 0.2, 300 - step * i * 0.1);
    await page.mouse.up();
  }
  const { frames, missing } = await watched(page);
  expect(frames).toBeGreaterThan(15);
  expect(missing).toBe(0);
});

test('letting go of a table returns the camera to where it was', async ({ page }) => {
  await open(page, '#graph=corner-shop');
  const before = await look(page);
  const { x, y } = await spot(page, 'any');
  await page.mouse.click(x, y);
  await expect.poll(async () => (await look(page)).selected).not.toBeNull();
  await settle(page);
  await page.getByRole('button', { name: 'Close' }).click();
  await settle(page);
  const after = await look(page);
  expect(after.x).toBeCloseTo(before.x, 0);
  expect(after.zoom).toBeCloseTo(before.zoom, 2);
});

test('the map can be walked with the keyboard alone', async ({ page }) => {
  await open(page, '#graph=corner-shop');
  await page.locator('.stage').focus();
  await page.keyboard.press('ArrowRight');
  const first = (await look(page)).selected;
  expect(first).not.toBeNull();
  await page.keyboard.press('ArrowRight');
  await expect.poll(async () => (await look(page)).selected).not.toBe(first);
  await page.keyboard.press('Enter');
  await expect.poll(async () => (await look(page)).kind).toBe('follow');
});

test('search finds a table by part of its name and opens where it lives', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  await page.keyboard.press('/');
  await page.getByRole('combobox', { name: 'Find a table' }).fill('stg shipments');
  await page.keyboard.press('Enter');
  await expect.poll(async () => (await look(page)).selected).toMatch(/^stg_supply__shipments/);
});

test('search remembers the words and gives the keyboard back', async ({ page }) => {
  await open(page, '#graph=made-up-130');
  const words = page.getByRole('combobox', { name: 'Find a table' });
  await page.keyboard.press('/');
  await words.fill('ledger');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Find a table' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(words).toHaveValue('ledger');
  await page.keyboard.type('sales');
  await expect(words).toHaveValue('sales');
});

test('an address opens the same view again', async ({ page }) => {
  await open(page, '#graph=corner-shop&table=analytics&follow=1');
  expect((await look(page)).kind).toBe('tables'); // an unknown table falls back to the whole platform
  await open(page, '#graph=made-up-700&domain=Supply');
  expect((await look(page)).kind).toBe('tables');
  await expect(page.locator('.rule')).toContainText('Supply');
});

test('the state filter counts what it shows', async ({ page }) => {
  await open(page, '#graph=made-up-130');
  const failed = page.getByRole('button', { name: /Failed$/ });
  await failed.click();
  await expect(failed).toHaveAttribute('aria-pressed', 'true');
  expect(await page.evaluate(() => window.lineage!.scene.hits!.size)).toBeGreaterThan(0);
});

test('one failed table after another, each with its path', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  await page.getByRole('button', { name: /Failed$/ }).click();
  const next = page.getByRole('button', { name: 'Next failed table' });
  // the strip below lists the problems until a card takes its place
  await expect(page.locator('.holds')).toBeVisible();
  await expect(next).toBeHidden();
  const { x, y } = await spot(page, 'failed');
  await page.mouse.click(x, y);
  const seen: (string | null)[] = [];
  for (let i = 0; i < 4; i++) {
    await next.click();
    await expect.poll(async () => (await look(page)).selected).not.toBe(seen.at(-1) ?? null);
    seen.push((await look(page)).selected);
    expect(await page.evaluate(() => window.lineage!.scene.lit!.size)).toBeGreaterThan(1);
  }
  expect(new Set(seen).size).toBe(3);
  expect(seen[3]).toBe(seen[0]);
});

test('Escape closes a card, also while a button says more about itself', async ({ page }) => {
  await open(page, '#graph=pplk8s&table=warehouse.silver.orders');
  await page.getByRole('button', { name: 'This view' }).hover();
  await expect(page.locator('.tip')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('.card')).toHaveCount(0);
});

test('a card leaves room for the map, and gives back what it took', async ({ page }) => {
  await open(page, '#graph=made-up-700&table=sales.intermediate.quotes');
  const edge = page.getByRole('separator', { name: 'Width of the card' });
  const width = async () => (await page.locator('.card').boundingBox())!.width;
  const before = (await look(page)).x;
  for (let i = 0; i < 5; i++) await edge.press('ArrowLeft');
  await expect.poll(width).toBeCloseTo(586, 0);
  await expect.poll(async () => (await look(page)).x).toBeLessThan(before - 200);
  await edge.dblclick();
  await settle(page);
  expect((await look(page)).x).toBeCloseTo(before, 0);
  // a smaller window gets a smaller card, and the size someone chose is kept
  for (let i = 0; i < 5; i++) await edge.press('ArrowLeft');
  await page.setViewportSize({ width: 800, height: 700 });
  await expect.poll(width).toBeCloseTo(380, 0);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect.poll(width).toBeCloseTo(586, 0);
});

test('a card stays clear of its table when the map changes while it makes room', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  await settle(page);
  const edges = () =>
    page.evaluate(() => {
      const { boxes, camera, selected } = window.lineage!.scene;
      const box = boxes[selected!];
      return {
        table: (box.x + box.width / 2) * camera.zoom + camera.x,
        card: document.querySelector('.card')!.getBoundingClientRect().left,
      };
    });
  await page.evaluate(async () => {
    const { scene } = window.lineage!;
    const start = scene.camera.x;
    location.hash += `&table=${encodeURIComponent(scene.view.tiles.find((t) => t.stage === 'output' && !t.more)!.key)}`;
    while (window.lineage!.scene.camera.x === start) await new Promise(requestAnimationFrame);
    location.hash += '&sort=read';
  });
  await settle(page);
  const { table, card } = await edges();
  expect(table).toBeLessThan(card);
});

test('the bare link opens the first platform', async ({ page }) => {
  await open(page, '');
  await expect.poll(async () => (await look(page)).count).toBeGreaterThan(0);
});

test('a platform that is not there says so, and leads to one that is', async ({ page, problems }) => {
  await page.goto('/#graph=nothing-here');
  await expect(page.getByText('no platform “nothing-here”')).toBeVisible();
  await page.getByRole('button', { name: 'Open pplk8s' }).click();
  await page.waitForFunction(() => window.lineage);
  problems.length = 0;
});

test('a view that breaks says so and leads back to the platform', async ({ page, problems }) => {
  await open(page, '#graph=pplk8s&table=warehouse.silver.orders');
  await page.evaluate(() => {
    const { ResizeObserver } = window;
    window.ResizeObserver = class extends ResizeObserver {
      constructor(callback: ResizeObserverCallback) {
        super(callback);
        window.ResizeObserver = ResizeObserver;
        throw new Error('broken on purpose');
      }
    };
  });
  await page.getByRole('button', { name: /^Runs/ }).click();
  await page.getByRole('button', { name: 'Show the whole platform' }).click();
  await settle(page);
  expect(await look(page)).toMatchObject({ kind: 'lanes', selected: null });
  expect(page.url()).toMatch(/#graph=pplk8s$/);
  problems.length = 0;
});

test.describe('on a phone', () => {
  test.use(PHONE);

  test('a long press says more without selecting', async ({ page }) => {
    await open(page);
    const cdp = await page.context().newCDPSession(page);
    const hold = async ({ x, y }: { x: number; y: number }) => {
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] });
      await page.waitForTimeout(600);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    };
    await hold(await spot(page));
    await expect(page.locator('.tip')).toContainText('Failed');
    expect((await look(page)).selected).toBeNull();

    const pill = page.getByRole('button', { name: /Failed$/ });
    const at = (await pill.boundingBox())!;
    await hold({ x: at.x + 20, y: at.y + 20 });
    await expect(page.locator('.tip')).toContainText('did not run because of it');
    await expect(pill).toHaveAttribute('aria-pressed', 'false');
    await pill.tap();
    await expect(pill).toHaveAttribute('aria-pressed', 'true');
  });

  test('opens as a graph that flows down, and a tap keeps the zoom', async ({ page }) => {
    await open(page);
    const before = await look(page);
    expect(before.vertical).toBe(true);
    const { x, y } = await spot(page);
    await page.touchscreen.tap(x, y);
    await expect(page.locator('.card')).toBeVisible();
    await settle(page);
    expect((await look(page)).zoom).toBeCloseTo(before.zoom, 5);
    const tile = await spot(page);
    const card = await page.locator('.card').boundingBox();
    expect(tile.y).toBeLessThan(card!.y);
  });

  const here = (page: Page) => page.locator('.pages [aria-current]').innerText();
  const swipe = async (page: Page, by: [number, number]) => {
    const cdp = await page.context().newCDPSession(page);
    const touch = (type: 'touchStart' | 'touchMove' | 'touchEnd', step?: number) =>
      cdp.send('Input.dispatchTouchEvent', {
        type,
        touchPoints: step === undefined ? [] : [{ x: 200 + by[0] * step, y: 400 + by[1] * step }],
      });
    await touch('touchStart', 0);
    for (let k = 1; k <= 8; k++) await touch('touchMove', k / 8);
    await touch('touchEnd');
    await settle(page);
  };

  test('opens on the domain where most waits for a failure, and shows it from edge to edge', async ({
    page,
  }) => {
    await open(page, '#graph=made-up-700');
    const { worst, inside } = await page.evaluate(() => {
      const { view, boxes, camera, width } = window.lineage!.scene;
      const waits = (t: (typeof view.tiles)[number]) => t.why?.waits ?? 0;
      const worst = view.tiles.reduce((a, b) => (waits(b) > waits(a) ? b : a)).domain;
      const inside = view.tiles
        .filter((t) => t.domain === worst)
        .every((t) => {
          const { x, width: wide } = boxes[t.index];
          const [from, to] = [x - wide / 2, x + wide / 2].map((at) => at * camera.zoom + camera.x);
          return from >= 0 && to <= width;
        });
      return { worst, inside };
    });
    expect(await here(page)).toBe(worst);
    expect(inside).toBe(true);
    expect((await look(page)).zoom * 25).toBeGreaterThanOrEqual(11);
  });

  test('opens on the domain with the most tables where nothing failed', async ({ page }) => {
    // without its runs nobody knows of a failure
    const list = [{ id: 'pplk8s-colleague', name: 'pplk8s' }];
    await page.route('**/graphs/index.json', (route) => route.fulfill({ json: list }));
    await open(page, '#graph=pplk8s-colleague');
    const most = await page.evaluate(() => {
      const { tiles } = window.lineage!.scene.view;
      const tables = (domain: string) =>
        tiles.reduce((n, t) => n + (t.domain === domain ? (t.more?.keys.length ?? 1) : 0), 0);
      return tiles.reduce((a, b) => (tables(b.domain) > tables(a.domain) ? b : a)).domain;
    });
    expect(await here(page)).toBe(most);
  });

  test('a swipe goes to the next domain, and nothing slides off the screen', async ({ page }) => {
    await open(page, '#graph=made-up-700');
    const names = await page.locator('.pages button').allInnerTexts();
    const first = names.indexOf(await here(page));
    const { y } = await look(page);
    await swipe(page, [-90, 12]);
    expect(await here(page)).toBe(names[first + 1]);
    await swipe(page, [-20, 0]);
    expect(await here(page)).toBe(names[first + 1]);
    await swipe(page, [30, 200]);
    expect(await here(page)).toBe(names[first + 1]);
    expect((await look(page)).y).toBeCloseTo(y, 0);
    for (const _ of names) await swipe(page, [120, 0]);
    expect(await here(page)).toBe(names[0]);
    await page.locator('.pages button').nth(1).tap();
    await settle(page);
    expect(await here(page)).toBe(names[1]);
  });

  test('the whole platform fits as numbers, and a number opens its domain', async ({ page }) => {
    await open(page, '#graph=made-up-700');
    await page.getByLabel('Fit everything').tap();
    await settle(page);
    const { ends, at, domain, rows } = await page.evaluate(() => {
      const { picture, camera, view } = window.lineage!.scene;
      const { blocks } = picture;
      const ends = blocks.map(({ box }) => (box.y + box.height / 2) * camera.zoom + camera.y);
      const { box, domain } = blocks.find((b) => b.domain === view.tiles.at(-1)!.domain)!;
      const at = { x: box.x * camera.zoom + camera.x, y: box.y * camera.zoom + camera.y };
      return { ends, at, domain, rows: new Set(blocks.map((b) => b.domain)).size };
    });
    expect(rows).toBe(8);
    expect(Math.max(...ends)).toBeLessThan(760 - 70);
    await expect(page.locator('.pages')).toHaveCount(0);
    await page.touchscreen.tap(at.x, at.y);
    await settle(page);
    expect(await here(page)).toBe(domain);
  });

  test('a table in another domain opens on its own page', async ({ page }) => {
    await open(page, '#graph=made-up-700');
    await page.getByRole('button', { name: 'Find a table' }).tap();
    await page.getByRole('combobox', { name: 'Find a table' }).fill('churn_daily_joined');
    await page.keyboard.press('Enter');
    await expect(page.locator('.card')).toBeVisible();
    await settle(page);
    expect(await here(page)).toBe('Customer');
    const low = await page.evaluate(() => {
      const { boxes, camera, selected } = window.lineage!.scene;
      return (boxes[selected!].y + boxes[selected!].height / 2) * camera.zoom + camera.y;
    });
    const card = (await page.locator('.card').boundingBox())!;
    expect(low).toBeLessThan(card.y);
  });

  test('what a page has to do with in another domain is on it too, and a press goes there', async ({
    page,
  }) => {
    await open(page, '#graph=pplk8s');
    await page
      .locator('.pages button', { hasText: 'Partner outreach' })
      .evaluate((e: HTMLElement) => e.click());
    await settle(page);
    const at = await page.evaluate(() => {
      const { view, picture, camera } = window.lineage!.scene;
      const { of, sheets } = picture.pages!;
      const { guests } = sheets[of[picture.lanes.findIndex((l) => l.domain === 'Partner outreach')]];
      const { x, y } = guests.get(view.tiles.find((t) => t.name === 'Metrics agent')!.index)!;
      return { x: x * camera.zoom + camera.x, y: y * camera.zoom + camera.y };
    });
    await page.touchscreen.tap(at.x, at.y);
    await expect(page.locator('.card h2')).toContainText('Metrics agent');
    await settle(page);
    expect(await here(page)).toBe('Metrics');
  });

  test('a count can be pressed while one domain is open', async ({ page }) => {
    await open(page, '#graph=pplk8s');
    const finance = page.locator('.pages button', { hasText: 'Finance' });
    for (let i = 0; i < 2; i++) {
      await finance.evaluate((e: HTMLElement) => e.click());
      await settle(page);
    }
    await expect(page.locator('.pages')).toHaveCount(0);
    const count = page.locator('.pill.look');
    await count.tap();
    await expect(count).toHaveAttribute('aria-pressed', 'true');
  });

  test('pinch zooms and a drag pans', async ({ page }) => {
    await open(page);
    const before = await look(page);
    const cdp = await page.context().newCDPSession(page);
    const touch = (type: 'touchStart' | 'touchMove' | 'touchEnd', points: [number, number][]) =>
      cdp.send('Input.dispatchTouchEvent', { type, touchPoints: points.map(([x, y], id) => ({ x, y, id })) });
    await touch('touchStart', [
      [150, 300],
      [240, 300],
    ]);
    for (let k = 1; k < 9; k++)
      await touch('touchMove', [
        [150 - k * 6, 300],
        [240 + k * 6, 300],
      ]);
    await touch('touchEnd', []);
    const zoomed = await look(page);
    expect(zoomed.zoom).toBeGreaterThan(before.zoom * 1.3);
    await touch('touchStart', [[200, 300]]);
    for (let k = 1; k < 9; k++) await touch('touchMove', [[200 - k * 9, 300]]);
    await touch('touchEnd', []);
    expect((await look(page)).x).toBeLessThan(zoomed.x - 30);
  });
});

for (const width of [320, 390, 768, 1024, 1440])
  test(`nothing runs off the side at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 760 });
    await open(page, '#graph=made-up-700');
    const outside = await page
      .locator('.top button:visible, .dock > *:visible')
      .evaluateAll((all) => all.filter((e) => e.getBoundingClientRect().right > innerWidth).length);
    expect(outside).toBe(0);
  });

test('domains keep their names when a card moves the map under them', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 860 });
  await open(page, '#graph=pplk8s');
  const names = page.locator('.lanes span:visible');
  const all = await names.allInnerTexts();
  expect(all.length).toBeGreaterThan(8);
  await open(page, '#graph=pplk8s&table=warehouse.silver.orders');
  await expect(page.locator('.lanes')).toHaveClass(/slim/);
  expect(await names.allInnerTexts()).toEqual(all);
});

test('a layer folds away at its name, and a press on that shows it again', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 700 });
  await open(page, '#graph=pplk8s');
  const raw = () =>
    page.evaluate(() => window.lineage!.scene.view.tiles.filter((t) => t.stage === 'raw' && !t.more).length);
  const before = await raw();
  const name = page.getByRole('button', { name: /^Raw/ });
  await name.hover();
  await page.getByRole('button', { name: 'Fold Raw away' }).click();
  await expect.poll(raw).toBe(0);
  expect(page.url()).toContain('fold=raw');
  await settle(page);
  const { left, right } = await edges(page);
  expect(left).toBeGreaterThan(0);
  expect(right).toBeLessThan(1024);
  await name.click();
  await expect.poll(raw).toBe(before);
  expect(page.url()).not.toContain('fold');
});

test.describe('on a phone, folding a layer', () => {
  test.use(PHONE);
  for (const [stage, n] of [
    ['Raw', 1],
    ['Delivered', 5],
  ] as const)
    test(`${stage} keeps the first layer and the domain in the middle in sight`, async ({ page }) => {
      // with its reason on the map the domain has a page to itself, before and after
      await open(page, '#graph=pplk8s&show=reasons');
      const domain = page.locator('.pages button', { hasText: 'TLC' });
      await page.getByRole('button', { name: new RegExp(`^${stage}`) }).tap();
      const before = (await domain.boundingBox())!.x;
      await page.getByRole('button', { name: `Fold ${stage} away` }).tap();
      await settle(page);
      await expect(page.locator('.stages > div').nth(n)).toBeVisible();
      await expect(page.locator('.stages > .stuck')).toHaveCount(0);
      expect(Math.abs((await domain.boundingBox())!.x - before)).toBeLessThan(2);
    });
});

test('without a pointer a layer offers to fold once its name is pressed', async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 390, height: 780 },
    hasTouch: true,
    isMobile: true,
  });
  const page = await context.newPage();
  await open(page, '#graph=pplk8s');
  const fold = page.getByRole('button', { name: /^Fold / });
  await expect(fold).toHaveCount(0);
  await page.getByRole('button', { name: /^Bronze/ }).tap();
  await expect(fold).toHaveCount(1);
  await fold.tap();
  await expect.poll(() => page.url()).toContain('fold=');
  await context.close();
});

test('zooming out stops where the whole map is in sight', async ({ page }) => {
  await open(page, '#graph=made-up-700');
  await page.mouse.move(700, 400);
  for (let i = 0; i < 12; i++) await page.mouse.wheel(0, 400);
  await settle(page);
  const { left, right } = await edges(page);
  expect(right - left).toBeGreaterThan(page.viewportSize()!.width * 0.6);
});

test('a table that is partly made up says what is not real about it', async ({ page }) => {
  await open(page, '#graph=pplk8s&table=system:shop');
  await page.getByRole('button', { name: 'Partly made up' }).hover();
  await expect(page.locator('.tip')).toContainText('No shop exists.');
});

test('a state someone asked for is forgotten on another platform', async ({ page }) => {
  await page.goto('/#graph=made-up-700');
  await page.getByRole('button', { name: /Failed$/ }).click();
  const dimmed = () => page.evaluate(() => !!window.lineage?.scene.hits);
  await expect.poll(dimmed).toBe(true);
  await page.getByRole('combobox', { name: 'Platform' }).selectOption('corner-shop');
  await expect.poll(async () => (await look(page)).count).toBeLessThan(50);
  expect(await dimmed()).toBe(false);
});

test('a layer drags wider, and two presses fit its names', async ({ page }) => {
  // low enough for its height to set the zoom, before and after
  await page.setViewportSize({ width: 1280, height: 660 });
  await page.goto('/#graph=pplk8s');
  await page.waitForFunction(() => window.lineage);
  const box = (name: string) =>
    page.evaluate((name) => {
      const { view, boxes, camera } = window.lineage!.scene;
      const { x, width } = boxes[view.tiles.find((t) => t.name === name)!.index];
      return { left: (x - width / 2) * camera.zoom + camera.x, width: width * camera.zoom };
    }, name);
  const [layer, before, after] = ['brz_synthetic_orders', 'synthetic_orders', 'slv_orders'];
  const was = { layer: await box(layer), before: await box(before), after: await box(after) };
  const edge = page.getByRole('separator', { name: 'Width of Bronze' });
  const { x, y, width, height } = (await edge.boundingBox())!;
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await page.mouse.move(x + width / 2 + 60, y + height / 2, { steps: 4 });
  await page.mouse.up();
  await expect.poll(async () => (await box(layer)).width).toBeCloseTo(was.layer.width + 60, 0);
  expect((await box(layer)).left).toBeCloseTo(was.layer.left, 0);
  expect((await box(before)).left).toBeCloseTo(was.before.left, 0);
  expect((await box(after)).left).toBeCloseTo(was.after.left + 60, 0);
  await page.reload();
  await page.waitForFunction(() => window.lineage);
  await expect.poll(async () => (await box(layer)).width).toBeCloseTo(was.layer.width + 60, 0);
  await edge.dblclick();
  await expect.poll(async () => (await box(layer)).width).toBeLessThan(was.layer.width + 40);
  await page.getByRole('button', { name: 'Fit everything' }).dblclick();
  await expect.poll(async () => (await box(layer)).width).toBeCloseTo(was.layer.width, 0);
});

test('a wider card shows what is before and after, and stays that wide', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=warehouse.silver.orders');
  const card = page.locator('.card');
  await expect(card).toBeVisible();
  await expect(card.getByRole('button', { name: 'brz_synthetic_orders' })).toHaveCount(0);
  const edge = page.getByRole('separator', { name: 'Width of the card' });
  const { x, y, width, height } = (await edge.boundingBox())!;
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await page.mouse.move(x + width / 2 - 200, y + height / 2, { steps: 5 });
  await page.mouse.up();
  await expect.poll(async () => (await card.boundingBox())!.width).toBeCloseTo(506, 0);
  await page.reload();
  await card.getByRole('button', { name: 'brz_synthetic_orders' }).click();
  await expect(card).toContainText('brz_synthetic_orders');
  await edge.dblclick();
  await expect.poll(async () => (await card.boundingBox())!.width).toBeCloseTo(306, 0);
});

test.describe('a card on a phone', () => {
  test.use({ viewport: { width: 390, height: 760 }, hasTouch: true, isMobile: true });

  test('is pulled up for more, and down until it is gone', async ({ page }) => {
    await page.goto('/#graph=pplk8s&table=warehouse.silver.orders');
    const more = page.locator('.card .beside');
    // for a moment presses go to the map below it
    await expect(page.locator('.card')).toHaveCSS('pointer-events', 'auto');
    await expect(more).toBeHidden();
    const pull = async (by: number) => {
      const { x, y, width, height } = (await page.locator('.pull').boundingBox())!;
      await page.mouse.move(x + width / 2, y + height / 2);
      await page.mouse.down();
      await page.mouse.move(x + width / 2, y + height / 2 + by, { steps: 4 });
      await page.mouse.up();
    };
    await pull(-80);
    await expect(more).toBeVisible();
    await pull(80);
    await expect(more).toBeHidden();
    await page.locator('.pull').click();
    await expect(more).toBeVisible();
    await page.locator('.pull').click();
    await pull(80);
    await expect(page.locator('.card')).toHaveCount(0);
  });
});

test('a link to a followed table fits it above its card on a phone', async ({ page }) => {
  await page.setViewportSize(PHONE.viewport);
  await open(page, '#graph=made-up-700');
  await page.evaluate(() => (location.hash = 'graph=made-up-700&table=sales.intermediate.quotes&follow=1'));
  const card = page.locator('.card');
  await expect(card).toBeVisible();
  await settle(page);
  const [left, right, low] = await page.evaluate(() => {
    const { boxes, camera } = window.lineage!.scene;
    const on = (edge: (b: (typeof boxes)[number]) => number, at: number) =>
      boxes.map((b) => edge(b) * camera.zoom + at);
    return [
      Math.min(...on((b) => b.x - b.width / 2, camera.x)),
      Math.max(...on((b) => b.x + b.width / 2, camera.x)),
      Math.max(...on((b) => b.y + b.height / 2, camera.y)),
    ];
  });
  expect(left).toBeGreaterThan(0);
  expect(right).toBeLessThan(390);
  expect(low).toBeLessThan((await card.boundingBox())!.y);
});

test('on a phone the card of a followed table leaves its room to the map until it is pressed', async ({
  page,
}) => {
  await page.setViewportSize(PHONE.viewport);
  await open(page, '#graph=made-up-700&table=sales.intermediate.quotes');
  const card = page.locator('.card');
  const size = async () => (await card.boundingBox())!.height;
  await expect(card.getByRole('button', { name: 'Follow' })).toBeVisible();
  const before = await size();
  await card.getByRole('button', { name: 'Follow' }).click();
  await expect.poll(size).toBeLessThan(before * 0.6);
  await settle(page);
  const free = (await card.boundingBox())!.y;
  const low = await page.evaluate(() => {
    const { boxes, camera } = window.lineage!.scene;
    return Math.max(...boxes.map((b) => (b.y + b.height / 2) * camera.zoom + camera.y));
  });
  // the map takes what the card gave
  expect(low).toBeLessThan(free);
  expect(low).toBeGreaterThan(free - 80);
  await card.locator('h2').click();
  await expect.poll(size).toBeGreaterThan(before);
});

test('a tablet held upright shows whole domains, and its card is below them', async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await open(page, '#graph=pplk8s');
  await settle(page);
  const { cut, domains, at } = await page.evaluate(() => {
    const { boxes, camera, picture, view } = window.lineage!.scene;
    const [left, right] = [-camera.x / camera.zoom, (innerWidth - camera.x) / camera.zoom];
    const on = view.tiles.filter((t) => boxes[t.index].x > left && boxes[t.index].x < right);
    const { x, y, width } = boxes[on[0].index];
    return {
      cut: on.filter(
        ({ index: i }) => boxes[i].x - boxes[i].width / 2 < left || boxes[i].x + width / 2 > right,
      ),
      domains: new Set(on.map((t) => t.domain)).size,
      at: [x * camera.zoom + camera.x, y * camera.zoom + camera.y, picture.pages!.stops.length],
    };
  });
  expect(cut).toEqual([]);
  expect(domains).toBeGreaterThan(1);
  expect(at[2]).toBeGreaterThan(1);
  await page.mouse.click(at[0], at[1]);
  const card = (await page.locator('.card').boundingBox())!;
  expect(card.width).toBeLessThan(601);
  expect(card.y).toBeGreaterThan(1180 / 2);
});

const text = (page: Page) => page.evaluate(() => window.lineage!.scene.view.tiles.map((t) => t.name));

test('what tables share takes the rest off the map, and the address carries it', async ({ page }) => {
  await open(page);
  await page.getByRole('button', { name: 'This view' }).click();
  await page.getByRole('button', { name: 'Owner' }).click();
  const choice = page.getByRole('group', { name: 'Show only tables with' });
  await choice.getByRole('button', { name: /^Only Sales team/ }).click();
  await expect(page.getByRole('button', { name: /^Show/ })).toContainText('Sales team');
  await page.keyboard.press('Escape');
  const rule = page.getByRole('group', { name: /^Shows \d+ of 129 tables/ });
  await expect(rule).toBeVisible();
  const owners = await page.evaluate(() => [
    ...new Set(window.lineage!.scene.view.tiles.flatMap((t) => (t.node && !t.guest ? [t.node.owner] : []))),
  ]);
  expect(owners).toEqual(['Sales team']);
  const few = (await text(page)).length;

  await page.reload();
  await page.waitForFunction(() => window.lineage);
  expect((await text(page)).length).toBe(few);
  await page.locator('.rule').getByRole('button', { name: 'Only Sales team' }).click();
  await page.locator('.several').getByRole('button', { name: 'All but Sales team' }).click();
  await expect(page.locator('.rule').getByRole('button', { name: 'All but Sales team' })).toBeVisible();
  await expect(page.getByRole('checkbox', { name: 'Sales team' })).not.toBeChecked();
  await page.getByRole('button', { name: 'Drop Sales team' }).click();
  await expect(rule).toBeHidden();
});

test('several domains are chosen from the one button that a first one leaves', async ({ page }) => {
  await open(page);
  const domains = () =>
    page.evaluate(() => [
      ...new Set(window.lineage!.scene.view.tiles.filter((t) => !t.guest).map((t) => t.domain)),
    ]);
  await page.locator('.lanes button', { hasText: 'Finance' }).click();
  await page.locator('.rule').getByRole('button', { name: 'Only Finance' }).click();
  await page.getByRole('checkbox', { name: 'Supply' }).click();
  await expect.poll(async () => (await domains()).sort()).toEqual(['Finance', 'Supply']);
  await expect(page.locator('.lanes button')).toHaveCount(2);
  // the list is still there for the next one
  await page.getByRole('checkbox', { name: 'Sales' }).click();
  await expect.poll(async () => (await domains()).length).toBe(3);
  await expect(page.locator('.rule')).toHaveCount(1);
  await expect(page.locator('.rule')).toContainText('Finance, Supply +1');
  await page.keyboard.press('Escape');
  await expect(page.locator('.several')).toBeHidden();
  await page.getByRole('button', { name: 'Drop Finance' }).click();
  await expect(page.locator('.rule')).toHaveCount(0);
});

test('finding a table that a filter leaves out brings it back', async ({ page }) => {
  await open(page, '#graph=made-up-130&only=stage:mart');
  await page.keyboard.press('/');
  await page.getByRole('combobox').fill('stg_sales');
  await page.keyboard.press('Enter');
  await expect(page.locator('.card')).toBeVisible();
  expect(page.url()).not.toContain('only=');
});

test('a table that went away under the names at the top cannot be pressed', async ({ page }) => {
  await open(page, '#graph=made-up-130');
  const top = () =>
    page.evaluate(() => {
      const { view, boxes, camera } = window.lineage!.scene;
      const box = boxes[view.tiles.find((t) => t.status === 'failed')!.index];
      return [box.x * camera.zoom + camera.x, box.y * camera.zoom + camera.y];
    });
  const [x, y] = await top();
  await page.mouse.move(x + 120, 500);
  await page.mouse.down();
  await page.mouse.move(x + 120, 500 - (y - 80) / 2, { steps: 4 });
  await page.mouse.move(x + 120, 500 - (y - 80), { steps: 4 });
  await page.mouse.up();
  const [, now] = await top();
  expect(now).toBeLessThan(90);
  await expect(page.locator('.shade')).toHaveCSS('opacity', '1');
  await page.mouse.click(x, now);
  await expect(page.locator('.card')).toHaveCount(0);
});

test('a filter that nothing passes says so and can be taken away', async ({ page }) => {
  await page.goto('/#graph=made-up-130&only=owner:Nobody');
  await expect(page.getByText('No table matches')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => window.lineage?.scene.view.tiles.length);
});

test('lanes by owner and the slowest first, kept in the address', async ({ page }) => {
  await open(page);
  await page.getByRole('button', { name: 'This view' }).click();
  await page.getByRole('button', { name: /^Group by/ }).click();
  await page.getByRole('group', { name: 'Group by' }).getByRole('button', { name: 'Owner' }).click();
  await page.getByRole('button', { name: /^First/ }).click();
  await page.getByRole('button', { name: 'Build time' }).click();
  await page.keyboard.press('Escape');
  await expect(page.locator('.arrange')).toBeHidden();
  await expect(page.getByRole('button', { name: 'Finance team' })).toBeVisible();
  const said = () => page.evaluate(() => window.lineage!.scene.view.tiles.filter((t) => t.say).length);
  expect(await said()).toBeGreaterThan(10);
  await page.reload();
  await page.waitForFunction(() => window.lineage);
  expect(await said()).toBeGreaterThan(10);
  await page.getByRole('button', { name: 'Finance team' }).click();
  await expect(page.getByRole('button', { name: 'Only Finance team' })).toBeVisible();
});

test('a layer with made-up parts says so once, and what of it is real', async ({ page }) => {
  await page.goto('/#graph=pplk8s');
  await page.getByRole('button', { name: 'Sources', exact: true }).hover();
  await expect(page.locator('.tip')).toContainText('except Open-Meteo and NYC taxi trip files');
  // a layer with a few of them only says so on hover
  await page.getByRole('button', { name: 'Bronze', exact: true }).hover();
  await expect(page.locator('.tip')).toContainText('partly made up');
});
