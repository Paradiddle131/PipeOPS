---
version: alpha
name: Rivers
description: Data flows as rivers of light across a dark map. The graph is the interface; text is what you get when you ask.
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
  dry: "#3A4759"
  dry-ink: "#8B9BAE"
  on-tile: "#0C1118"
  drop: "#FFFFFF"
  shade: "#000000"
typography:
  body: { fontFamily: Barlow Semi Condensed, fontSize: 15px, fontWeight: 500, lineHeight: 1.25 }
  name: { fontFamily: Barlow Semi Condensed, fontSize: 14px, fontWeight: 600, lineHeight: 1.15 }
  title: { fontFamily: Barlow Semi Condensed, fontSize: 18px, fontWeight: 600, lineHeight: 1.2 }
rounded: { control: 14px, panel: 22px, region: 40px }
spacing: { edge: 14px, tile: 84px, target: 44px }
---

## Overview
The tokens above become `web/src/design/tokens.css`, and the marks below live in `web/src/design/`. `design/` checks both.

The canvas fills the screen on every device, a phone included. A new screen starts as a graph and stays one: no page header, no list as a stand-in, no text panel until something is tapped.

## Colors
Each colour has one meaning.
- Layer: source blue, raw slate, bronze, silver, gold, delivered green.
- Red is failure, on the thing that failed and nowhere else. A table waiting on a failure is not red.
- No colour means no fresh data arrived. A dry tile is an outline and a dry ribbon is a hollow bed.
- A dashed outline means nobody reports its state. Never draw that as healthy.
- Panels, controls and text use only ground, panel, line and ink. White dots are reserved for moving data.
- Status is never colour alone: failed carries a cross, late a clock, restricted a lock.

## Typography
One family, three sizes on panels. Names on the canvas keep at least 11px on screen at every zoom, or disappear when there is no room. A cut name shows in full on tap and hover.

## Layout
- Wide screens flow left to right, tall screens top to bottom.
- Choose the fold that shows tiles largest without panning. Over 160 ribbons, dots stop moving.
- Zoomed out, many tables become one stacked tile. No view draws more than 160 tiles as page elements.
- A control keeps its place when the view changes.
- The bottom edge holds one card or one back button, within thumb reach.

## Shapes
- Circle is a source, square a table, hexagon a delivery.
- Ribbon width is volume. Dashes around a tile are its tests, bars inside it are its last seven runs, taller when they took longer.
- A new fact about a table goes on an existing mark first. Add a new mark only when none fits.

## Components
- **Tile**: a button with an accessible name that says the name and state.
- **Stacked tile**: icon, count, and a level that shows the share with fresh data.
- **Ribbon**: stacks beside its neighbours on the tile's edge and never hides one.
- **Card**: one line of state and at most one action. Longer detail opens from it.

## Do's and Don'ts
- Do show state with fill, shape, width or motion before adding a word.
- Do say what happened in the card in plain words: "failed, 2 of 9 tests".
- Don't add a table, a side panel or a row of buttons to the opening view.
- Don't add a colour for a new category. Use an icon or a position.
- Don't use the words Error, Skipped or Outdated. Say failed, waiting on a failure, late, not known.
- Do show how old the graph itself is, and turn that amber with a reason when it is late or a source could not be read.
- Do stop the moving dots when the device asks for reduced motion.
