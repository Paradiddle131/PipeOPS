---
version: alpha
name: Streams (candidate)
description: Every table on one dark map, joined by thin streams of colour.
colors:
  ground: "#0C1118"
  ground-dot: "#1E2836"
  panel: "#151D28"
  line: "#2A3747"
  ink: "#EEF3F8"
  ink-2: "#9FB0C2"
  source: "#4AA8FF"
  raw: "#6F8FB5"
  staging: "#D98A54"
  intermediate: "#B8C8D8"
  mart: "#F2C14B"
  output: "#3FD0A4"
  failed: "#FF4B5C"
  failed-text: "#FF98A2"
  ring: "#9ED0FF"
  dry: "#3A4759"
  dry-ink: "#8B9BAE"
  on-tile: "#0C1118"
  shade: "#000000"
typography:
  base: { fontFamily: Barlow Semi Condensed }
---

## Overview
Only "Holds for any look" stays.
`npm run tokens` in `design/` turns the tokens into CSS. Outlines are in `web/src/design/shapes.ts`.

## Holds for any look
- The graph fills the screen, a phone too: no header, list or text panel before a tap.
- Nothing glows or moves on its own. Motion only answers a tap, a hover or a zoom.
- Hovering says more, on a phone a tap does.
- Show state with shape, fill or width before a word, never with colour alone.
- Every table carries its name, at least 11px high, cut in the middle, full on hover.
- Write only what neither the picture nor a hover says.
- A panel never covers the chosen table or its path. It scrolls inside, folds and resizes.
- What dims the map is a pressed control in sight. Dimmed names stay readable.
- Escape only closes. What you press stays where it was.
- Too far to read, a group is one block with its count.
- Wide screens flow right, tall ones down. A long group ends in a "+12" tile.
- Say failed, waiting, late, not known. Not known never looks healthy.
- A new fact goes on an existing mark first.

## Colors
- Stage: source blue, raw slate, bronze, silver, gold, delivered green. A new one gets an icon or a place.
- Red is what failed, never what waits on it.
- No colour means no fresh data: an outlined tile, a hollow ribbon. A dashed outline is not known.

## Shapes
- Round ends are a source, square corners a table, pointed ends a delivery.
- Streams are wider for more rows. Taller tiles add the last seven runs as bars, tests as dashes.
- A cross is failed, a clock late or outdated, a lock restricted, a flask a stand-in, a crossed calendar lacks days.

## Components
- A run keeps its colours: a notch says when, a bar's length how long. Hatching is waiting. A red ring is where a failure began.
- Thick streams decided how long it took. Zooming stretches time only. The map above holds its tables.
- Following a number: an outlined tile only picks rows, a struck number is outdated.
