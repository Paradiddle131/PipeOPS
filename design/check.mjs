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
// Painted text is not in the page, so keep what the last frame of each canvas wrote, in window pixels. A frame starts by filling the whole canvas.
function listen() {
  addEventListener('click', (e) => { const el = e.target.closest('button'), r = el?.getBoundingClientRect(); window.pressed = el && { el, x: r.x, y: r.y } }, true)
  const pen = CanvasRenderingContext2D.prototype, { fillText, fillRect } = pen
  window.painted = new Map()
  pen.fillRect = function (x, y, w, h) {
    const m = this.getTransform()
    if (this.canvas.isConnected && w * m.a >= this.canvas.width && h * m.d >= this.canvas.height) window.painted.set(this.canvas, [])
    return fillRect.call(this, x, y, w, h)
  }
  pen.fillText = function (text, x, y) {
    if (this.canvas.isConnected) {
      const m = this.getTransform(), t = this.measureText(text), k = this.canvas.width / this.canvas.clientWidth, on = this.canvas.getBoundingClientRect()
      const at = (px, py) => m.transformPoint({ x: px, y: py }), a = at(x - t.actualBoundingBoxLeft, y - t.actualBoundingBoxAscent), b = at(x + t.actualBoundingBoxRight, y + t.actualBoundingBoxDescent)
      if (this.globalAlpha > 0.3) window.painted.get(this.canvas)?.push({ text, px: Number.parseFloat(this.font.match(/([\d.]+)px/)[1]) * m.a / k, left: a.x / k + on.left, top: a.y / k + on.top, right: b.x / k + on.left, bottom: b.y / k + on.top })
    }
    return fillText.call(this, text, x, y)
  }
}
const picture = (page) => page.evaluate((sel) => [...document.querySelectorAll(`${sel} canvas`)].map((c) => c.toDataURL()).join(), config.parts.canvas)
const cases = [...config.sizes, ...config.low].flatMap(([w, h]) => Object.keys(config.states).filter((state) => !config.low.some((size) => size[0] === w) || config.states[state].low).map((state) => ({ w, h, state })))

const server = config.serve ? await config.serve() : null
const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {})
const all = new Map()
const note = (f, c) => {
  const key = `${f.rule}|${f.where}`, at = `${c.w} ${c.state}`
  if (all.has(key)) all.get(key).at.push(at); else all.set(key, { ...f, at: [at] })
}

async function run(c) {
  const state = config.states[c.state]
  const context = await browser.newContext({ viewport: { width: c.w, height: c.h } })
  const page = await context.newPage(); page.setDefaultTimeout(8000)
  page.on('pageerror', (e) => note({ rule: 'page-error', where: 'page', why: e.message }, c))
  await page.addInitScript(listen)
  try {
    await page.goto(config.url + (state.path ?? ''))
    await config.ready(page)
    await page.evaluate(() => document.fonts.ready); await page.waitForTimeout(config.settle ?? 400)
    if (state.act) { await state.act(page); await page.waitForTimeout(config.settle ?? 400) }
    for (const [name, where] of await page.evaluate(() => document.getAnimations().filter((a) => a.effect.getTiming().iterations === Infinity).map((a) => [a.animationName ?? 'script', a.effect.target?.className?.baseVal ?? a.effect.target?.className]))) note({ rule: 'moves-on-its-own', where, why: `${name} never stops` }, c)
    // a slow machine may still be settling, so only a picture that goes on changing counts
    let still = await picture(page), moves = true
    for (let i = 0; i < 5 && moves; i++) {
      await page.waitForTimeout(300)
      const now = await picture(page)
      moves = now !== still
      still = now
    }
    if (moves) note({ rule: 'moves-on-its-own', where: 'canvas', why: 'the picture changes while nobody touches it' }, c)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    const options = { colors: Object.values(design.colors), families: [...new Set(Object.values(design.typography).map((t) => t.fontFamily))], minText: 11, maxRows: 100, parts: config.parts, graphFirst: state.opening ? 0.85 : 0, ...await page.evaluate(config.painted) }
    const words = config.avoid?.length ? `/\\b(${config.avoid.join('|')})\\b/i` : 'undefined'
    for (const f of await page.evaluate(`(${measure})({ ...${JSON.stringify(options)}, words: ${words} })`)) note(f, c)
    if (shots) await page.screenshot({ path: `${shots}/${c.w}-${c.state}.png` })
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
    for (const v of axe.violations) for (const n of v.nodes) note({ rule: `axe:${v.id}`, where: n.target.join(' '), why: v.help }, c)
    // Walk with Tab: every stop needs a visible ring, but a search box shows its caret and what is chosen.
    const met = new Set()
    for (let i = 0; i < 40; i++) {
      await page.keyboard.press('Tab')
      const f = await page.evaluate(() => {
        const e = document.activeElement; if (!e || e === document.body) return null
        const s = getComputedStyle(e); return { id: e.outerHTML.slice(0, 160), search: e.role === 'combobox', label: (e.getAttribute('aria-label') ?? e.textContent).trim().slice(0, 40), ring: s.outlineStyle !== 'none' && Number.parseFloat(s.outlineWidth) >= 2 }
      })
      if (!f || met.has(f.id)) break
      met.add(f.id)
      if (!f.ring && !f.search) note({ rule: 'focus-invisible', where: f.label, why: 'no visible ring when reached with Tab' }, c)
    }
  } catch (e) { note({ rule: 'state-not-reached', where: c.state, why: e.message.split('\n')[0] }, c) }
  await context.close()
}
const queue = [...cases]
await Promise.all(Array.from({ length: 4 }, async () => { while (queue.length) await run(queue.shift()) }))
await browser.close()
await server?.close()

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
