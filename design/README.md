# Design checks

[`DESIGN.md`](../DESIGN.md) has the rules. This opens the real app and measures them.

    npm ci && npm ci --prefix ../web
    npx playwright install chromium
    npm run check

The check opens each state in `checks.config.mjs` at four screen sizes. It reports anything not in `DESIGN.md`, text that is too small, cut off or too much, tiles or names that run into each other, motion nobody asked for, and accessibility problems. It reads painted text and tiles too. Screenshots go to `shots/`.

After larger canvas changes, also walk through it with [Impeccable](https://github.com/pbakaus/impeccable)'s critique and polish guides. It finds inconveniences no rule here looks for. Turn what lasts into a rule.

- **Change a colour:** edit `DESIGN.md`, then `npm run tokens`.
- **Add a view or state:** list it in `checks.config.mjs`, or nothing checks it.
