import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';

/** What the camera of an iPhone 15 takes on both sides. */
const CAMERA = 59;
test.use({ viewport: { width: 852, height: 343 }, hasTouch: true, isMobile: true });

const open = async (page: Page, rest = '') => {
  await page.goto(`/#graph=pplk8s${rest}`);
  await page.waitForFunction(() => window.lineage);
};
/** Where buttons and names are, of those on show. */
const places = (page: Page, which: string) =>
  page
    .locator(which)
    .evaluateAll((all) =>
      all
        .filter((e) => e.checkVisibility({ visibilityProperty: true }))
        .map((e) => e.getBoundingClientRect().toJSON() as DOMRect),
    );

test('nothing to read or press is under the camera of a phone held sideways', async ({ page }) => {
  const phone = await page.context().newCDPSession(page);
  const insets = { left: CAMERA, right: CAMERA, top: 0, bottom: 21 };
  await phone.send('Emulation.setSafeAreaInsetsOverride', { insets });
  for (const rest of ['', '&table=warehouse.silver.orders', '&runs=1']) {
    await open(page, rest);
    await expect
      .poll(async () => {
        const all = await places(page, '.lanes button, .top :is(button, select), .card button, .unfold');
        return (
          all.length > 3 && all.filter((r) => r.left < CAMERA || r.right > 852 - CAMERA).map((r) => r.left)
        );
      })
      .toEqual([]);
  }
});

for (const width of [667, 852])
  test(`a phone of ${width} px held sideways shows the map from left to right, with nothing on it`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 331 });
    await open(page);
    expect(await page.evaluate(() => window.lineage!.scene.picture.vertical)).toBe(false);
    await expect(page.locator('.dock')).toHaveCount(0);
    await expect(page.locator('.top').getByRole('button', { name: /^Runs/ })).toBeVisible();
    const row = await places(page, '.top :is(button, select)');
    expect(Math.max(...row.map((r) => r.right))).toBeLessThanOrEqual(width);
    expect(Math.max(...row.map((r) => r.top)) - Math.min(...row.map((r) => r.top))).toBeLessThan(4);
    // the whole button is in the card, also while a run is open
    await page.getByRole('button', { name: /^Runs/ }).click();
    await page.locator('.run.failed').first().click();
    await page.waitForFunction(() => window.lineage!.scene.run);
    await page.evaluate(() => {
      const run = new URLSearchParams(location.hash.slice(1)).get('run');
      location.hash = `graph=pplk8s&run=${run}&table=warehouse.silver.tlc_trips`;
    });
    const follow = page.locator('.card .main');
    await expect(follow).toBeInViewport({ ratio: 1 });
    const card = (await page.locator('.card').boundingBox())!;
    const button = (await follow.boundingBox())!;
    expect(button.y + button.height).toBeLessThanOrEqual(card.y + card.height);
  });

test('the card of a followed table leaves its way in sight on a phone held sideways', async ({ page }) => {
  await open(page, '&table=warehouse.silver.tlc_trips');
  const card = page.locator('.card');
  const high = async () => (await card.boundingBox())!.height;
  const before = await high();
  await card.locator('.main').click();
  await expect.poll(high).toBeLessThan(before * 0.6);
  /** Tables that lie under the card or off the screen. */
  const hidden = async () => {
    const { x, y, width, height } = (await card.boundingBox())!;
    return page.evaluate(
      ([left, top, right, bottom]) => {
        const { boxes, camera } = window.lineage!.scene;
        return boxes
          .map((b) => [b.x * camera.zoom + camera.x, b.y * camera.zoom + camera.y])
          .filter(([x, y]) => x < 0 || x > innerWidth || (x > left && x < right && y > top && y < bottom))
          .length;
      },
      [x, y, x + width, y + height],
    );
  };
  await expect.poll(hidden).toBe(0);
  await card.locator('h2').click();
  await expect.poll(high).toBeGreaterThan(before * 0.9);
});

for (const [width, height] of [
  [760, 1000],
  [820, 1106],
  [1180, 640],
])
  test(`all buttons are in one row at the top at ${width} x ${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto('/#graph=made-up-700');
    await page.waitForFunction(() => window.lineage);
    await expect(page.locator('.dock')).toHaveCount(0);
    const row = await places(page, '.top :is(button, select)');
    expect(row.length).toBeGreaterThan(6);
    const sorted = row.sort((a, b) => a.left - b.left);
    expect(sorted.at(-1)!.right).toBeLessThanOrEqual(width);
    expect(sorted.every((r, i) => !i || r.left >= sorted[i - 1].right - 1)).toBe(true);
    // the strip of a run takes the place that the buttons had
    await page.getByRole('button', { name: /^Runs/ }).click();
    await page.locator('.run').first().click();
    await page.waitForFunction(() => window.lineage!.scene.run);
    const [strip] = await places(page, '.strip');
    expect(height - strip.bottom).toBeLessThan(20);
  });
