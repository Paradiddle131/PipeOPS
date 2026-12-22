// Writes web/src/design/tokens.css from DESIGN.md, the only place a token is decided.
// node tokens.mjs writes it, node tokens.mjs --check fails when it is out of date.
import { readFileSync, writeFileSync } from 'node:fs'
import { parse } from 'yaml'

const at = (path) => new URL(`../${path}`, import.meta.url)
const design = parse(readFileSync(at('DESIGN.md'), 'utf8').split('---')[1])
const families = new Set(Object.values(design.typography).map((type) => type.fontFamily))
if (families.size !== 1) throw new Error('DESIGN.md names more than one font family')

const lines = Object.entries(design.colors).map(([name, value]) => `  --${name}: ${value.toLowerCase()};`)
const css = `/* Written by design/tokens.mjs from DESIGN.md. Change it there. */\n:root {\n${lines.join('\n')}\n  --font: '${[...families][0]}', system-ui, sans-serif;\n}\n`
const out = at('web/src/design/tokens.css')

if (process.argv.includes('--check')) {
  if (readFileSync(out, 'utf8') !== css) {
    console.error('web/src/design/tokens.css is out of date. Change DESIGN.md, then run npm run tokens in design/.')
    process.exit(1)
  }
} else writeFileSync(out, css)
