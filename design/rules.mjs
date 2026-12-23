// The design rules a machine can judge, measured on the rendered page. Runs inside the browser.
// Each finding: { rule, where, why }. `parts` says which selector is the canvas, a control, and so on.
// `colors` are CSS colours; names starting with -- are read from the page.
export function measure({ colors, families, minText, maxRows, words, parts, graphFirst, scene, painted, dimmed }) {
  const found = []
  const add = (rule, el, why) => found.push({ rule, where: name(el), why })
  const name = (el) => {
    const slot = el.closest('[data-slot]')
    const text = (el.getAttribute('aria-label') ?? el.textContent ?? '').trim().slice(0, 40)
    return `${slot ? `${slot.dataset.slot} > ` : ''}${el.tagName.toLowerCase()} "${text}"`
  }
  const seen = (el) => el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) && !srOnly(el)
  const srOnly = (el) => { const r = el.getBoundingClientRect(); return r.width <= 1 || r.height <= 1 }
  const all = [...document.body.querySelectorAll('*')].filter(seen)
  const ownText = (el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim())
  const texts = all.filter(ownText)
  const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })
  const rgba = (c) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1); return [...ctx.getImageData(0, 0, 1, 1).data] }
  const probe = document.body.appendChild(document.createElement('i'))
  const resolve = (c) => { if (!c.startsWith('--')) return c; probe.style.color = `var(${c})`; return getComputedStyle(probe).color }
  const palette = new Set(colors.map((c) => rgba(resolve(c)).join()))
  probe.remove()

  // Page and text fit
  const page = document.documentElement
  if (page.scrollWidth > page.clientWidth) add('page-scrolls-sideways', page, `content is ${page.scrollWidth}px wide in a ${page.clientWidth}px window`)
  for (const el of texts) {
    const s = getComputedStyle(el)
    const zoom = el.offsetWidth ? el.getBoundingClientRect().width / el.offsetWidth : 1, scale = Math.abs(zoom - 1) < 0.02 ? 1 : zoom
    const px = Number.parseFloat(s.fontSize) * scale
    if (px < minText - 0.05) add('text-too-small', el, `${px.toFixed(1)}px on screen, the floor is ${minText}px`)
    const cut = el.scrollWidth > el.clientWidth + 1 && s.overflowX !== 'visible' && el.clientWidth > 0
    if (cut && !el.closest('[title], [aria-expanded="false"]')) add('cut-text-has-no-full-version', el, 'truncated text needs a title, or a press that unfolds it')
    // A caption placed outside its tile on purpose is its own box; one that clips is the cut-text rule's job.
    let box = el.closest(`button, li, aside, ${parts.floats}`)
    for (let up = el.parentElement; up && up !== box; up = up.parentElement) { const u = getComputedStyle(up); if (u.overflowX !== 'visible') { box = null; break } if (u.position === 'absolute') { box = up; break } }
    if (box && s.position !== 'absolute') {
      const range = document.createRange(); range.selectNodeContents(el)
      const t = s.overflowX === 'visible' ? range.getBoundingClientRect() : el.getBoundingClientRect(); const b = box.getBoundingClientRect()
      if (t.right > b.right + 1.5 || t.left < b.left - 1.5 || (t.bottom > b.bottom + 1.5 && getComputedStyle(box).overflowY === 'visible')) add('text-escapes-its-box', el, `runs ${Math.round(Math.max(t.right - b.right, b.left - t.left, t.bottom - b.bottom))}px outside`)
    }
    if (words?.test(el.textContent) && !el.closest('[title], pre')) add('word-not-in-vocabulary', el, `"${el.textContent.match(words)[0]}" has a fixed name in DESIGN.md, use that`)
  }

  // Tokens as rendered, whichever way the value got there
  for (const el of all) {
    const s = getComputedStyle(el)
    const used = [['background', s.backgroundColor]]
    if (ownText(el)) used.push(['text', s.color])
    if (Number.parseFloat(s.borderTopWidth) + Number.parseFloat(s.borderBottomWidth) + Number.parseFloat(s.borderLeftWidth) > 0) used.push(['border', s.borderTopColor], ['border', s.borderLeftColor])
    if (el instanceof SVGGeometryElement) used.push(['stroke', s.stroke], ['fill', s.fill])
    for (const [part, c] of used) {
      if (!c || c === 'none' || c.startsWith('url')) continue
      const v = rgba(c); if (v[3] === 0) continue
      if (![...palette].some((p) => p.split(',').slice(0, 3).every((x, i) => Math.abs(x - v[i]) <= (v[3] < 255 ? 3 : 0)))) add('colour-not-in-design', el, `${part} ${c}`)
    }
    if (s.backgroundImage.includes('gradient')) add('gradient', el, 'flat fills only')
    if (ownText(el) && !families.some((f) => s.fontFamily.includes(f))) add('font-not-in-design', el, s.fontFamily)
    if (s.boxShadow !== 'none' && !s.boxShadow.includes('inset') && !el.closest(parts.floats)) add('shadow-on-flat-surface', el, 'shadows are for things that float')
  }

  // Controls
  const focusable = 'a[href],button,input,select,textarea,[tabindex]:not([tabindex="-1"]),[role=button]'
  for (const el of all.filter((e) => e.matches(focusable))) {
    const r = el.getBoundingClientRect()
    if (Math.min(r.width, r.height) < 23.5) add('target-too-small', el, `${Math.round(r.width)}x${Math.round(r.height)}px, at least 24x24`)
  }
  const { el: pressed, x: wasX, y: wasY } = window.pressed ?? {}
  if (innerWidth >= (innerHeight >= innerWidth ? 1100 : innerHeight < 600 ? 600 : 760) && pressed?.isConnected && seen(pressed)) { // on a phone and an upright tablet a sheet grows up from the bottom, and its handle with it
    const r = pressed.getBoundingClientRect()
    if (Math.hypot(r.x - wasX, r.y - wasY) > 8) add('pressed-control-moved', pressed, `jumped ${Math.round(r.x - wasX)}px across and ${Math.round(r.y - wasY)}px down when pressed`)
  }
  for (const el of all) {
    if (getComputedStyle(el).cursor === 'pointer' && !el.closest(focusable) && !el.querySelector(':scope > input') && getComputedStyle(el.parentElement).cursor !== 'pointer') add('click-without-keyboard', el, 'looks clickable but cannot be reached with Tab')
  }
  for (const region of [document.querySelector('header'), ...document.querySelectorAll('aside, main > div, [role=dialog]')].filter(Boolean)) {
    const n = [...region.querySelectorAll(parts.primary ?? 'none')].filter(seen).length
    if (n > 1) add('more-than-one-primary', region, `${n} primary buttons compete here`)
  }
  const bar = document.querySelector('header')
  const loose = bar && parts.control ? [...bar.querySelectorAll(parts.control)].filter(seen).length : 0
  if (loose > 6) add('crowded-bar', bar, `${loose} controls side by side, move the rest into a menu (limit 6)`)

  for (const el of document.querySelectorAll('tbody, ul, ol')) if (el.children.length > maxRows) add('list-without-limit', el, `${el.children.length} rows in one go, page or fold after ${maxRows}`)

  // What is painted. `scene` lists the tiles and `painted` the text of the last frame, both in window pixels.
  const paintedName = (t) => `painted "${t.text}"`
  const over = (a, b, by) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > by && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > by
  const inWindow = (b) => b.right > 0 && b.bottom > 0 && b.left < innerWidth && b.top < innerHeight
  const tiles = scene.filter(inWindow), names = painted.filter(inWindow)
  for (const t of names) if (t.px < minText - 0.05) found.push({ rule: 'text-too-small', where: paintedName(t), why: `${t.px.toFixed(1)}px on screen, the floor is ${minText}px` })
  // a large map runs on past the edge of the window, so a name may be cut off where its tile is
  const holds = (tile, t) => t.left > tile.left - 2 && t.right < tile.right + 2 && t.top > tile.top - 6 && t.bottom < tile.bottom + 6
  for (const t of names) if ((t.left < 0 || t.right > innerWidth) && !tiles.some((tile) => holds(tile, t))) found.push({ rule: 'name-off-the-edge', where: paintedName(t), why: 'cut off by the side of the window' })
  for (const el of document.querySelectorAll(parts.titles)) if (seen(el) && getComputedStyle(el).backgroundColor === 'rgba(0, 0, 0, 0)') for (const t of names) if (over(t, el.getBoundingClientRect(), 3)) found.push({ rule: 'names-overlap', where: paintedName(t), why: `runs into the title ${name(el)}` })
  tiles.forEach((a, i) => { for (const b of tiles.slice(i + 1)) if (over(a, b, 1)) found.push({ rule: 'tiles-overlap', where: `tile "${a.name}"`, why: `covers "${b.name}"` }) })
  names.forEach((a, i) => { for (const b of names.slice(i + 1)) if (over(a, b, 2)) found.push({ rule: 'names-overlap', where: paintedName(a), why: `runs into "${b.text}"` }) })
  const main = document.querySelector('main')
  if (main && !tiles.length && main.innerText.trim().length < 20) add('empty-state-missing', main, 'say what is missing and what to do next')

  for (const c of document.querySelectorAll(`${parts.canvas} canvas`)) if (c.clientHeight && Math.abs(c.width / c.clientWidth - c.height / c.clientHeight) > 0.02) add('picture-stretched', c, `${c.width}x${c.height} pixels shown at ${c.clientWidth}x${c.clientHeight}, so presses land elsewhere`)
  if (dimmed && ![...document.querySelectorAll(parts.filter)].some(seen)) add('dimmed-without-reason', document.querySelector(parts.canvas), 'a filter dims tiles and no pressed control says so')
  const panels = [...document.querySelectorAll(parts.panels)].filter(seen)
  panels.forEach((a, i) => { for (const b of panels.slice(i + 1)) if (over(a.getBoundingClientRect(), b.getBoundingClientRect(), 4)) add('panels-overlap', a, `lies under or over ${name(b)}`) })
  // A title only hides a tile once it has a plate behind it.
  const plates = [...document.querySelectorAll(parts.titles)].filter((el) => seen(el) && rgba(getComputedStyle(el).backgroundColor)[3] > 128)
  // Below 1000px a whole path never fits, so there only the chosen table has to stay in sight.
  for (const el of innerWidth < 1000 ? [] : [...panels, ...plates]) {
    const r = el.getBoundingClientRect(), part = (t) => Math.max(0, Math.min(r.right, t.right) - Math.max(r.left, t.left)) * Math.max(0, Math.min(r.bottom, t.bottom) - Math.max(r.top, t.top)) / ((t.right - t.left) * (t.bottom - t.top))
    for (const t of tiles) if (t.lit && !t.chosen && part(t) > 0.3) found.push({ rule: 'path-covered', where: `tile "${t.name}"`, why: `${Math.round(part(t) * 100)}% of it is under ${name(el)}` })
  }
  for (const el of panels) {
    const r = el.getBoundingClientRect()
    if (r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > innerWidth) add('panel-cut-off', el, `reaches from ${Math.round(r.top)} to ${Math.round(r.bottom)} in a window ${innerHeight}px high`)
    for (const t of tiles.filter((t) => t.chosen || t.picked)) if (over(t, r, 8)) found.push({ rule: 'chosen-tile-covered', where: `tile "${t.name}"`, why: `under ${name(el)}` })
  }

  // The opening view is a graph, not a page of text. The names on tiles don't count. Limits were set by measuring looks the owner rejected and kept.
  if (graphFirst) {
    const W = innerWidth, H = innerHeight, across = W >> 2, inked = new Uint8Array(across * (H >> 2))
    const c = document.querySelector(parts.canvas)?.getBoundingClientRect()
    const share = c ? Math.max(0, Math.min(W, c.right) - Math.max(0, c.left)) * Math.max(0, Math.min(H, c.bottom) - Math.max(0, c.top)) / (W * H) : 0
    for (const el of texts) for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.data.trim()) continue
      const range = document.createRange(); range.selectNodeContents(n)
      for (const r of range.getClientRects()) for (let y = Math.max(0, r.top) >> 2; y < Math.min(H, r.bottom) >> 2; y++) for (let x = Math.max(0, r.left) >> 2; x < Math.min(W, r.right) >> 2; x++) inked[y * across + x] = 1
    }
    for (const r of names.filter((t) => !tiles.some((tile) => holds(tile, t)))) for (let y = Math.max(0, r.top) >> 2; y < Math.min(H, r.bottom) >> 2; y++) for (let x = Math.max(0, r.left) >> 2; x < Math.min(W, r.right) >> 2; x++) inked[y * across + x] = 1
    const text = inked.reduce((a, x) => a + x, 0) / inked.length, limit = W < 600 ? 0.1 : 0.05
    if (share < graphFirst) add('graph-not-first', page, `the canvas fills ${Math.round(share * 100)}% of the window, at least ${graphFirst * 100}%`)
    for (const tile of tiles) if (tile.left >= 0 && tile.right <= innerWidth && tile.top + tile.bottom > 0 && (tile.top + tile.bottom) / 2 < innerHeight && !names.some((t) => holds(tile, t))) found.push({ rule: 'tile-without-name', where: `tile "${tile.name}"`, why: 'nobody should have to hover to learn what it is' })
    if (text > limit) add('text-heavy', page, `text covers ${(text * 100).toFixed(1)}% of the window, at most ${limit * 100}%`)
  }

  const running = document.getAnimations().filter((a) => a.playState === 'running')
  for (const a of running.slice(0, 3)) add('moves-despite-reduced-motion', a.effect.target, a.animationName ?? 'transition')
  return found
}
