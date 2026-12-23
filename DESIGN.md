---
version: alpha
name: Streams (candidate)
description: Every table on one dark map, joined by thin streams of colour.
colors:
  ground: "#0C1118"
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

## Holds for any look
- The graph fills the screen, a phone too: no header, list or text panel before a tap. On phones small domains share a page.
- Nothing glows. Motion only answers people.
- Hover says more, on phones a tap.
- Show state with shape, fill or width, never colour alone.
- Every table has its name, 11px or higher when Large, cut in the middle.
- Write only what picture and hover lack.
- A map opens with names, states and links. More is a remembered switch, off at first. A pressed count shows its own.
- Panels never cover chosen tables or their path. They scroll, fold and resize.
- What dims the map is a pressed control. Dimmed names stay readable.
- Escape only closes. What you press stays.
- Too far to read, a group is a counted block.
- Wide screens flow right, tall ones down. Long groups end in "+12". Where most do, hover brings links between domains.
- Failed, waiting, late. Not known never looks healthy.
- A new fact goes on an existing mark first. An icon has one meaning, one problem one count. What looks alike works alike.

## Colors
- Red is what failed, never what waits on it.
- No colour means no fresh data: an outlined tile, a hollow ribbon. A dashed outline or end is not known, a closed end not used.

## Shapes
- Round ends: source. Pointed: delivery. Wider streams carry more rows. A plain table has no icon.
- Marks: cross failed, clock late. Switched on: calendar lacks days, arrow fewer or more rows, crossed circle empty, triangle a test warns, open lock mislabelled. Asked for: lock closed, pencil changed, plus new, broken link lost a column.
- A frayed edge is still being written.

## Components
- In a run a notch says when, a bar's length how long. Hatching is waiting, a red ring where a failure began.
- Switched on, a failed tile says why, a light line joins what waits for it, bars show runs.
- Thick streams decided how long it took.
- Following a number: outlined tiles only pick rows, a struck number is outdated, a faint bar is another day, its open end stayed behind.
