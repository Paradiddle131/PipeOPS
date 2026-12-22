# Working on PipeOPS

PipeOPS shows an entire data platform on one canvas. It reads metadata and never schedules or runs anything.

- `graph.json` is the contract between the collector and the canvas. Change
  `collector/src/pipeops/graph.schema.json` in the same pull request as the code that needs it.
- A new source of metadata is a new reader in `collector/`. It must not change the canvas.
- Every new idea has to fit a card type, an overlay, a filter, a panel section or an outgoing link.
  If it fits none, leave it out.
- Say "not known" when nothing reports a state. Never show it as healthy.
- This repository is public. Use made-up data only.

Check the collector from `collector/`: `uv run ruff format . && uv run ruff check . && uv run pytest -q`.
