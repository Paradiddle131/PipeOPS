import { expect, test as plain, type Page } from '@playwright/test';

/** Every test fails when the page reports an error. One that wants an error empties `problems` afterwards. */
export const test = plain.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on('pageerror', (e) => problems.push(e.message));
      page.on('console', (m) => m.type() === 'error' && problems.push(m.text()));
      await use(problems);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});
/** Waits until the camera has stopped moving. */
export async function settle(page: Page) {
  const look = () =>
    page.evaluate(() => {
      const { view, camera } = window.lineage!.scene;
      return [view.kind, camera.x, camera.y, camera.zoom].join();
    });
  await expect
    .poll(async () => {
      const before = await look();
      await page.waitForTimeout(150);
      return before === (await look());
    })
    .toBe(true);
}
export { expect };
