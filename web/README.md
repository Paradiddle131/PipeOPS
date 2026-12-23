# The canvas

Shows a `graph.json` from the [collector](../collector) as one map.

    npm ci
    npm run dev

**Your own platform:** put the file in `public/graphs/` and add it to `public/graphs/index.json`, with `"runs"`, `"columns"`, `"values"` and `"access"` set to `true` for what is in the folder next to it. `scripts/` invents the two larger examples.

**Where things are**

- `src/graph/`: reads the file and decides what is shown. `fold` in `views.ts` makes the "+23 more" tiles.
- `src/canvas/`: `layout.ts` places the tiles and `paint.ts` draws them. Painted tiles keep 700 tables smooth.
- `src/trace/`: runs. `timeline.ts` lays one along time; `past.ts` joins every run behind a table into one.
- `src/columns/`: one column, or one number, back to its source. `path.ts` turns either into a view.
- `src/access/`, `src/views/`: who read what, and links that name no secret table.
- `src/live/`: asks `pipeops live` for news.
- `src/panels/`: everything on top of the map. Every control sits in a `Hint`.
- `src/design/`: colours and shapes. Change them for another look.
- `src/address.ts`: the view is in the address, for example `#graph=corner-shop&table=<id>&follow=<id>`.

**Checks:** `npm run check`, `npm test`, `npm run build`, `npm run e2e`. Browser tests read what is painted from `window.lineage.scene`.
