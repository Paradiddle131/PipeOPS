"""pipeops collect: dbt files, OpenLineage events and pipeops.yml in, graph.json and its runs out."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import airflow, columns, dbt, domains, jobs, kubernetes, openlineage, otel, status, traces
from .answers import add_answers
from .audience import for_audience, traces_for_audience
from .config import Config
from .graph import SENSITIVITY, ConfigError, Graph, parse_time
from .merge import merge
from .output import document, dump, write_columns, write_traces


def build(
    target: Path,
    runs: list[Path],
    events: list[Path],
    config: Config,
    now: datetime,
    records: list[Path] = (),
    spans: list[Path] = (),
    pods: list[Path] = (),
) -> tuple[Graph, list[dict[str, Any]]]:
    """The graph, and every run behind it."""
    tables = dbt.collect(target, runs, config)
    observed = openlineage.collect(events, set(tables.nodes))
    graph = merge(tables, observed, config)
    _tell(columns.follow(graph, columns.Project(target, runs)))
    ran = jobs.connect(observed.jobs + airflow.collect(records), graph, config)
    reported = otel.collect(spans)
    traces.explain_deliveries(graph, traces.merge(reported, traces.from_jobs(ran)))
    status.apply(graph, ran, config, now)
    started = kubernetes.collect(pods, {**reported, **traces.from_jobs(ran)})
    return graph, traces.collect(ran, target, runs, set(graph.nodes), reported, started)


def _tell(unread: dict[str, str]) -> None:
    for reason in dict.fromkeys(unread.values()):
        tables = [at for at, why in unread.items() if why == reason]
        more = f" and {len(tables) - 3} more" if len(tables) > 3 else ""
        print(f"pipeops: no columns for {', '.join(tables[:3])}{more}: {reason}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeops", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="write graph.json")
    collect.add_argument("--dbt", type=Path, required=True, help="dbt target folder, with manifest.json")
    collect.add_argument(
        "--runs",
        type=Path,
        nargs="*",
        help="run results (default: the one in --dbt), best as <pod>.run_results.json",
    )
    collect.add_argument(
        "--events", type=Path, nargs="*", default=[], help="OpenLineage .ndjson or .ndjson.gz"
    )
    collect.add_argument("--airflow", type=Path, nargs="*", default=[], help="files `pipeops airflow` saved")
    collect.add_argument("--otel", type=Path, nargs="*", default=[], help="OTLP .jsonl or .jsonl.gz")
    collect.add_argument("--pods", type=Path, nargs="*", default=[], help="pods and events, from kubectl")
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
    save = commands.add_parser("airflow", help="save Airflow's records of its runs, for collect --airflow")
    save.add_argument("url", help="signs in with AIRFLOW_TOKEN, or AIRFLOW_USERNAME and AIRFLOW_PASSWORD")
    save.add_argument("--days", type=int, default=7)
    save.add_argument("--out", type=Path, default=Path("airflow.json"))
    args = parser.parse_args(argv)
    if args.command == "airflow":
        since = datetime.now(UTC) - timedelta(days=args.days)
        saved = airflow.fetch(args.url, since.isoformat())
        args.out.write_text(json.dumps(saved))
        print(f"{args.out}: {len(saved['dag_runs'])} runs, {len(saved['task_instances'])} tasks")
        return 0

    default_run = args.dbt / "run_results.json"
    runs = args.runs if args.runs is not None else [default_run] if default_run.exists() else []
    now = args.now or datetime.now(UTC)
    try:
        config = Config.load(args.config)
        full, runs_seen = build(args.dbt, runs, args.events, config, now, args.airflow, args.otel, args.pods)
    except (ConfigError, FileNotFoundError) as error:
        print(f"pipeops: {error}", file=sys.stderr)
        return 1
    graph = for_audience(full, args.audience)
    domains.infer(graph)
    doc = document(graph, args.platform, now, args.audience)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dump(doc))
    write_columns(args.out.with_suffix(""), graph, args.platform, now, args.audience)
    runs_shown = traces_for_audience(runs_seen, full, args.audience)
    late = add_answers(runs_shown, graph, now)
    write_traces(args.out.with_suffix(""), runs_shown, late, args.platform, now, args.audience)
    by_status = ", ".join(f"{count} {state}" for state, count in sorted(doc["counts"]["by_status"].items()))
    print(f"{args.out}: {doc['counts']['nodes']} nodes, {doc['counts']['edges']} links ({by_status})")
    print(f"{args.out.with_suffix('')}/: {len(runs_shown)} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
