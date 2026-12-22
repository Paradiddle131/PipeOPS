# Design checks

[`DESIGN.md`](../DESIGN.md) has the rules. `npm run dev` shows every mark in every state; `?view=flow` puts them together.

    npm ci
    npx playwright install chromium
    npm run check

The check opens each state in `checks.config.mjs` at four screen sizes. It reports anything not in `DESIGN.md`, text that is too small, cut off or too much, overlapping tiles, and accessibility problems. Screenshots go to `shots/`.

- **Change a colour:** edit `DESIGN.md`, then `npm run tokens`.
- **Add a view or state:** list it in `checks.config.mjs`, or nothing checks it.
- **Try another look:** replace the tokens and `web/src/design/`. The check follows `DESIGN.md`.
