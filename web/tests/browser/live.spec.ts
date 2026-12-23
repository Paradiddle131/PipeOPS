import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';
import type { GraphFile } from '../../src/graph/types.ts';
import type { Heard } from '../../src/live/useLive.ts';

const scene = (page: Page) =>
  page.evaluate(() => {
    const { view, camera, selected, boxes } = window.lineage!.scene;
    const at = Object.fromEntries(
      view.tiles.map((t) => [
        t.key,
        [boxes[t.index].x * camera.zoom + camera.x, boxes[t.index].y * camera.zoom + camera.y].map(
          Math.round,
        ),
      ]),
    );
    const failed = view.tiles.filter((t) => t.status === 'failed' && !t.more).map((t) => t.key);
    return { at, zoom: camera.zoom, failed, selected: selected === null ? null : view.tiles[selected].key };
  });

/** A platform that somebody follows, and a way to let something happen there. */
async function follow(page: Page, id = 'made-up-700', runs = false) {
  const file: GraphFile = await (await page.request.get(`/graphs/${id}.json`)).json();
  let version = 1;
  let sources: Heard[] = [{ name: 'Airflow', heard: new Date().toISOString() }];
  await page.route('**/graphs/index.json', (r) =>
    r.fulfill({ json: [{ id, name: 'Shop', live: true, runs }] }),
  );
  await page.route(`**/graphs/${id}.json*`, (r) => r.fulfill({ json: file }));
  await page.route(`**/graphs/${id}/live.json`, (r) => {
    const at = new Date().toISOString();
    return r.fulfill({
      json: { at, until: at, every: 5, files: { graph: `v${version}`, traces: `v${version}` }, sources },
    });
  });
  await page.goto('/');
  await page.waitForFunction(() => window.lineage);
  await page.waitForTimeout(700);
  return {
    file,
    news: () => version++,
    say: (next: Heard[]) => (sources = next),
  };
}

test('a table that fails turns red and nothing else moves', async ({ page }) => {
  const platform = await follow(page);
  await page.mouse.move(700, 400);
  await page.mouse.wheel(0, -500);
  await page.waitForTimeout(500);
  const before = await scene(page);
  // one on the screen, and one that is folded away
  const all = platform.file.nodes.filter((n) => n.status === 'ok' && before.at[n.id] && n.stage === 'mart');
  // its cross makes the longest name need more room than its layer has
  const shown = all.sort((a, b) => b.name.length - a.name.length)[0];
  const folded = platform.file.nodes.find((n) => n.status === 'ok' && !before.at[n.id])!;
  shown.status = folded.status = 'failed';
  platform.news();
  await expect.poll(async () => (await scene(page)).failed).toContain(shown.id);
  const after = await scene(page);
  expect(after.failed).toContain(folded.id);
  const moved = Object.keys(before.at).filter((k) => `${after.at[k] ?? before.at[k]}` !== `${before.at[k]}`);
  expect(moved).toEqual([]);
});

test('a failure that says why folds nothing away while someone looks', async ({ page }) => {
  const id = 'made-up-130';
  const traces = await (await page.request.get(`/graphs/${id}/traces.json`)).json();
  const problems = traces.problems;
  await page.route(`**/graphs/${id}/traces.json*`, (r) => r.fulfill({ json: traces }));
  traces.problems = [];
  const platform = await follow(page, id, true);
  const before = await scene(page);
  traces.problems = problems;
  platform.news();
  await expect
    .poll(() => page.evaluate(() => window.lineage!.scene.view.tiles.some((t) => t.why)))
    .toBe(true);
  expect((await scene(page)).at).toEqual(before.at);
});

test('new tables make room for themselves around what someone looks at', async ({ page }) => {
  const platform = await follow(page);
  const [x, y] = [720, 360];
  await page.mouse.move(x, y);
  await page.mouse.wheel(0, -500);
  await page.waitForTimeout(500);
  const before = await scene(page);
  const { width, height } = page.viewportSize()!;
  const far = ([a, b]: number[]) => Math.hypot(a - width / 2, b - height / 2);
  const middle = Object.keys(before.at).sort((a, b) => far(before.at[a]) - far(before.at[b]))[0];
  const like = platform.file.nodes[0];
  for (let i = 0; i < 3; i++)
    platform.file.nodes.unshift({ ...like, id: `new${i}`, name: `new${i}`, domain: 'aa' });
  platform.news();
  await expect.poll(async () => Object.keys((await scene(page)).at)).toContain('new1');
  const after = await scene(page);
  expect(after.zoom).toBe(before.zoom);
  expect(after.at[middle]).toEqual(before.at[middle]);
});

test('a page opened before the first map says that it is being read, and then shows it', async ({ page }) => {
  await follow(page);
  let there = false;
  await page.route('**/graphs/made-up-700*{,/live.json}', (r) =>
    there ? r.fallback() : r.fulfill({ json: null }),
  );
  await page.reload();
  await expect(page.getByText('Reading the platform for the first time')).toBeVisible();
  there = true;
  await expect(page.getByRole('button', { name: 'Follows the platform' })).toBeVisible();
});

test('a source that is read for the first time says so until it is there', async ({ page }) => {
  const platform = await follow(page);
  platform.say([{ name: 'Airflow' }]);
  await expect(page.getByRole('button', { name: 'Reading Airflow' })).toBeVisible();
  platform.say([{ name: 'Airflow', heard: new Date().toISOString() }]);
  await expect(page.getByRole('button', { name: 'Follows the platform' })).toBeVisible();
});

test('a source that goes silent says so and since when', async ({ page }) => {
  const platform = await follow(page);
  await expect(page.getByRole('button', { name: 'Follows the platform' })).toBeVisible();
  platform.say([{ name: 'Airflow', heard: '2026-01-02T03:04:00Z', problem: 'Airflow does not answer' }]);
  const silent = page.getByRole('button', { name: /^Airflow silent since .*\d\d:\d\d$/ });
  await silent.click();
  await expect(page.getByText('Airflow does not answer')).toBeVisible();
  platform.say([{ name: 'Airflow', heard: new Date().toISOString() }]);
  await expect(page.getByRole('button', { name: 'Follows the platform' })).toBeVisible();
});

test('the page notices by itself that nobody writes news any more', async ({ page, problems }) => {
  await page.clock.install();
  await follow(page);
  await page.route('**/live.json', (r) => r.abort());
  for (let i = 0; i < 14; i++) {
    await page.clock.runFor(2100);
    await page.waitForTimeout(30);
  }
  await expect(page.getByRole('button', { name: /^PipeOPS silent since/ })).toBeVisible();
  problems.length = 0;
});

test('a sign-in that is over says so at once, and a press goes to sign in', async ({ page, problems }) => {
  await follow(page);
  await page.route('**/live.json', (r) => r.fulfill({ status: 401, body: 'no' }));
  await page.getByRole('button', { name: 'Signed out' }).click();
  await page.waitForEvent('load');
  await expect(page.getByRole('button', { name: 'Signed out' })).toBeHidden();
  problems.length = 0;
});

test('who signed in can sign out, and shares links that survive a sign-in', async ({ page }) => {
  await follow(page);
  const [id, reader] = ['made-up-700', 'ada@shop.example'];
  await page.route('**/graphs/index.json', (r) =>
    r.fulfill({ json: [{ id, name: 'Shop', live: true, reader, sign_out: '/oauth2/sign_out' }] }),
  );
  await page.goto('/?graph=made-up-700&by=owner');
  await expect(page).toHaveURL(/\/#graph=made-up-700&by=owner$/);
  await page.evaluate(() => (navigator.clipboard.writeText = () => Promise.reject(new Error('no'))));
  await page.getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByRole('link', { name: 'Sign out' })).toHaveAttribute('href', '/oauth2/sign_out');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'This view' }).click();
  await page.getByRole('button', { name: 'Link', exact: true }).click();
  await expect(page.getByLabel('Link to this view')).toHaveValue(/\/\?graph=made-up-700&by=owner$/);
});

test('a page behind another one says in its title what failed', async ({ page }) => {
  await page.clock.install();
  const platform = await follow(page);
  const was = await page.title();
  expect(was).toMatch(/Shop · PipeOPS$/);
  const hide = (hidden: boolean) =>
    page.evaluate((to) => {
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => to });
      document.dispatchEvent(new Event('visibilitychange'));
    }, hidden);
  await hide(true);
  const before = platform.file.nodes.filter((n) => n.status === 'failed').length;
  platform.file.nodes.find((n) => n.status === 'ok')!.status = 'failed';
  platform.say([{ name: 'Airflow', problem: 'Airflow does not answer' }]);
  platform.news();
  await expect
    .poll(async () => (await page.clock.fastForward(31_000), page.title()))
    .toBe(`${before + 1} failed · Airflow silent · Shop · PipeOPS`);
});
