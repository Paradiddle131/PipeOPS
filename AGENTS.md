# Working on PipeOPS

PipeOPS shows an entire data platform on one canvas. It reads metadata and runs nothing. Only
`pipeops value` reads data, for one value.

- `graph.json` and `traces.json` are the contract between the collector and the canvas. Change their
  schemas in `collector/src/pipeops/` with the code that needs it.
- A new source of metadata is a new reader in `collector/`. It must not change the canvas.
- Every new idea has to fit a card type, an overlay, a filter, a panel section or an outgoing link.
  If it fits none, leave it out.
- Say "not known" when nothing reports a state. Never show it as healthy.
- This repository is public. Use made-up data only.

This is a proof of concept, so work quickly:

- No review rounds, by people or by agents. Passing checks are enough to land a change.
- No visual style is final. Try alternatives and replace what does not work.
- Write a document only when someone will act on it, and keep it within `.word-budgets`.
  Before adding a rule, remove one it replaces. Delete what no longer holds.

Check the collector from `collector/`: `uv run ruff format . && uv run ruff check . && uv run pytest -q`.
Check visible changes against `DESIGN.md` from `design/`: `npm run check`.
