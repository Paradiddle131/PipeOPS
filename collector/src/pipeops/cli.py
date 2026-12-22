"""pipeops collect: dbt files, OpenLineage events and pipeops.yml in, graph.json and its runs out."""

import argparse
import functools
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
    live,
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
from .audience import above_clearance, closed, for_audience, traces_for_audience
from .config import Config
from .gaps import find_gaps
from .graph import ROWS, SENSITIVITY, ConfigError, Graph, parse_time
from .merge import merge
from .output import (
    document,
    dump,
    keep_values,
    replace,
    write_access,
    write_columns,
    write_traces,
    write_value,
)
from .past import Past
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
    heard: datetime | None = None,
) -> tuple[Graph, list[dict[str, Any]]]:
    """The graph, and every run behind it. `heard` is when Airflow last answered, if it no longer does."""
    tables = dbt.collect(target, runs, config)
    observed = openlineage.collect(events, set(tables.nodes))
    recorded = airflow.collect(records)
    jobs.add_files(recorded, observed.graph)
    project = project or columns.Project(target, runs)
    found = {"datahub": datahub.Records(catalogs), "powerbi": powerbi.collect(power_bi)}
    ends, elsewhere = datahub.collect(found, tables, project.dialect, config)
    if elsewhere:
        _say(f"left out, reading nothing of this platform: {_few(elsewhere)}")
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
    status.apply(graph, ran, config, now, heard)
    labels.check(graph)
    started = kubernetes.collect(pods, {**reported, **traces.from_jobs(ran)})
    return graph, traces.collect(ran, target, runs, set(graph.nodes), reported, started)


@functools.cache
def _say(text: str) -> None:
    """Once, also when `live` finds the same again and again."""
    print(f"pipeops: {text}", file=sys.stderr)


def _tell(unread: dict[str, str]) -> None:
    for reason in dict.fromkeys(unread.values()):
        tables = [at for at, why in unread.items() if why == reason]
        _say(f"no columns for {_few(tables)}: {reason}")


def _few(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeops", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="write graph.json")
    _add_inputs(collect)
    _add_readers(collect)
    collect.add_argument("--now", type=parse_time, help="judge lateness at this time (default: now)")
    follow = commands.add_parser("live", help="collect whenever something is new, for a page that follows")
    _add_inputs(follow, str)
    _add_readers(follow)
    follow.add_argument("--fetch", help="command to run before each look, if a source has to be copied here")
    follow.add_argument("--every", type=float, default=5, help="seconds between looks (default: 5)")
    follow.add_argument("--days", type=int, default=14, help="collect runs again for this long (default: 14)")
    follow.add_argument("--state", type=Path, default=Path(".pipeops"), help="what it remembers, nothing cut")
    follow.add_argument("--serve", metavar="[HOST:]PORT", help="serve the canvas too (host: this machine)")
    follow.add_argument(
        "--page", type=Path, default=Path("../web/dist"), help="the built canvas, for --serve"
    )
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
        saved = airflow.fetch(airflow.Api(args.url), since.isoformat())
        args.out.write_text(json.dumps(saved))
        print(f"{args.out}: {len(saved['dag_runs'])} runs, {len(saved['task_instances'])} tasks")
        return 0
    try:
        return {"collect": _collect, "live": _live, "value": _value, "log": _log}[args.command](args)
    except (ConfigError, FileNotFoundError, CannotAsk) as error:
        print(f"pipeops: {error}", file=sys.stderr)
        return 1


def _add_inputs(parser: argparse.ArgumentParser, file: type = Path) -> None:
    """`live` looks for files again every time, so it takes them as patterns."""
    parser.add_argument("--dbt", type=Path, required=True, help="dbt target folder, with manifest.json")
    parser.add_argument("--runs", type=file, nargs="*", help="run results (default: the one in --dbt)")
    parser.add_argument(
        "--events", type=file, nargs="*", default=[], help="OpenLineage .ndjson or .ndjson.gz"
    )
    airflow_help = "files `pipeops airflow` saved" + (", or Airflow's address" if file is str else "")
    parser.add_argument("--airflow", type=file, nargs="*", default=[], help=airflow_help)
    parser.add_argument("--otel", type=file, nargs="*", default=[], help="OTLP .jsonl or .jsonl.gz")
    parser.add_argument("--pods", type=file, nargs="*", default=[], help="pods and events, from kubectl")
    parser.add_argument("--datahub", type=file, nargs="*", default=[], help="files `datahub ingest` wrote")
    parser.add_argument("--powerbi", type=Path, nargs="*", default=[], help="folders with .pbip projects")
    parser.add_argument("--config", type=Path, help="pipeops.yml")
    parser.add_argument("--out", type=Path, default=Path("graph.json"))
    _add_log(parser)


def _add_readers(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--platform", default="platform", help="name shown on the canvas")
    parser.add_argument(
        "--audience",
        choices=list(SENSITIVITY),
        default="secret",
        help="strictest level the readers may see; anything stricter is cut (default: secret, cuts nothing)",
    )
    parser.add_argument(
        "--queries",
        type=Path,
        nargs="*",
        default=[],
        help="queries people ran: Postgres jsonlog, BigQuery JOBS",
    )
    parser.add_argument(
        "--files",
        nargs="*",
        default=[],
        help="listings from gcloud storage ls -r --json, aws or rclone lsjson -R",
    )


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


def _build(
    args: argparse.Namespace, now: datetime, heard: datetime | None = None
) -> tuple[Graph, list[dict[str, Any]], columns.Project]:
    default_run = args.dbt / "run_results.json"
    runs = args.runs if args.runs is not None else [default_run] if default_run.exists() else []
    config = Config.load(args.config)
    project = columns.Project(args.dbt, runs)
    full, ran = build(
        args.dbt, runs, args.events, config, now, args.airflow, args.otel, args.pods, project, args.datahub,
        getattr(args, "queries", []), args.powerbi, getattr(args, "files", []), heard,
    )  # fmt: skip
    return full, ran, project


def _collect(args: argparse.Namespace) -> int:
    _write(args)
    return 0


def _live(args: argparse.Namespace) -> int:
    return live.follow(args, _write)


def _write(
    args: argparse.Namespace, past: Past | None = None, heard: datetime | None = None
) -> list[dict[str, Any]]:
    """Every file for the canvas. The runs come back with nothing cut, so not to be shown."""
    now = args.now or datetime.now(UTC)
    full, runs_seen, _ = _build(args, now, heard)
    hidden = above_clearance(full, args.audience)
    runs, stay = past.join(runs_seen, hidden, args.audience) if past else (runs_seen, set())
    graph = for_audience(full, args.audience)
    domains.infer(graph)
    doc = document(graph, args.platform, now, args.audience)
    replace(args.out, dump(doc))
    write_columns(args.out.with_suffix(""), graph, args.platform, now, args.audience)
    keep_values(args.out.with_suffix(""), graph, args.platform, now, args.audience)
<<<<<<< Updated upstream
    runs_shown = traces_for_audience(runs, full, args.audience)
    found = {"late": add_answers(runs_shown, graph, heard or now), "gaps": find_gaps(runs_shown, graph)}
    write_traces(args.out.with_suffix(""), runs_shown, found, args.platform, now, args.audience, stay)
    write_access(args.out.with_suffix(""), full.access, args.platform, now, args.audience)
=======
    runs_shown = traces_for_audience(runs_seen, full, args.audience)
    found = {"late": add_answers(runs_shown, graph, now), "gaps": find_gaps(runs_shown, graph)}
    write_traces(args.out.with_suffix(""), runs_shown, found, args.platform, now, args.audience)
    seen = full.access | {"closed": closed(full)}
    write_access(args.out.with_suffix(""), seen, args.platform, now, args.audience)
>>>>>>> Stashed changes
    given = {"platform": args.platform, "audience": args.audience, "file": str(args.out)}
    if past is None or past.given != set(graph.nodes):  # Once for each set of tables, not every few seconds.
        given |= {"sha256": record.fingerprint(args.out), "tables": len(graph.nodes), "cut": len(hidden)}
        record.add(args.log, "collect", **given)
    if past:
        past.given = set(graph.nodes)
        return runs_seen
    by_status = ", ".join(f"{count} {state}" for state, count in sorted(doc["counts"]["by_status"].items()))
    print(f"{args.out}: {doc['counts']['nodes']} nodes, {doc['counts']['edges']} links ({by_status})")
    print(f"{args.out.with_suffix('')}/: {len(runs_shown)} runs")
    if loose := [n["name"] for n in graph.nodes.values() if n.get("carries")]:
        more = f" and {len(loose) - 5} more" if len(loose) > 5 else ""
        print(f"Show more than their label says: {', '.join(loose[:5])}{more}")
    return runs_seen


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
