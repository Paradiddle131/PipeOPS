import { expect, test } from './test.ts';

const numbers = () =>
  Object.fromEntries(window.lineage!.scene.view.tiles.map((t) => [t.name, t.nth ?? 'none']));

test('a failure says what to run again and in which order, and a step is copied with one press', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.goto('/#graph=made-up-130');
  await page.getByRole('button', { name: /Failed$/ }).click();
  await page.locator('.holds').getByRole('button', { name: 'Run again' }).first().click();
  const steps = page.getByRole('region', { name: 'What to run again' });
  await expect(steps).toContainText('Fix that first');
  await expect(page).toHaveURL(/again=problem/);
  // the map keeps only what is written again, each table with the number of its step
  const shown = await page.evaluate(numbers);
  expect(new Set(Object.values(shown))).toEqual(new Set(['1', '2']));

  const second = steps.getByRole('listitem').nth(1).getByRole('button');
  await second.hover();
  await expect(page.getByText('Once step 1 is done')).toBeVisible();
  await second.click();
  await expect(second).toContainText('Copied');
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(
    /^airflow tasks clear \w+ --start/,
  );

  await page.keyboard.press('Escape');
  await expect(steps).toHaveCount(0);
});

test('missing days are filled in one step, before what was built without them', async ({ page }) => {
  await page.goto('/#graph=pplk8s&table=warehouse.ds_source.partner_returns');
  await page.locator('.card').getByRole('button', { name: 'Run again' }).click();
  const steps = page.getByRole('region', { name: 'What to run again' });
  await expect(steps).toContainText('returns_file_arrival left out');
  await expect(steps.getByRole('listitem')).toHaveCount(4);
  await expect(steps).toContainText('21–24, 26–29 Nov');
  await page.reload();
  await expect(steps.getByRole('listitem')).toHaveCount(4);
  await page.goBack();
  await expect(page.locator('.card')).toContainText('partner_returns');
});

test('a plan that is not there any more says so', async ({ page }) => {
  await page.goto('/#graph=made-up-130&again=problem:gone');
  await expect(page.getByText('not on this map')).toBeVisible();
});

test('a raw table that nobody named a loader for offers the setting, with all the task fills', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  const raw = ['platform_small.raw.orders', 'platform_small.raw.products'];
  await page.route('**/graphs/corner-shop.json', async (r) => {
    const file = await (await r.fetch()).json();
    for (const node of file.nodes)
      if (raw.includes(node.id)) node.loader = { task: 'shop.load', why: 'order' };
    await r.fulfill({ json: file });
  });
  await page.goto(`/#graph=corner-shop&table=${raw[0]}`);
  const offer = page.locator('.card').getByRole('button', { name: 'Name its loader' });
  await offer.hover();
  await expect(page.getByText('Probably loaded by shop.load')).toBeVisible();
  await offer.click();
  await expect(page.locator('.card')).toContainText('Copied for pipeops.yml');
  const line = await page.evaluate(() => navigator.clipboard.readText());
  expect(line).toMatch(/^ {2}- \{task: "shop\.load", writes: \[.+\]\}$/);
  for (const table of raw) expect(line).toContain(table);
});
