import { expect, test } from './test.ts';

test('an open pull request shows what it touches, reaches and breaks, and Escape goes back', async ({
  page,
}) => {
  await page.goto('/#graph=made-up-130');
  await page.waitForFunction(() => window.lineage);
  const tables = () => page.evaluate(() => window.lineage!.scene.view.tiles.length);
  const all = await tables();
  await page.getByRole('button', { name: /open pull request/ }).click();
  const bar = page.getByRole('region', { name: 'Open change' });
  await expect(bar).toContainText('still reads currency');
  await expect.poll(tables).toBeLessThan(all);
  await expect(page).toHaveURL(/only=change/);
  const turned = await page.evaluate(() =>
    window.lineage!.scene.view.tiles.flatMap((t) =>
      t.turned ? (t.turned.breaks ? 'broken' : 'changed') : [],
    ),
  );
  expect(new Set(turned)).toEqual(new Set(['broken', 'changed']));

  // What it reaches names the dashboards, apps and files at the end.
  await bar.getByLabel(/^Reaches/).hover();
  await expect(page.locator('.tip')).toContainText('Payments app');

  const first = await bar.locator('.which').innerText();
  await bar.getByRole('button', { name: 'Newer change' }).click();
  await expect(bar.locator('.which')).not.toHaveText(first);
  await page.keyboard.press('Escape');
  await expect(bar).toHaveCount(0);
  await expect.poll(tables).toBe(all);
});

test('a table names its last change, and a press shows all of that change', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=warehouse.silver.returns');
  const card = page.locator('.card');
  // what is older than the runs on show is with the rest that is told about it
  await expect(card.getByRole('button', { name: /#264/ })).toHaveCount(0);
  await card.locator('.about').click();
  await card.getByRole('button', { name: /#264/ }).click();
  await expect(page.getByRole('region', { name: 'Open change' })).toContainText('#264');
  await page.goBack();
  await expect(card).toContainText('slv_returns');
  await card.locator('.about').click();
  await card.getByRole('button', { name: /more changes/ }).click();
  await expect(card.locator('.when')).toHaveCount(5);
});

test('what failed names the change right before it, in the list, on the card and in its run', async ({
  page,
}) => {
  await page.goto('/#graph=made-up-130');
  await page.getByRole('button', { name: /Failed$/ }).click();
  const blamed = page.locator('.holds .before');
  const name = (await blamed.innerText()).trim();
  await page
    .locator('.holds .why', { has: page.locator('.before') })
    .getByRole('button')
    .first()
    .click();
  await expect(page.locator('.why .before')).toHaveText(name);
  await page.goBack();
  // the map is on its way back from the run
  await expect(async () => {
    const at = await page.evaluate(() => {
      const { view, boxes, camera } = window.lineage!.scene;
      const { x, y } = boxes[view.tiles.find((t) => t.status === 'failed' && t.problem?.changes)!.index];
      return { x: x * camera.zoom + camera.x, y: y * camera.zoom + camera.y };
    });
    await page.mouse.click(at.x, at.y);
    await expect(page.locator('.runs button:has(svg) .failed')).toHaveCount(1, { timeout: 1000 });
  }).toPass();
  await page.locator('.times .before').click();
  const bar = page.getByRole('region', { name: 'Open change' });
  await expect(bar).toContainText(name);
  await expect
    .poll(() => page.evaluate(() => window.lineage!.scene.view.tiles.some((t) => t.turned)))
    .toBe(true);
  await bar.getByRole('button', { name: 'First run with it, failed' }).click();
  await expect(page.getByRole('region', { name: 'Open run' })).toContainText(name);
});

test('the new tables of a pull request are on the map, count as nothing else and open nothing', async ({
  page,
}) => {
  await page.goto('/#graph=pplk8s&only=change:pull-310');
  await page.waitForFunction(() => window.lineage);
  const [x, y, count] = await page.evaluate(() => {
    const { view, boxes, camera } = window.lineage!.scene;
    const added = view.tiles.filter((t) => t.turned?.added);
    const box = boxes[added[0].index];
    return [(box.x + 9) * camera.zoom + camera.x, (box.y + 9) * camera.zoom + camera.y, added.length];
  });
  expect(count).toBeGreaterThan(9);
  await page.mouse.move(x, y);
  await expect(page.locator('.tip')).toContainText('New with #310');
  await page.mouse.click(x, y);
  await expect(page.locator('.card')).toHaveCount(0);
});

test('a link to a pull request that was merged since opens it, and one to an unknown one says so', async ({
  page,
}) => {
  await page.goto('/#graph=pplk8s&only=change:pull-264');
  await expect(page.getByRole('region', { name: 'Open change' })).toContainText('#264');
  await page.goto('/#graph=pplk8s&only=change:pull-99999');
  await expect(page.locator('.lost')).toBeVisible();
  await page.getByRole('button', { name: 'Close this message' }).click();
  await expect(page.locator('.lost')).toHaveCount(0);
  await expect(page).not.toHaveURL(/change/);
});

test('a table says which column a change takes away and who reads it', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=warehouse.gold.customer_lifetime');
  const goes = page.locator('.columns .goes');
  await goes.hover();
  await expect(page.locator('.tip')).toContainText('No known reader');
  await goes.click();
  const bar = page.getByRole('region', { name: 'Open change' });
  await expect(bar).toContainText('#470');
  await bar.getByLabel(/^Columns/).hover();
  await expect(page.locator('.tip')).toContainText('name goes away in gld_customer_lifetime');
});
