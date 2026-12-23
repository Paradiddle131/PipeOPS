import type { Page } from '@playwright/test';
import { expect, test } from './test.ts';

async function open(page: Page, hash: string) {
  await page.goto(`/#${hash}`);
  await page.waitForFunction(() => window.lineage);
}
const selected = (page: Page) =>
  page.evaluate(() => {
    const { view, selected } = window.lineage!.scene;
    return selected === null ? null : view.tiles[selected].key;
  });
const said = (page: Page) => page.locator('main > [aria-live]');

test('arrow keys reach every table that reads from one', async ({ page }) => {
  await open(page, 'graph=pplk8s');
  // the one with most readers in other layers than its first
  const { from, readers } = await page.evaluate(() => {
    const { tiles } = window.lineage!.scene.view;
    const layers = (t: (typeof tiles)[number]) => new Set(t.out.map((i) => tiles[i].stage)).size;
    const [most] = tiles.filter((t) => !t.more).sort((a, b) => layers(b) - layers(a));
    return { from: most.key, readers: [...new Set(most.out)].map((i) => tiles[i].key) };
  });
  expect(readers.length).toBeGreaterThan(1);
  await open(page, `graph=pplk8s&table=${encodeURIComponent(from)}`);
  await expect.poll(() => selected(page)).toBe(from);
  await page.locator('.stage').focus();
  const met = new Set<string | null>();
  for (const key of ['ArrowRight', ...readers.slice(1).map(() => 'ArrowDown')]) {
    const before = await selected(page);
    await page.keyboard.press(key);
    await expect.poll(() => selected(page)).not.toBe(before);
    met.add(await selected(page));
  }
  expect(met).toEqual(new Set(readers));
  await page.keyboard.press('ArrowLeft');
  await expect.poll(() => selected(page)).toBe(from);
});

test('one key leads from the map into the card, and Escape back to the map', async ({ page }) => {
  await open(page, 'graph=pplk8s');
  const card = page.getByRole('complementary', { name: 'Selected' });
  await page.locator('.stage').focus();
  await page.keyboard.press('ArrowRight');
  await expect(card).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(card).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(card.locator(':focus')).toHaveCount(1);
  await page.keyboard.press('Escape');
  await expect(page.locator('.stage')).toBeFocused();
  await expect(card).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(card).toHaveCount(0);
});

test('the focus goes to what opens', async ({ page }) => {
  await open(page, 'graph=pplk8s');
  await page.keyboard.press('/');
  await page.keyboard.type('orders');
  await page.keyboard.press('Enter');
  await expect(page.locator('.finder')).toHaveCount(0);
  await expect(page.locator('.stage').first()).toBeFocused();
  // closing a card from inside it
  await page.keyboard.press('Tab');
  await page.locator('.card').getByRole('button', { name: 'Close' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.stage').first()).toBeFocused();
  await page.getByRole('button', { name: /^Runs/ }).focus();
  await page.keyboard.press('Enter');
  const runs = page.getByRole('region', { name: 'Runs' });
  await expect(runs).toBeFocused();
  await runs.locator('.run').first().focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.stage').first()).toBeFocused();
});

test('it is said why a table failed and how many wait for it', async ({ page }) => {
  await open(page, 'graph=made-up-130');
  await page.locator('.stage').focus();
  await page.keyboard.press('ArrowRight');
  await expect(said(page)).toHaveText(
    /, Failed, .+, \d+ tables? waiting for it, reads from \d+, read by \d+/,
  );
});

test('what the arrow keys come to in the search is announced and in sight', async ({ page }) => {
  await open(page, 'graph=made-up-700');
  await page.keyboard.press('/');
  const words = page.getByRole('combobox', { name: 'Find a table' });
  await words.fill('orders');
  const chosen = page.getByRole('option', { selected: true });
  const points = async () =>
    expect(words).toHaveAttribute('aria-activedescendant', (await chosen.getAttribute('id'))!);
  await expect(chosen).toContainText('orders');
  await points();
  await words.fill('');
  await expect(page.locator('.found [role=status]')).toHaveText(/^\d+ found$/);
  for (let i = 0; i < 30; i++) await page.keyboard.press('ArrowDown');
  await expect(chosen).toHaveText(/^See \d+ more$/);
  await expect(chosen).toBeInViewport({ ratio: 1 });
  await points();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('option')).toHaveCount(91);
  await expect(chosen).not.toHaveText(/^See/);
  await points();
});
