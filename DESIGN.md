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
  body: { fontFamily: Barlow Semi Condensed, fontSize: 15px, fontWeight: 500, lineHeight: 1.25 }
  name: { fontFamily: Barlow Semi Condensed, fontSize: 14px, fontWeight: 600, lineHeight: 1.15 }
  title: { fontFamily: Barlow Semi Condensed, fontSize: 18px, fontWeight: 600, lineHeight: 1.2 }
rounded: { control: 14px, panel: 22px, region: 40px }
spacing: { edge: 14px, tile: 84px, target: 44px }
---

## Overview
"Holds for any look" stays. Everything after it, tokens included, may be replaced as a whole.
`npm run tokens` in `design/` turns the tokens into CSS. Outlines and stage names are in `web/src/design/shapes.ts`.

## Holds for any look
- The graph fills the screen, on a phone too. No page header, no list in its place, no text panel before a tap.
- Nothing moves on its own. Motion only answers a tap, a hover or a zoom.
- Hovering or focusing anything pressable shows one more line about it. A tap does the same on a phone.
- Show state with shape, fill or width before adding a word, and never with colour alone.
- Every table on screen carries its name, at least 11px high. A long name is cut in the middle, and whole on hover.
- Too far away to read, a group becomes one block with its count.
- Wide screens flow left to right, tall screens top to bottom. A long group shows its first tables and a "+12" tile that opens the rest.
- Say failed, waiting on a failure, late, not known. Not known never looks healthy.
- A new fact goes on an existing mark first.

## Colors
- Stage: source blue, raw slate, bronze, silver, gold, delivered green. A new category gets an icon or a place, not a colour.
- Red is the thing that failed, never what waits on it.
- No colour means no fresh data arrived: an outlined tile, a hollow ribbon. A dashed outline is not known.

## Shapes
- Round ends are a source, square corners a table, pointed ends a delivery.
- Streams are thin: 2 to 8 units, wider for more rows. Taller tiles add bars for the last seven runs and dashes for tests.
- A cross is failed, a clock late, a lock restricted.

## Components
- The card at the bottom edge holds one line in plain words and at most one button.
