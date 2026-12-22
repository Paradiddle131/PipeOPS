# The canvas

Shows a `graph.json` from the [collector](../collector) as one map of the platform.

    npm ci
    npm run dev

**Your own platform:** put the file in `public/graphs/` and add it to `public/graphs/index.json`, with `"runs"`, `"columns"` and `"values"` set to `true` for what is in the folder next to it. The two larger examples and their runs are invented by `scripts/`.

**Where things are**

- `src/graph/`: reads the file and decides what is shown. `fold` in `views.ts` ranks each group and folds the rest into a "+23 more" tile.
- `src/canvas/`: `layout.ts` places the tiles and `paint.ts` draws them. Tiles are painted, not elements, so 700 tables stay smooth.
- `src/trace/`: runs. `timeline.ts` lays one along time as another picture of the same tables, which the same painter draws; `past.ts` turns every run behind a table into one.
- `src/panels/`: everything on top of the map. Every control sits in a `Hint`, which says more on hover, focus or a long press.
- `src/design/`: colours and shapes. Change those to try another look.
- `src/address.ts`: the view is in the address, for example `#graph=corner-shop&table=<id>&follow=1`.

**Checks:** `npm run check`, `npm test`, `npm run build`, `npm run e2e`. Browser tests read what is painted from `window.lineage.scene`.
