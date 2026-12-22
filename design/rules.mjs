// The design rules a machine can judge, measured on the rendered page. Runs inside the browser.
// Each finding: { rule, where, why }. `parts` says which selector is a node, a status mark, and so on, so
// the same rules run on any page. `colors` are CSS colours; names starting with -- are read from the page.
export function measure({ colors, families, minText, maxRows, words, parts, graphFirst }) {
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
    const scale = el.offsetWidth ? el.getBoundingClientRect().width / el.offsetWidth : 1
    const px = Number.parseFloat(s.fontSize) * scale
    if (px < minText - 0.05) add('text-too-small', el, `${px.toFixed(1)}px on screen, the floor is ${minText}px`)
    const cut = el.scrollWidth > el.clientWidth + 1 && s.overflowX !== 'visible' && el.clientWidth > 0
    if (cut && !el.closest('[title]')) add('cut-text-has-no-full-version', el, 'truncated text needs a title or tooltip with the full value')
    // A caption placed outside its tile on purpose is its own box; one that clips is the cut-text rule's job.
    let box = el.closest(`${parts.node}, ${parts.button}, td, th, li, aside`)
    for (let up = el.parentElement; up && up !== box; up = up.parentElement) { const u = getComputedStyle(up); if (u.overflowX !== 'visible') { box = null; break } if (u.position === 'absolute') { box = up; break } }
    if (box && s.position !== 'absolute') {
      const range = document.createRange(); range.selectNodeContents(el)
      const t = s.overflowX === 'visible' ? range.getBoundingClientRect() : el.getBoundingClientRect(); const b = box.getBoundingClientRect()
      if (t.right > b.right + 1.5 || t.left < b.left - 1.5 || t.bottom > b.bottom + 1.5) add('text-escapes-its-box', el, `runs ${Math.round(Math.max(t.right - b.right, b.left - t.left, t.bottom - b.bottom))}px outside`)
    }
    if (words?.test(el.textContent) && !el.closest('[title]')) add('word-not-in-vocabulary', el, `"${el.textContent.match(words)[0]}" has a fixed name in DESIGN.md, use that`)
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
      if (!palette.has(v.join())) add('colour-not-in-design', el, `${part} ${c}`)
    }
    if (s.backgroundImage.includes('gradient') && !el.closest(parts.status ?? 'none')) add('gradient', el, 'flat fills only')
    if (ownText(el) && !families.some((f) => s.fontFamily.includes(f))) add('font-not-in-design', el, s.fontFamily)
    if (s.boxShadow !== 'none' && !s.boxShadow.includes('inset') && !el.closest('[role=dialog],[role=tooltip],[role=menu],[role=listbox]')) add('shadow-on-flat-surface', el, 'shadows are for things that float')
  }

  // Controls
  const focusable = 'a[href],button,input,select,textarea,[tabindex]:not([tabindex="-1"]),[role=button]'
  for (const el of all.filter((e) => e.matches(focusable))) {
    const r = el.getBoundingClientRect()
    if (Math.min(r.width, r.height) < 23.5) add('target-too-small', el, `${Math.round(r.width)}x${Math.round(r.height)}px, at least 24x24`)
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

  // Data
  for (const el of document.querySelectorAll(parts.status ?? 'none')) {
    if (!el.checkVisibility()) continue
    const control = el.closest('button, a') ?? el.parentElement
    const drawn = el.querySelector('svg') || getComputedStyle(el).backgroundImage !== 'none' || getComputedStyle(el).boxShadow !== 'none'
    if (!el.textContent.trim() && !drawn) add('status-by-colour-only', el, 'every status has its own shape')
    if (!el.textContent.trim() && !(control.getAttribute('aria-label') || control.title || control.textContent.trim())) add('status-without-word', el, 'say the status in words, at least for a screen reader')
  }
  for (const s of document.querySelectorAll('[class*=status-]')) if (seen(s) && !s.closest(parts.status ?? 'none')) add('status-by-colour-only', s, 'draw a status with StatusMark')
  for (const el of document.querySelectorAll('tbody, ul, ol')) if (el.children.length > maxRows) add('list-without-limit', el, `${el.children.length} rows in one go, page or fold after ${maxRows}`)
  for (const td of document.querySelectorAll('td')) {
    if (!seen(td) || !/^[-+]?[\d.,]+\s?(%|[KMB]|ms|s|GB|MB)?$/.test(td.textContent.trim())) continue
    const s = getComputedStyle(td)
    if (!['right', 'end'].includes(s.textAlign) || !s.fontVariantNumeric.includes('tabular-nums')) add('numbers-not-aligned', td, 'numbers in tables are right aligned with tabular figures')
  }

  // Canvas
  const nodes = [...document.querySelectorAll(parts.node)].filter(seen)
  const boxes = nodes.map((n) => n.getBoundingClientRect())
  nodes.forEach((n, i) => {
    for (let j = i + 1; j < nodes.length; j++) {
      const a = boxes[i]; const b = boxes[j]
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2) add('nodes-overlap', n, `covers ${name(nodes[j])}`)
    }
  })
  const current = parts.current && nodes.find((n) => n.matches(parts.current))
  if (parts.current && nodes.length && !current) add('focus-not-marked', nodes[0], `the focused node matches ${parts.current}`)
  if (current) {
    const r = current.getBoundingClientRect(); const hit = document.elementFromPoint(r.x + r.width / 2, r.y + 14 * (r.height / current.offsetHeight))
    if (!hit || !(current.contains(hit) || hit.contains(current))) add('focused-node-covered', current, hit ? `hidden by ${name(hit)}` : 'outside the window')
  }
  const main = document.querySelector('main')
  if (main && main.innerText.trim().length < 20) add('empty-state-missing', main, 'say what is missing and what to do next')

  // The opening view is a graph, not a page of text. Limits were set by measuring looks the owner rejected and kept.
  if (graphFirst) {
    const W = innerWidth, H = innerHeight, across = W >> 2, inked = new Uint8Array(across * (H >> 2))
    const c = document.querySelector(parts.canvas)?.getBoundingClientRect()
    const share = c ? Math.max(0, Math.min(W, c.right) - Math.max(0, c.left)) * Math.max(0, Math.min(H, c.bottom) - Math.max(0, c.top)) / (W * H) : 0
    for (const el of texts) for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.data.trim()) continue
      const range = document.createRange(); range.selectNodeContents(n)
      for (const r of range.getClientRects()) for (let y = Math.max(0, r.top) >> 2; y < Math.min(H, r.bottom) >> 2; y++) for (let x = Math.max(0, r.left) >> 2; x < Math.min(W, r.right) >> 2; x++) inked[y * across + x] = 1
    }
    const text = inked.reduce((a, x) => a + x, 0) / inked.length, limit = W < 600 ? 0.1 : 0.05
    if (share < graphFirst) add('graph-not-first', page, `the canvas fills ${Math.round(share * 100)}% of the window, at least ${graphFirst * 100}%`)
    if (text > limit) add('text-heavy', page, `text covers ${(text * 100).toFixed(1)}% of the window, at most ${limit * 100}%`)
  }

  const running = document.getAnimations().filter((a) => a.playState === 'running')
  for (const a of running.slice(0, 3)) add('moves-despite-reduced-motion', a.effect.target, a.animationName ?? 'transition')
  return found
}
