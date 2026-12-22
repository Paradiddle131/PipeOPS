# Design checks

[`DESIGN.md`](../DESIGN.md) holds the rules. The marks it describes are in [`web/src/design/`](../web/src/design/). This folder checks both.

    npm ci
    npx playwright install chromium
    npm run check

`npm run dev` shows every mark in every state, and `?view=flow` shows them put together.

`npm run check` opens each state listed in `checks.config.mjs` on a phone, a tablet, a laptop and a wide screen. It reports colours, fonts and words that are not in `DESIGN.md`, text that is too small, cut off or too much, tiles that overlap, controls that move, and accessibility problems. Screenshots go to `shots/`.

- **Changing a colour or size:** edit `DESIGN.md`, then run `npm run tokens`.
- **Adding a view or state:** list it in `checks.config.mjs`. A state that is not listed is not checked.
- **Changing something people will see:** also ask for the before and after look in `REVIEWER.md`.

The text limits (the graph fills at least 85% of an opening view; text covers at most 5% of a wide screen and 10% of a phone) come from measuring looks that were rejected and one that was kept.
