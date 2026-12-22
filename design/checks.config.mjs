// What to open and what each selector means. Add every new view or state here: a state that isn't listed isn't checked.
import { preview } from 'vite'

const port = 4173
export default {
  design: '../DESIGN.md',
  url: `http://localhost:${port}/`,
  serve: () => preview({ configFile: new URL('vite.config.ts', import.meta.url).pathname, root: new URL('.', import.meta.url).pathname, preview: { port, strictPort: true } }),
  settle: 250,
  sizes: [[390, 780], [768, 1024], [1440, 860], [2560, 1300]],
  avoid: ['Error', 'Errored', 'Skipped', 'Outdated'],
  parts: { canvas: '[data-canvas]', node: '.tile', button: '.button', primary: '.button:not(.quiet)', control: '.button' },
  states: {
    marks: {},
    flow: { path: '?view=flow', opening: true },
    'flow-hover': { path: '?view=flow', act: (page) => page.getByRole('button', { name: /^stg_payments/ }).hover() },
    'flow-lit': { path: '?view=flow', act: (page) => page.getByRole('button', { name: /^stg_payments/ }).click() },
  },
}
