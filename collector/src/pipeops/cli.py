"""pipeops collect: dbt files, OpenLineage events and pipeops.yml in, graph.json and its runs out."""

import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import (
    airflow,
    columns,
    datahub,
    dbt,
    deliveries,
    domains,
    jobs,
    kubernetes,
    labels,
    openlineage,
    otel,
    powerbi,
    readers,
    reads,
    record,
    status,
    traces,
    values,
    warehouse,
)
from .answers import add_answers
from .audience import above_clearance, for_audience, traces_for_audience
from .config import Config
from .gaps import find_gaps
from .graph import ROWS, SENSITIVITY, ConfigError, Graph, parse_time
from .merge import merge
from .output import document, dump, keep_values, write_access, write_columns, write_traces, write_value
from .warehouse import CannotAsk


def build(
    target: Path,
    runs: list[Path],
    events: list[Path],
    config: Config,
    now: datetime,
    records: list[Path] = (),
    spans: list[Path] = (),
    pods: list[Path] = (),
    project: columns.Project | None = None,
    catalogs: list[Path] = (),
    queries: list[Path] = (),
    power_bi: list[Path] = (),
    listings: list[str] = (),
) -> tuple[Graph, list[dict[str, Any]]]:
    """The graph, and every run behind it."""
    tables = dbt.collect(target, runs, config)
    observed = openlineage.collect(events, set(tables.nodes))
    recorded = airflow.collect(records)
    jobs.add_files(recorded, observed.graph)
    project = project or columns.Project(target, runs)
    found = {"datahub": datahub.Records(catalogs), "powerbi": powerbi.collect(power_bi)}
    ends, elsewhere = datahub.collect(found, tables, project.dialect, config)
    if elsewhere:
        print(f"pipeops: left out, reading nothing of this platform: {_few(elsewhere)}", file=sys.stderr)
    graph = merge(tables, observed, config, ends)
    _tell(columns.follow(graph, project))
    graph.access = {
        "given": reads.given(graph),
        **reads.collect(queries, graph, project, config.accounts),
    }
    ran = jobs.connect(observed.jobs + recorded, graph, config)
    reported = otel.collect(spans)
    traces.explain_deliveries(graph, traces.merge(reported, traces.from_jobs(ran)))
    readers.add(graph, graph.access, config)
    deliveries.add(graph, listings)
    status.apply(graph, ran, config, now)
    labels.check(graph)
    started = kubernetes.collect(pods, {**reported, **traces.from_jobs(ran)})
    return graph, traces.collect(ran, target, runs, set(graph.nodes), reported, started)


def _tell(unread: dict[str, str]) -> None:
    for reason in dict.fromkeys(unread.values()):
        tables = [at for at, why in unread.items() if why == reason]
        print(f"pipeops: no columns for {_few(tables)}: {reason}", file=sys.stderr)


def _few(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeops", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="write graph.json")
    _add_inputs(collect)
    collect.add_argument("--platform", default="platform", help="name shown on the canvas")
    collect.add_argument(
        "--audience",
        choices=list(SENSITIVITY),
        default="secret",
        help="strictest level the readers may see; anything stricter is cut (default: secret, cuts nothing)",
    )
    collect.add_argument(
        "--queries",
        type=Path,
        nargs="*",
        default=[],
        help="queries people ran: Postgres jsonlog, BigQuery JOBS",
    )
    collect.add_argument(
        "--files",
        nargs="*",
        default=[],
        help="listings from gcloud storage ls -r --json, aws or rclone lsjson -R",
    )
    collect.add_argument("--now", type=parse_time, help="judge lateness at this time (default: now)")
    value = commands.add_parser("value", help="follow one value back to its source rows, for one graph")
    _add_inputs(value)
    value.add_argument("table", help="where the value is: a table, or a dashboard or file made from one")
    value.add_argument("column", nargs="?", default=ROWS, help="(default: follow the row itself)")
    value.add_argument("--row", nargs="+", type=_pair, required=True, help="column=value, enough for one row")
    value.add_argument("--warehouse", help="postgresql://user@host/database (default: $PIPEOPS_WAREHOUSE)")
    value.add_argument("--repo", type=Path, help="git clone with the dbt project, to find the code version")
    save = commands.add_parser("airflow", help="save Airflow's records of its runs, for collect --airflow")
    save.add_argument("url", help="signs in with AIRFLOW_TOKEN, or AIRFLOW_USERNAME and AIRFLOW_PASSWORD")
    save.add_argument("--days", type=int, default=7)
    save.add_argument("--out", type=Path, default=Path("airflow.json"))
    _add_log(commands.add_parser("log", help="show what was given to whom, and whether the record is whole"))
    args = parser.parse_args(argv)
    if args.command == "airflow":
        since = datetime.now(UTC) - timedelta(days=args.days)
        saved = airflow.fetch(args.url, since.isoformat())
        args.out.write_text(json.dumps(saved))
        print(f"{args.out}: {len(saved['dag_runs'])} runs, {len(saved['task_instances'])} tasks")
        return 0
    try:
        return {"collect": _collect, "value": _value, "log": _log}[args.command](args)
    except (ConfigError, FileNotFoundError, CannotAsk) as error:
        print(f"pipeops: {error}", file=sys.stderr)
        return 1


def _add_inputs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dbt", type=Path, required=True, help="dbt target folder, with manifest.json")
    parser.add_argument("--runs", type=Path, nargs="*", help="run results (default: the one in --dbt)")
    parser.add_argument(
        "--events", type=Path, nargs="*", default=[], help="OpenLineage .ndjson or .ndjson.gz"
    )
    parser.add_argument("--airflow", type=Path, nargs="*", default=[], help="files `pipeops airflow` saved")
    parser.add_argument("--otel", type=Path, nargs="*", default=[], help="OTLP .jsonl or .jsonl.gz")
    parser.add_argument("--pods", type=Path, nargs="*", default=[], help="pods and events, from kubectl")
    parser.add_argument("--datahub", type=Path, nargs="*", default=[], help="files `datahub ingest` wrote")
    parser.add_argument("--powerbi", type=Path, nargs="*", default=[], help="folders with .pbip projects")
    parser.add_argument("--config", type=Path, help="pipeops.yml")
    parser.add_argument("--out", type=Path, default=Path("graph.json"))
    _add_log(parser)


def _add_log(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--log",
        type=Path,
        default=Path(os.environ.get("PIPEOPS_LOG") or "pipeops.log.jsonl"),
        help="record of what was given to whom (default: $PIPEOPS_LOG, or here). Not to be published",
    )


def _pair(text: str) -> tuple[str, str]:
    name, given, value = text.partition("=")
    if not given:
        raise argparse.ArgumentTypeError(f"{text} is not column=value")
    return name.lower(), value


def _build(args: argparse.Namespace, now: datetime) -> tuple[Graph, list[dict[str, Any]], columns.Project]:
    default_run = args.dbt / "run_results.json"
    runs = args.runs if args.runs is not None else [default_run] if default_run.exists() else []
    config = Config.load(args.config)
    project = columns.Project(args.dbt, runs)
    full, ran = build(
        args.dbt, runs, args.events, config, now, args.airflow, args.otel, args.pods, project, args.datahub,
        getattr(args, "queries", []), args.powerbi, getattr(args, "files", []),
    )  # fmt: skip
    return full, ran, project


def _collect(args: argparse.Namespace) -> int:
    now = args.now or datetime.now(UTC)
    full, runs_seen, _ = _build(args, now)
    graph = for_audience(full, args.audience)
    domains.infer(graph)
    doc = document(graph, args.platform, now, args.audience)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dump(doc))
    write_columns(args.out.with_suffix(""), graph, args.platform, now, args.audience)
    keep_values(args.out.with_suffix(""), graph, args.platform, now, args.audience)
    runs_shown = traces_for_audience(runs_seen, full, args.audience)
    found = {"late": add_answers(runs_shown, graph, now), "gaps": find_gaps(runs_shown, graph)}
    write_traces(args.out.with_suffix(""), runs_shown, found, args.platform, now, args.audience)
    write_access(args.out.with_suffix(""), full.access, args.platform, now, args.audience)
    given = {"platform": args.platform, "audience": args.audience, "file": str(args.out)}
    withheld = len(above_clearance(full, args.audience))
    record.add(
        args.log,
        "collect",
        **given,
        sha256=record.fingerprint(args.out),
        tables=len(graph.nodes),
        cut=withheld,
    )
    by_status = ", ".join(f"{count} {state}" for state, count in sorted(doc["counts"]["by_status"].items()))
    print(f"{args.out}: {doc['counts']['nodes']} nodes, {doc['counts']['edges']} links ({by_status})")
    print(f"{args.out.with_suffix('')}/: {len(runs_shown)} runs")
    if loose := [n["name"] for n in graph.nodes.values() if n.get("carries")]:
        more = f" and {len(loose) - 5} more" if len(loose) > 5 else ""
        print(f"Show more than their label says: {', '.join(loose[:5])}{more}")
    return 0


def _value(args: argparse.Namespace) -> int:
    """Written for the audience of the graph it belongs to, which `collect` has to write first."""
    head = json.loads(args.out.read_text())
    platform, audience, now = head["platform"], head["audience"], datetime.now(UTC)
    if not (url := args.warehouse or os.environ.get("PIPEOPS_WAREHOUSE")):
        raise ConfigError("which warehouse? Give --warehouse or PIPEOPS_WAREHOUSE")
    full, runs_seen, project = _build(args, now)
    runs = traces_for_audience(runs_seen, full, audience)
    trail = values.Trail(project, full, warehouse.connect(url), audience, runs, args.repo)
    found = trail.follow(args.table, args.column, dict(args.row))
    path = write_value(args.out.with_suffix(""), found, platform, now, audience)
    asked = {k: v for k, v in found["asked"].items() if k in ("table", "column", "through")}
    record.add(args.log, "value", platform=platform, audience=audience, file=str(path), **asked)
    print(f"{path}: {found['asked'].get('value', 'the row')}, followed through {len(found['steps'])} steps")
    return 0


def _log(args: argparse.Namespace) -> int:
    entries, broken = record.read(args.log)
    for e in entries:
        what = (
            f"{e['table']} {e['column']}" if e["did"] == "value" else f"{e['tables']} tables, {e['cut']} cut"
        )
        print(f"{e['at']}  {e['who']}  {e['did']}  {e['platform']} for {e['audience']}: {what}  {e['file']}")
    if broken:
        print(f"pipeops: line {broken} of {args.log} was changed, or one before it is gone", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
