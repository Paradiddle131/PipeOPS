// Opens the app at every size and state in the config and applies the design rules, axe (WCAG 2.2 AA) and a Tab walk.
// node check.mjs [checks.config.mjs] [--json] [--shots dir]   Exits 1 when something is found.
import { AxeBuilder } from '@axe-core/playwright'
import { chromium } from '@playwright/test'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { parse } from 'yaml'
import { measure } from './rules.mjs'

const file = resolve(process.argv[2]?.endsWith('.mjs') ? process.argv[2] : 'checks.config.mjs')
const config = (await import(pathToFileURL(file))).default
const design = parse(readFileSync(resolve(dirname(file), config.design), 'utf8').split('---')[1])
const shots = process.argv.includes('--shots') && process.argv[process.argv.indexOf('--shots') + 1]
if (shots) mkdirSync(shots, { recursive: true })
const cases = config.sizes.flatMap(([w, h]) => Object.keys(config.states).map((state) => ({ w, h, state })))

const server = config.serve ? await config.serve() : null
const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {})
const all = new Map()
const note = (f, c) => {
  const key = `${f.rule}|${f.where}`, at = `${c.w} ${c.state}`
  if (all.has(key)) all.get(key).at.push(at); else all.set(key, { ...f, at: [at] })
}

// Controls that two `steady` states share must not move when the view changes.
const placed = new Map()
const places = (selector) => Object.fromEntries([...document.querySelectorAll(selector)].filter((e) => e.checkVisibility()).map((e) => {
  const r = e.getBoundingClientRect()
  return [(e.getAttribute('aria-label') ?? e.textContent).trim(), [r.x, r.y].map(Math.round)]
}))

async function run(c) {
  const state = config.states[c.state]
  const context = await browser.newContext({ viewport: { width: c.w, height: c.h }, reducedMotion: 'reduce' })
  const page = await context.newPage(); page.setDefaultTimeout(8000)
  page.on('pageerror', (e) => note({ rule: 'page-error', where: 'page', why: e.message }, c))
  try {
    await page.goto(config.url + (state.path ?? ''))
    await page.evaluate(() => document.fonts.ready); await page.waitForTimeout(config.settle ?? 400)
    if (state.act) { await state.act(page); await page.waitForTimeout(config.settle ?? 400) }
    const options = { colors: Object.values(design.colors), families: [...new Set(Object.values(design.typography).map((t) => t.fontFamily))], minText: 11, maxRows: 100, parts: config.parts, graphFirst: state.opening ? 0.85 : 0 }
    const words = config.avoid?.length ? `/\\b(${config.avoid.join('|')})\\b/i` : 'undefined'
    for (const f of await page.evaluate(`(${measure})({ ...${JSON.stringify(options)}, words: ${words} })`)) note(f, c)
    if (state.steady) placed.set(c, await page.evaluate(places, config.parts.control))
    if (shots) await page.screenshot({ path: `${shots}/${c.w}-${c.state}.png` })
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
    for (const v of axe.violations) for (const n of v.nodes) note({ rule: `axe:${v.id}`, where: n.target.join(' '), why: v.help }, c)
    // Walk with Tab: every stop needs a visible ring.
    const met = new Set()
    for (let i = 0; i < 40; i++) {
      await page.keyboard.press('Tab')
      const f = await page.evaluate(() => {
        const e = document.activeElement; if (!e || e === document.body) return null
        const s = getComputedStyle(e); return { id: e.outerHTML.slice(0, 160), label: (e.getAttribute('aria-label') ?? e.textContent).trim().slice(0, 40), ring: s.outlineStyle !== 'none' && Number.parseFloat(s.outlineWidth) >= 2 }
      })
      if (!f || met.has(f.id)) break
      met.add(f.id)
      if (!f.ring) note({ rule: 'focus-invisible', where: f.label, why: 'no visible ring when reached with Tab' }, c)
    }
  } catch (e) { note({ rule: 'state-not-reached', where: c.state, why: e.message.split('\n')[0] }, c) }
  await context.close()
}
const queue = [...cases]
await Promise.all(Array.from({ length: 4 }, async () => { while (queue.length) await run(queue.shift()) }))
await browser.close()
await server?.close()

for (const [w] of config.sizes) {
  const first = {}
  for (const [c, now] of [...placed].filter(([c]) => c.w === w)) for (const [label, at] of Object.entries(now)) {
    const was = first[label] ??= at
    if (Math.hypot(at[0] - was[0], at[1] - was[1]) > 1) note({ rule: 'control-moves', where: label, why: `at ${at} here and at ${was} in another view` }, c)
  }
}

const found = [...all.values()]
if (process.argv.includes('--json')) writeFileSync(1, JSON.stringify(found))
else {
  for (const [rule, fs] of Map.groupBy(found, (f) => f.rule)) {
    console.log(`${rule} (${fs.length})`)
    for (const f of fs.slice(0, 4)) console.log(`  ${f.where}\n    ${f.why} [${f.at[0]}${f.at.length > 1 ? `, +${f.at.length - 1}` : ''}]`)
    if (fs.length > 4) console.log(`  and ${fs.length - 4} more`)
  }
  console.log(found.length ? `${found.length} design problems in ${cases.length} page states` : `Clean in ${cases.length} page states`)
}
process.exit(found.length ? 1 : 0)
