# The canvas

Shows a `graph.json` from the [collector](../collector) as one map.

    npm ci
    npm run dev

**Your own platform:** put the file in `public/graphs/` and add it to `public/graphs/index.json`, with `"runs"`, `"columns"`, `"values"`, `"access"` and `"changes"` set to `true` for what is in the folder next to it. `scripts/` invents the larger examples.

**Where things are**

- `src/graph/`: reads the file and decides what is shown. `fold` in `views.ts` makes the "+23 more" tiles.
- `src/canvas/`: `layout.ts` places the tiles and `paint.ts` draws them.
- `src/trace/`: runs. `timeline.ts` lays one along time; `past.ts` joins every run behind a table into one.
- `src/columns/`: one column, or one number, back to its source. `path.ts` turns either into a view.
- `src/changes/`, `src/live/`: what code changes touch, and news from `pipeops live`.
- `src/access/`, `src/views/`: who read what, and links that name no secret table.
- `src/panels/`: what lies on the map, each control in a `Hint`.
- `src/design/`: colours and shapes, to change for another look.
- `src/address.ts`: the view is in the address, for example `#graph=corner-shop&table=<id>&follow=<id>`.

**Checks:** `npm run check`, `npm test`, `npm run build`, `npm run e2e`. Browser tests read what is painted from `window.lineage.scene`. The invented platforms are as new as the hour they were made in, so a test names no date.
