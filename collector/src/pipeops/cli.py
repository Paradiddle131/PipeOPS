"""pipeops collect: dbt files, OpenLineage events and pipeops.yml in, graph.json and its runs out."""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import dbt, domains, jobs, openlineage, status, traces
from .audience import for_audience, traces_for_audience
from .config import Config
from .graph import SENSITIVITY, ConfigError, Graph, parse_time
from .merge import merge
from .output import document, dump, write_traces


def build(
    target: Path, runs: list[Path], events: list[Path], config: Config, now: datetime
) -> tuple[Graph, list[dict[str, Any]]]:
    """The graph, and every run behind it."""
    tables = dbt.collect(target, runs, config)
    observed = openlineage.collect(events, set(tables.nodes))
    graph = merge(tables, observed, config)
    status.apply(graph, jobs.connect(observed.jobs, graph, config), config, now)
    return graph, traces.collect(observed.jobs, target, runs, set(graph.nodes))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeops", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="write graph.json")
    collect.add_argument("--dbt", type=Path, required=True, help="dbt target folder, with manifest.json")
    collect.add_argument("--runs", type=Path, nargs="*", help="run results (default: the one in --dbt)")
    collect.add_argument(
        "--events", type=Path, nargs="*", default=[], help="OpenLineage .ndjson or .ndjson.gz"
    )
    collect.add_argument("--config", type=Path, help="pipeops.yml")
    collect.add_argument("--platform", default="platform", help="name shown on the canvas")
    collect.add_argument(
        "--audience",
        choices=list(SENSITIVITY),
        default="secret",
        help="strictest level the readers may see; anything stricter is cut (default: secret, cuts nothing)",
    )
    collect.add_argument("--now", type=parse_time, help="judge lateness at this time (default: now)")
    collect.add_argument("--out", type=Path, default=Path("graph.json"))
    args = parser.parse_args(argv)

    default_run = args.dbt / "run_results.json"
    runs = args.runs if args.runs is not None else [default_run] if default_run.exists() else []
    now = args.now or datetime.now(UTC)
    try:
        full, runs_seen = build(args.dbt, runs, args.events, Config.load(args.config), now)
    except (ConfigError, FileNotFoundError) as error:
        print(f"pipeops: {error}", file=sys.stderr)
        return 1
    graph = for_audience(full, args.audience)
    domains.infer(graph)
    doc = document(graph, args.platform, now, args.audience)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dump(doc))
    runs_shown = traces_for_audience(runs_seen, full, args.audience)
    write_traces(args.out.with_suffix(""), runs_shown, args.platform, now, args.audience)
    by_status = ", ".join(f"{count} {state}" for state, count in sorted(doc["counts"]["by_status"].items()))
    print(f"{args.out}: {doc['counts']['nodes']} nodes, {doc['counts']['edges']} links ({by_status})")
    print(f"{args.out.with_suffix('')}/: {len(runs_shown)} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
