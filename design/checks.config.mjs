// What to open and what each selector means. Add every new view or state here: a state that isn't listed isn't checked.
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const port = 4174
const web = new URL('../web/', import.meta.url)
/** Where a painted tile is on screen, in the lower half when there are two. */
const spot = (page, status) => page.evaluate((status) => {
  const [stage, { view, boxes, camera }] = [...window.lineage.panes].at(-1), rect = stage.getBoundingClientRect()
  const { x, y } = boxes[view.tiles.find((t) => t.status === status && !t.more).index]
  return [x * camera.zoom + camera.x + rect.left, y * camera.zoom + camera.y + rect.top]
}, status)

/** Opens the first failed table by its address, because on a small screen it can be out of view. */
const openFailed = async (page, rest = '') => {
  await page.evaluate((rest) => {
    const { view } = window.lineage.scene
    location.hash = `graph=made-up-700&table=${encodeURIComponent(view.tiles.find((t) => t.status === 'failed' && !t.more).key)}${rest}`
  }, rest)
  await page.locator('.card').waitFor()
}

/** As if PipeOPS ran behind the page with a warehouse. Any question gets the last days. */
const withWarehouse = async (page) => {
  const hits = [21, 20, 19, 18, 17, 16, 15, 14].map((d) => ({ hit: `${d}`, table: 'warehouse.exposed.net_sales_daily', column: 'net_revenue_eur', row: { order_date: `2026-12-${d}` } }))
  await page.route('**/graphs/index.json', async (r) => r.fulfill({ json: (await (await r.fetch()).json()).map((g) => ({ ...g, ask: true })) }))
  await page.route('**/ask', (r) => r.fulfill({ json: { hits, more: true, silent: 0 } }))
  await page.reload()
  await page.waitForFunction(() => window.lineage)
}

/** As if a report were the person who read most personal columns, and with that card open. */
const openReader = async (page) => {
  const node = await page.evaluate(() => window.lineage.scene.view.tiles.find((t) => t.stage === 'output' && !t.more).key)
  await page.route('**/made-up-700/access.json', async (r) => {
    const access = await (await r.fetch()).json()
    const { who } = access.reads.find((read) => read.personal && read.exported) ?? access.reads.find((read) => read.personal)
    await r.fulfill({ json: { ...access, reads: access.reads.map((read) => (read.who === who ? { ...read, node } : read)) } })
  })
  await page.evaluate((hash) => { location.hash = hash }, `graph=made-up-700&table=${encodeURIComponent(node)}`)
  await page.reload()
}

/** Two tests of one table that did not hold, one of them only warning, and the rows they refuse. */
const withRefused = async (page) => {
  await page.route('**/graphs/pplk8s.json', async (r) => {
    const file = await (await r.fetch()).json(), { columns } = file.nodes.find((n) => n.id === 'warehouse.silver.bookings')
    const say = (name, test) => { const c = columns.find((c) => c.name === name); c.tests = [...(c.tests ?? []).filter((t) => t.is !== test.is), test] }
    say('campaign_id', { is: 'not_null', state: 'warn', test: 'not_null_slv_bookings_campaign_id' })
    say('lead_id', { is: 'relationships', state: 'fail', test: 'lead_id_is_known' })
    await r.fulfill({ json: file })
  })
  await withWarehouse(page)
  const rows = [1, 2, 3, 4].map((n) => ({ hit: `${n}`, table: 'warehouse.silver.bookings', column: 'lead_id', row: { booking_id: `B-20261219-000${n}` }, beside: { lead_id: `L-20261219-000${n}` }, times: n }))
  await page.route('**/ask', (r) => r.fulfill({ json: { rows, all: 1300, most: 100 } }))
}

/** The newest run in which something failed. */
const failedRun = async (page, time = '') => {
  const id = await page.evaluate(async () => (await (await fetch('graphs/made-up-700/traces.json')).json()).traces.find((t) => t.status === 'failed').id)
  await page.evaluate((hash) => { location.hash = hash }, `graph=made-up-700&run=${id}${time}`)
  await page.waitForFunction((kind) => [...window.lineage.panes.values()].some((s) => s.run && s.view.kind === kind), time ? 'time' : 'lanes')
}

export default {
  design: '../DESIGN.md',
  url: `http://localhost:${port}/`,
  async serve() {
    const { preview } = await import(createRequire(web).resolve('vite'))
    return preview({ root: fileURLToPath(web), preview: { port, strictPort: true } })
  },
  ready: (page) => page.waitForFunction(() => window.lineage),
  painted() {
    const panes = [...window.lineage.panes]
    const scene = panes.flatMap(([stage, { view, boxes, camera, selected, lit, hits }]) => {
      const rect = stage.getBoundingClientRect()
      return boxes.map((b, i) => {
        const x = b.x * camera.zoom + camera.x + rect.left, y = b.y * camera.zoom + camera.y + rect.top, wide = (b.width * camera.zoom) / 2, high = (b.height * camera.zoom) / 2
        return { name: view.tiles[i].name, chosen: i === selected, lit: !!lit?.has(i), picked: !!hits?.has(i), left: x - wide, right: x + wide, top: y - high, bottom: y + high }
      // a run along time scrolls away under the map above it
      }).filter((t) => t.chosen || (t.bottom > rect.top && t.top < rect.bottom))
    })
    // the map goes away under the names at the top
    const shade = document.querySelector('.shade')
    const edge = shade?.style.opacity === '1' ? shade.getBoundingClientRect().bottom : 0
    const names = [...document.querySelectorAll('.stage canvas')].flatMap((c) => window.painted.get(c) ?? [])
    return { scene, dimmed: panes.some(([, { hits }]) => hits), painted: names.map((t) => ({ ...t, top: Math.max(t.top, edge) })) }
  },
  settle: 700,
  sizes: [[390, 780], [768, 1024], [1440, 860], [2560, 1300]],
  // A phone on its side and a small laptop, for the states that ask for them.
  low: [[780, 390], [1280, 720]],
  avoid: ['Error', 'Errored', 'Skipped', 'Outdated'],
  parts: { canvas: '.stage', primary: '.main', control: '.top .pill', titles: '.lanes button, .pages button, .stages button', floats: '.tip, [role=dialog]', panels: '.card, .strip', filter: '.health [aria-pressed=true]' },
  states: {
    small: { path: '#graph=corner-shop', opening: true },
    real: { low: true, path: '#graph=pplk8s', opening: true },
    colleague: { path: '#graph=pplk8s-colleague', opening: true },
    large: { low: true, path: '#graph=made-up-700', opening: true },
    'stage-opened': { path: '#graph=made-up-700', act: (page) => page.getByRole('button', { name: 'Silver', exact: true }).click() },
    everything: { path: '#graph=made-up-700', act: async (page) => { if (await page.getByRole('button', { name: 'Fit everything' }).count()) await page.getByRole('button', { name: 'Fit everything' }).click() } },
    'everything-failed': { path: '#graph=pplk8s', act: async (page) => { if (await page.getByRole('button', { name: 'Fit everything' }).count()) await page.getByRole('button', { name: 'Fit everything' }).click(); await page.waitForTimeout(500); await page.locator('.health button').first().click() } },
    'next-domain': { path: '#graph=pplk8s', act: async (page) => { if (await page.locator('.pages').count()) await page.locator('.pages button:has(+ [aria-current]), .pages [aria-current] + button').first().click() } },
    metrics: { path: `#graph=pplk8s&table=${encodeURIComponent('consumer:metrics_agent')}`, act: async (page) => { if (await page.locator('.pull').count()) await page.locator('.pull').click(); await page.locator('.parts button').first().click(); await page.locator('.defined').waitFor() } },
    answers: { path: `#graph=pplk8s&table=${encodeURIComponent('consumer:metrics_agent')}`, act: async (page) => { if (await page.locator('.pull').count()) await page.locator('.pull').click(); await page.locator('.answers button').click() } },
    'layers-folded': { low: true, path: '#graph=made-up-700&fold=raw,intermediate' },
    'layer-wider': { path: '#graph=pplk8s', act: async (page) => { const edge = page.getByRole('separator', { name: 'Width of Bronze' }); if (await edge.count()) await edge.press('ArrowRight') } },
    domain: { path: '#graph=made-up-700&only=domain:Sales', opening: true },
    'tile-hover': { path: '#graph=made-up-700', act: async (page) => page.mouse.move(...await spot(page, 'failed')) },
    'chip-hover': { path: '#graph=made-up-700', act: (page) => page.getByRole('button', { name: /Failed$/ }).hover() },
    chosen: { low: true, path: '#graph=made-up-700', act: (page) => openFailed(page) },
    'filter-follow': { path: '#graph=made-up-700', act: async (page) => { await page.locator('.health .failed').click(); await openFailed(page, '&follow=1') } },
    'filter-switch': { path: '#graph=made-up-700', act: async (page) => { await page.locator('.health .failed').click(); await page.locator('select').selectOption('corner-shop') } },
    follow: { low: true, path: '#graph=made-up-700', act: (page) => openFailed(page, '&follow=1') },
    way: { low: true, path: '#graph=made-up-700&follow=people.output.employees&to=finance.source.invoices' },
    'way-from-card': { low: true, path: '#graph=pplk8s&follow=exposure.pplk8s.finance_dashboard&before=6&table=warehouse.silver.orders' },
    'way-found': { path: '#graph=made-up-700&follow=people.output.employees', act: async (page) => { await page.keyboard.press('/'); await page.getByRole('combobox').fill('stripe') } },
    find: { path: '#graph=made-up-700', act: async (page) => { await page.keyboard.press('/'); await page.getByRole('combobox').fill('orders') } },
    'find-by': { path: '#graph=made-up-700', act: async (page) => { await page.getByRole('button', { name: 'This view' }).click(); await page.getByRole('button', { name: 'Owner' }).click() } },
    arrange: { path: '#graph=made-up-700', act: async (page) => { await page.getByRole('button', { name: 'This view' }).click(); await page.getByRole('button', { name: /^First/ }).click() } },
    'details-on': { low: true, path: '#graph=pplk8s&show=reasons,waiting,warnings,runs' },
    'details-followed': { path: '#graph=made-up-700&show=reasons,waiting,warnings,runs', act: (page) => openFailed(page, '&follow=1&show=reasons,waiting,warnings,runs') },
    settings: { path: '#graph=made-up-700', act: (page) => page.getByRole('button', { name: 'Settings' }).click() },
    several: { path: '#graph=made-up-700&only=domain:Sales&only=domain:Finance&only=domain:Supply', act: (page) => page.locator('.rule button').first().click() },
    unused: { path: '#graph=made-up-700&only=known:nobody+uses+it' },
    'most-built': { path: '#graph=pplk8s&sort=build' },
    'by-owner': { path: '#graph=made-up-700&by=owner&sort=slow' },
    'by-layer': { path: '#graph=made-up-700&by=none&sort=large' },
    'keep-view': { path: '#graph=made-up-700&only=owner:Sales+team', act: async (page) => { await page.getByRole('button', { name: 'This view' }).click(); await page.getByRole('button', { name: 'Save', exact: true }).click() } },
    'closed-to': { path: '#graph=made-up-130&only=-closed:internal' },
    'shows-more': { low: true, path: '#graph=made-up-130&only=known:shows+more+than+its+label', act: async (page) => { await page.evaluate(() => { location.hash += '&table=' + encodeURIComponent(window.lineage.scene.view.tiles[0].key) }); await page.locator('.card').waitFor() } },
    'personal-data': { low: true, path: '#graph=made-up-700&only=known:personal+data' },
    'saw-hover': { path: '#graph=made-up-700&only=known:personal+data', act: (page) => page.locator('.crowd .did').first().hover() },
    'open-to-more': { path: '#graph=made-up-130&only=known:open+to+more+than+its+label' },
    'saw-personal': { low: true, path: '#graph=made-up-700', act: async (page) => { await openReader(page); await page.locator('.card').waitFor(); const pull = page.locator('.card .pull'); if (await pull.count()) await pull.click(); await page.locator('.saw-list').waitFor() } },
    'lost-link': { path: '#graph=corner-shop&table=~gone' },
    silent: { low: true, path: '#graph=corner-shop', act: async (page) => {
      const [at, heard] = [new Date().toISOString(), '2026-01-02T03:04:00Z']
      await page.route('**/graphs/index.json', (r) => r.fulfill({ json: [{ id: 'corner-shop', name: 'Corner shop', live: true }] }))
      await page.route('**/live.json', (r) => r.fulfill({ json: { at, until: heard, every: 5, files: {}, sources: [{ name: 'Airflow', heard, problem: 'Airflow does not answer' }] } }))
      await page.reload()
      await page.getByRole('button', { name: /^Airflow silent/ }).click()
    } },
    'signed-in': { low: true, path: '#graph=corner-shop', act: async (page) => {
      await page.route('**/graphs/index.json', (r) => r.fulfill({ json: [{ id: 'corner-shop', name: 'Corner shop', live: true, reader: 'ada@shop.example', sign_out: '/oauth2/sign_out' }] }))
      let calls = 0
      const at = new Date().toISOString()
      await page.route('**/live.json', (r) => (calls++ ? r.fulfill({ status: 401 }) : r.fulfill({ json: { at, until: at, every: 5, files: {}, sources: [] } })))
      await page.reload()
      await page.getByRole('button', { name: 'Signed out' }).waitFor()
      await page.getByRole('button', { name: 'Settings' }).click()
    } },
    narrowed: { path: '#graph=made-up-700&only=owner:Sales+team&only=-stage:raw' },
    runs: { path: '#graph=made-up-700&runs=1' },
    'runs-open': { path: '#graph=pplk8s&runs=1', act: (page) => page.locator('.unfold').nth(1).click() },
    'run-on-map': { path: '#graph=made-up-700', act: (page) => failedRun(page) },
    'run-chosen': { low: true, path: '#graph=made-up-700', act: async (page) => {
      await failedRun(page)
      await page.evaluate(() => { location.hash += '&table=' + encodeURIComponent(window.lineage.scene.view.tiles.find((t) => /quotes_joined$/.test(t.name) && !t.more).key) })
      await page.locator('.card').waitFor()
    } },
    'run-along-time': { path: '#graph=made-up-700', act: (page) => failedRun(page, '&time=1') },
    'run-real': { path: '#graph=pplk8s&runs=1', act: (page) => page.locator('.run').nth(5).click() },
    cause: { path: '#graph=pplk8s&runs=1', act: async (page) => { await page.locator('.run.failed').first().click(); await page.waitForTimeout(300); await page.locator('.why button').first().click() } },
    'dashboard-page': { low: true, path: '#graph=pplk8s&table=dashboard:superset:1', act: async (page) => { if (await page.locator('.pull').count()) await page.locator('.pull').click(); await page.getByRole('button', { name: 'Returned value' }).click() } },
    'data-card': { low: true, path: '#graph=pplk8s&table=warehouse.exposed.net_sales_daily' },
    'card-with-more': { path: '#graph=pplk8s&table=warehouse.silver.orders', act: async (page) => { if (await page.locator('.pull').count()) return page.locator('.pull').click(); for (let i = 0; i < 4; i++) await page.locator('.edge').press('ArrowLeft') } },
    'data-behind': { path: '#graph=pplk8s&run=of:warehouse.exposed.net_sales_daily&both=1' },
    spent: { path: '#graph=pplk8s&runs=1', act: async (page) => { await page.getByRole('button', { name: /^marketing_elt, / }).first().click(); await page.waitForTimeout(500); await page.locator('.strip .which').hover() } },
    late: { path: '#graph=made-up-130', act: (page) => page.locator('.health .stale').click() },
    waiting: { path: '#graph=pplk8s', act: (page) => page.getByRole('button', { name: 'pipeline failed' }).click() },
    'late-card': { low: true, path: '#graph=made-up-130&table=supply.output.suppliers' },
    'days-missing': { low: true, path: '#graph=pplk8s&table=warehouse.ds_source.partner_returns' },
    'rows-unusual': { low: true, path: '#graph=made-up-130', act: async (page) => { await page.getByRole('button', { name: 'to look at' }).click(); await page.getByRole('button', { name: 'Next table to look at' }).click(); await page.waitForTimeout(300) } },
    'tests-warn': { low: true, path: '#graph=pplk8s&table=warehouse.silver.bookings' },
    'built-on-missing-days': { low: true, path: '#graph=pplk8s&table=exposure.pplk8s.finance_dashboard' },
    'chart-that-waits': { path: '#graph=made-up-130&table=sales.output.refunds' },
    'chart-of-missing-days': { path: '#graph=pplk8s&table=dashboard:superset:1' },
    'rows-in-a-run': { path: '#graph=pplk8s&run=a0553d2645e8479ecafe6e3cf11724b9&table=warehouse.silver.orders' },
    'days-in-runs': { path: '#graph=pplk8s&table=warehouse.ds_source.partner_returns', act: async (page) => { await page.locator('.gap-days').click(); await page.waitForTimeout(300); await page.locator('.hole').first().hover() } },
    'run-again': { path: '#graph=made-up-130', act: async (page) => { await page.locator('.health .failed').click(); await page.locator('.holds').getByRole('button', { name: 'Run again' }).first().click(); await page.waitForTimeout(500); await page.locator('.redo').last().hover() } },
    'run-again-days': { path: '#graph=pplk8s&again=gap:returns_file_arrival' },
    change: { low: true, path: '#graph=made-up-130', act: (page) => page.evaluate(() => document.querySelector('.waiting').click()) },
    'change-blamed': { path: '#graph=made-up-130', act: (page) => page.locator('.health .failed').click() },
    log: { low: true, path: '#graph=made-up-130', act: async (page) => { await page.locator('.health .failed').click(); await page.locator('.holds .broken button').first().click(); if (await page.locator('.pull').count()) await page.locator('.pull').click(); await page.locator('.log').waitFor() } },
    'column-goes': { low: true, path: '#graph=pplk8s&table=warehouse.gold.customer_lifetime', act: async (page) => { if (await page.locator('.pull').count()) await page.locator('.pull').click(); await page.locator('.goes').hover(); await page.waitForTimeout(500) } },
    joins: { low: true, path: '#graph=pplk8s&table=warehouse.silver.campaigns', act: async (page) => { await page.locator('.about').click(); await page.evaluate(() => { window.pressed = null }); await page.locator('.joins').scrollIntoViewIfNeeded(); if (page.viewportSize().height > 500) await page.locator('.joins li button').first().hover(); await page.waitForTimeout(500) } },
    'look-up': { low: true, path: '#graph=pplk8s&table=warehouse.silver.orders', act: async (page) => { await page.locator('.about').click(); if (page.viewportSize().height > 500) await page.locator('.sheet li button').nth(1).hover(); await page.waitForTimeout(500) } },
    'search-described': { path: '#graph=pplk8s', act: async (page) => { await page.keyboard.press('/'); await page.getByRole('combobox').fill('cancelled'); await page.waitForTimeout(300) } },
    'columns-turn': { path: '#graph=made-up-130&only=change:pull-216' },
    'change-real': { path: '#graph=pplk8s&only=change:pull-310' },
    'run-going': { path: '#graph=made-up-130&table=supply.output.suppliers', act: async (page) => { await page.locator('.card .due').click(); await page.waitForTimeout(500) } },
    'nobody-would-notice': { low: true, path: '#graph=pplk8s&table=warehouse.ds_source.synthetic_ad_spend' },
    column: { path: '#graph=pplk8s&column=warehouse.gold.daily_sales|revenue_eur' },
    'column-mixed': { path: '#graph=pplk8s&column=warehouse.ds_source.synthetic_applications|stage_ts' },
    number: { path: '#graph=pplk8s&value=eaf065a98c924341' },
    'number-found': { low: true, path: '#graph=pplk8s', act: async (page) => { await withWarehouse(page); await page.keyboard.press('/'); await page.getByRole('combobox').fill('10,599.03'); await page.locator('.finder .none').waitFor() } },
    'number-rows': { path: '#graph=pplk8s&value=eaf065a98c924341', act: async (page) => { await withWarehouse(page); await page.locator('button.which').click() } },
    'number-in-card': { low: true, path: '#graph=pplk8s&table=exposure.pplk8s.finance_dashboard', act: withWarehouse },
    'refused-rows': { path: '#graph=pplk8s&table=warehouse.silver.bookings', act: async (page) => { await withRefused(page); await page.locator('.warned .unfold').first().waitFor(); for (const line of await page.locator('.warned .unfold').all()) await line.click(); await page.locator('.refused button').first().waitFor() } },
    'number-beside': { low: true, path: '#graph=pplk8s&value=8de08872ab294e00', act: withWarehouse },
    'number-late': { path: '#graph=pplk8s&value=eaf065a98c924341', act: (page) => page.locator('.why button').click() },
    'run-both-ways': { path: '#graph=made-up-700', act: (page) => failedRun(page, '&both=1') },
    'both-then-time': { path: '#graph=made-up-700', act: async (page) => { await failedRun(page, '&both=1'); await page.waitForTimeout(500); await page.getByRole('button', { name: 'Time', exact: true }).click() } },
    'both-hover': { path: '#graph=made-up-700', act: async (page) => { await failedRun(page, '&both=1'); await page.waitForTimeout(500); await page.mouse.move(...await spot(page, 'failed')) } },
    'bar-hover': { path: '#graph=made-up-700', act: async (page) => { await failedRun(page, '&time=1'); await page.waitForTimeout(500); await page.mouse.move(...await spot(page, 'failed')) } },
    'bar-chosen': { path: '#graph=made-up-700', act: async (page) => { await failedRun(page, '&time=1'); await page.waitForTimeout(500); await page.mouse.click(...await spot(page, 'failed')) } },
  },
}
