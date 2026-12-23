"""pipeops collect: dbt files, OpenLineage events and pipeops.yml in, graph.json and its runs out."""

import argparse
import contextlib
import functools
import io
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import (
    actions,
    airflow,
    breaks,
    changes,
    columns,
    datahub,
    dbt,
    deliveries,
    domains,
    files,
    github,
    grants,
    history,
    jobs,
    kubernetes,
    labels,
    live,
    loaders,
    marks,
    openlineage,
    otel,
    powerbi,
    readers,
    reads,
    record,
    replies,
    status,
    tell,
    timetable,
    traces,
    undeclared,
    unwatched,
    values,
    warehouse,
)
from .answers import add_answers
from .asking import TO_FIND, Asking
from .audience import above_clearance, changes_for_audience, closed, for_audience, traces_for_audience
from .clocks import Clocks, of_dbt, of_jobs, of_spans, off
from .comparing import compare, told
from .config import Config
from .graph import ROWS, SENSITIVITY, ConfigError, Graph, parse_time
from .merge import merge
from .origins import quoted
from .output import (
    document,
    dump,
    keep_values,
    published,
    replace,
    write_access,
    write_changes,
    write_columns,
    write_traces,
    write_value,
)
from .past import Past
from .repo import Repo
from .signin import SignIn
from .suspects import Suspects
from .warehouse import CannotAsk

PAGE = Path(__file__).parents[3] / "web" / "dist"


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
    workflows: list[Path] = (),
    marked: list[Path] = (),
    replied: list[Path] = (),
    rights: Path | None = None,
    clocks: Clocks | None = None,
) -> tuple[Graph, list[dict[str, Any]]]:
    """The graph, and every run behind it. `heard` is when Airflow last answered, if it no longer does."""
    on_github, results, elsewhere = actions.collect(workflows, target)
    if elsewhere:
        _say(f"left out, building other tables than these: {_few(elsewhere)}")
    recorded, reported, runs = airflow.collect(records), otel.collect(spans), dbt.in_order(runs)
    clocks = clocks or Clocks()
    clocks.look()
    clocks.right([*of_dbt(runs), *of_jobs(recorded, traces.airflow_key), *of_spans(reported)], now)
    runs = [*runs, *results, *airflow.add_results(recorded, target)]
    tables = dbt.collect(target, runs, config)
    project = project or columns.Project(target, runs)
    if named := undeclared.add(tables, project):
        _say(f"not declared in dbt, only named in SQL: {_few(named)}")
    observed = openlineage.collect(events, set(tables.nodes))
    clocks.right(of_jobs(observed.jobs, traces.airflow_key), now)
    recorded += on_github
    jobs.add_files(recorded, observed.graph)
    found = {"datahub": datahub.Records(catalogs), "powerbi": powerbi.collect(power_bi)}
    ends, elsewhere = datahub.collect(found, tables, project.dialect, config)
    if elsewhere:
        _say(f"left out, reading nothing of this platform: {_few(elsewhere)}")
    graph = merge(tables, observed, config, ends)
    _tell(columns.follow(graph, project))
    if missing := marks.add(graph, marked):
        _say(f"marked as personal, but not on the map: {_few(missing)}")
    graph.replies = replies.collect(replied, graph)
    graph.access = reads.collect(queries, graph, project, config.accounts)
    ran = jobs.connect(observed.jobs + recorded, graph, config)
    written = list(reads.writes(queries))
    loaders.connect(ran, graph, records, written, reported)
    traces.explain_deliveries(graph, traces.merge(reported, traces.from_jobs(ran)))
    readers.add(graph, graph.access, config)
    deliveries.add(graph, listings)
    status.apply(graph, ran, config, now, heard, timetable.plans([*records, *workflows])[0])
    labels.check(graph)
    grants.add(graph, rights, config)
    graph.access["given"] = grants.given(graph, readers.accounts(config))
    unwatched.add(graph, project)
    started = kubernetes.collect(pods, {**reported, **traces.from_jobs(ran)})
    clocks.right(of_spans(started), now)
    clocks.done(now)
    for tool, name in live.TOOLS.items():
        if problem := clocks.problem(tool):
            _say(f"{name}: {problem[0].lower()}{problem[1:]}. What it says is put right as well as possible")
    found = traces.collect(ran, target, runs, set(graph.nodes), reported, started)
    loaders.suggest(graph, ran, found, written)
    if lines := loaders.lines(graph):
        _say(
            "\n".join(
                [
                    "these tasks probably load raw tables. Where that is right, add to pipeops.yml:",
                    "jobs:",
                    *lines,
                ]
            )
        )
    return graph, found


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
    follow.add_argument(
        "--state", type=Path, help="what it remembers, nothing cut (default: .pipeops/<dbt project>)"
    )
    follow.add_argument("--serve", metavar="[HOST:]PORT", help="serve the canvas too (host: this machine)")
    follow.add_argument(
        "--page", type=Path, default=PAGE, help="the built canvas, for --serve (default: web/dist here)"
    )
    follow.add_argument(
        "--warehouse",
        help="let who opens the served canvas ask for numbers: postgresql://user@host/database, "
        "or bigquery://project?gib=1 with the most one question may bill",
    )
    follow.add_argument(
        "--tell",
        default=os.environ.get("PIPEOPS_TELL"),
        help="webhook that gets a message when a problem starts and when it is over (default: $PIPEOPS_TELL)",
    )
    follow.add_argument(
        "--tell-audience",
        choices=list(SENSITIVITY),
        help="strictest level the readers of the messages may see (default: internal, or a lower --audience)",
    )
    follow.add_argument("--link", help="where readers of the messages open the canvas")
    value = commands.add_parser("value", help="follow one value back to its source rows, for one graph")
    _add_inputs(value)
    value.add_argument("table", help="where the value is: a table, or a dashboard or file made from one")
    value.add_argument("column", nargs="?", default=ROWS, help="(default: follow the row itself)")
    value.add_argument("--row", nargs="+", type=_pair, required=True, help="column=value, enough for one row")
    value.add_argument(
        "--against",
        nargs="?", type=int, const=0, metavar="DAYS",
        help="say where it parts from the same value so many days earlier (default: the last day before it)",
    )  # fmt: skip
    value.add_argument("--warehouse", help="like that of live (default: $PIPEOPS_WAREHOUSE)")
    save = commands.add_parser("airflow", help="save Airflow's records of its runs, for collect --airflow")
    save.add_argument("url", help="signs in with AIRFLOW_TOKEN, or AIRFLOW_USERNAME and AIRFLOW_PASSWORD")
    save.add_argument("--days", type=int, default=7)
    save.add_argument("--out", type=Path, default=Path("airflow.json"))
    asked = commands.add_parser(
        "bigquery",
        help="save who asked what of BigQuery, for collect --queries. "
        "Previews and direct reads are no queries, so they are missing",
    )
    asked.add_argument("project", help="signs in as `gcloud auth application-default login` did")
    asked.add_argument("--region", required=True, help="where its datasets are, such as eu or europe-west4")
    asked.add_argument("--days", type=int, default=30, help="at most 180 (default: 30)")
    asked.add_argument("--gib", type=float, default=1, help="the most it may bill (default: 1)")
    asked.add_argument("--out", type=Path, default=Path("queries.json"), help="holds what people looked for")
    may = commands.add_parser("grants", help="save who may read which table, for collect --grants")
    may.add_argument("warehouse", help="postgresql://user@host/database, or bigquery://project")
    may.add_argument(
        "--policy", type=Path, help="rights on a whole project: gcloud projects get-iam-policy --format=json"
    )
    may.add_argument("--out", type=Path, default=Path("grants.json"), help="names colleagues")
    _add_log(commands.add_parser("log", help="show what was given to whom, and whether the record is whole"))
    pulls = commands.add_parser("github", help="save pull requests and their checks, for collect --github")
    pulls.add_argument("repository", help="owner/name. Reads GITHUB_TOKEN, needed when it is private")
    pulls.add_argument("--most", type=int, default=200, help="pull requests to read (default: 200)")
    pulls.add_argument("--out", type=Path, default=Path("github.json"))
    ran = commands.add_parser(
        "actions", help="save the runs of GitHub Actions that load or build data, for collect --actions"
    )
    ran.add_argument("repository", help="owner/name. Reads GITHUB_TOKEN, which logs need")
    ran.add_argument("--days", type=int, default=30, help="(default: 30)")
    ran.add_argument("--branch", help="whose runs fill the real tables (default: the default branch)")
    ran.add_argument("--config", type=Path, help="pipeops.yml, for workflows named there that do not run dbt")
    ran.add_argument("--out", type=Path, default=Path("actions.json"), help="read first if it is there")
    versions = commands.add_parser("versions", help="list the versions of the dbt folder still to compile")
    versions.add_argument("--dbt", type=Path, required=True)
    versions.add_argument("--repo", type=Path, required=True)
    versions.add_argument("--github", type=Path)
    versions.add_argument("--versions", type=Path)
    versions.add_argument("--branch")
    broken = commands.add_parser("breaks", help="write what a pull request breaks, as a comment for it")
    broken.add_argument("--before", type=Path, required=True, help="dbt's target folder, compiled at --base")
    broken.add_argument("--after", type=Path, required=True, help="the same, compiled at --head")
    broken.add_argument("--base", required=True, help="the commit that the pull request started from")
    broken.add_argument("--head", required=True, help="its last commit")
    broken.add_argument("--repo", type=Path, required=True, help="git clone with both commits")
    broken.add_argument("--config", type=Path, help="pipeops.yml, as it was at --base")
    broken.add_argument("--powerbi", type=Path, nargs="*", default=[], help="folders with .pbip projects")
    broken.add_argument(
        "--audience",
        choices=list(SENSITIVITY),
        default="public",
        help="strictest level that everyone who sees the pull request may see (default: public)",
    )
    broken.add_argument("--out", type=Path, default=Path("breaks.md"), help="not written if nothing breaks")
    args = parser.parse_args(argv)
    if args.command == "airflow":
        since = datetime.now(UTC) - timedelta(days=args.days)
        try:
            saved = airflow.fetch(airflow.connect(args.url), since.isoformat())
        except OSError as error:
            parser.exit(1, f"pipeops: Airflow at {args.url} does not answer: {error}\n")
        args.out.write_text(json.dumps(saved))
        print(f"{args.out}: {len(saved['dag_runs'])} runs, {len(saved['task_instances'])} tasks")
        if wrong := off(airflow.ahead(saved)):
            print(f"Airflow: {wrong[0].lower()}{wrong[1:]}. The times in the file are put right")
        return 0
    try:
        command = {
            "breaks": _breaks,
            "collect": _collect,
            "live": _live,
            "value": _value,
            "log": _log,
            "github": _github,
            "actions": _actions,
            "bigquery": _bigquery,
            "grants": _grants,
            "versions": _versions,
        }
        if "dbt" in args:
            args.dbt = dbt.target_folder(args.dbt)
        if "platform" in args and not args.platform:
            args.platform = _project(args.dbt) or "platform"
        return command[args.command](args)
    except (ConfigError, FileNotFoundError, CannotAsk) as error:
        print(f"pipeops: {error}", file=sys.stderr)
        return 1


def _project(target: Path) -> str | None:
    try:
        return json.loads((target / "manifest.json").read_text())["metadata"].get("project_name")
    except ValueError:
        raise ConfigError(f"{target / 'manifest.json'} is damaged. `dbt parse` writes it again") from None


def _add_inputs(parser: argparse.ArgumentParser, file: type = Path) -> None:
    """`live` looks for files again every time, so it takes them as patterns."""
    parser.add_argument(
        "--dbt", type=Path, required=True, help="dbt project, or its target folder with manifest.json"
    )
    parser.add_argument(
        "--runs", type=file, nargs="*", help="dbt's results or JSON logs (default: those of --dbt)"
    )
    parser.add_argument(
        "--events", type=file, nargs="*", default=[], help="OpenLineage .ndjson or .ndjson.gz"
    )
    airflow_help = "files `pipeops airflow` saved" + (", or Airflow's address" if file is str else "")
    parser.add_argument("--airflow", type=file, nargs="*", default=[], help=airflow_help)
    parser.add_argument("--actions", type=file, nargs="*", default=[], help="files `pipeops actions` saved")
    parser.add_argument("--otel", type=file, nargs="*", default=[], help="OTLP .jsonl or .jsonl.gz")
    parser.add_argument("--pods", type=file, nargs="*", default=[], help="pods and events, from kubectl")
    parser.add_argument("--datahub", type=file, nargs="*", default=[], help="files `datahub ingest` wrote")
    parser.add_argument("--powerbi", type=Path, nargs="*", default=[], help="folders with .pbip projects")
    parser.add_argument(
        "--marks",
        type=file,
        nargs="*",
        default=[],
        help="what else marks personal columns: data contracts (ODCS), or what `bq show --format=json` says",
    )
    parser.add_argument("--repo", type=Path, help="git clone with the dbt project, to say what changed it")
    parser.add_argument("--config", type=Path, help="pipeops.yml")
    parser.add_argument("--out", type=Path, default=Path("graph.json"))
    _add_log(parser)


def _add_readers(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--platform", help="name shown on the canvas (default: the dbt project's)")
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
        help="queries people ran: Postgres jsonlog, with log_duration for what they took, "
        "or the file `pipeops bigquery` saved",
    )
    parser.add_argument("--grants", type=Path, help="who may read what: the file `pipeops grants` saved")
    parser.add_argument(
        "--answers",
        type=Path,
        nargs="*",
        default=[],
        help="what an agent asked of dbt's metrics, one JSON object per call with called_at, metrics and "
        'arguments: psql -Atc "select row_to_json(q) from ops.agent_queries q" > answers.jsonl',
    )
    parser.add_argument(
        "--files",
        nargs="*",
        default=[],
        help="listings from gcloud storage ls -r --json, aws or rclone lsjson -R",
    )
    parser.add_argument("--github", type=Path, help="the file `pipeops github` saved")
    parser.add_argument("--versions", type=Path, help="folder with a compiled manifest for each version")
    parser.add_argument("--branch", help="what counts as landed (default: the main branch of --repo)")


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
    args: argparse.Namespace, now: datetime, heard: datetime | None = None, clocks: Clocks | None = None
) -> tuple[Graph, list[dict[str, Any]], columns.Project]:
    runs = args.runs if args.runs is not None else [f for f in dbt.usual_runs(args.dbt) if f.exists()]
    config = Config.load(args.config)
    docs, others = dbt.here(args.dbt, runs)
    if others:
        _say(f"left out {len(others)} runs of dbt that built other tables than those in its manifest.json")
    project = columns.Project(args.dbt, docs)
    full, ran = build(
        args.dbt, docs, args.events, config, now, args.airflow, args.otel, args.pods, project, args.datahub,
        getattr(args, "queries", []), args.powerbi, getattr(args, "files", []), heard, args.actions,
        args.marks, getattr(args, "answers", []), getattr(args, "grants", None), clocks,
    )  # fmt: skip
    for path in sorted(files.damaged):
        _say(f"{path} is damaged. What could be read of it counts")
    return full, ran, project


def _collect(args: argparse.Namespace) -> int:
    with live.hold(args.out):
        _write(args)
    return 0


def _breaks(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    with contextlib.redirect_stderr(io.StringIO()):  # It names tables, and everyone can read this log.
        graph, _ = build(args.before, [], [], config, datetime.now(UTC), power_bi=args.powerbi)
    return breaks.write(args, graph, config)


def _live(args: argparse.Namespace) -> int:
    if args.warehouse and not args.serve:
        raise ConfigError("--warehouse is for a canvas that asks, so it needs --serve")
    if args.warehouse:
        _try_out(args.warehouse)
    args.state = args.state or Path(".pipeops") / (_project(args.dbt) or "platform")
    args.asking = Asking(args) if args.warehouse else None
    if Config.load(args.config).readers:
        if not args.serve:
            raise ConfigError("readers in pipeops.yml are for a canvas that is served, so they need --serve")
        args.signin = SignIn(args.config, args.audience)
        args.each = {level: _shelf(args, level) for level in SENSITIVITY}
    args.teller = None
    if args.tell:
        audience = args.tell_audience or min("internal", args.audience, key=SENSITIVITY.__getitem__)
        args.teller = tell.Teller(args.tell, audience, args.link, args)
    return live.follow(args, _write)


def _try_out(url: str) -> None:
    """Who starts it hears what is wrong, rather than the first one with a question."""
    try:
        with warehouse.connect(url, TO_FIND) as ask:
            ask("select 1")
    except warehouse.NeverAnswers as error:
        raise ConfigError(f"--warehouse: {error}") from None
    except CannotAsk as error:
        print(f"pipeops: the warehouse does not answer yet: {error}", file=sys.stderr)


def _shelf(args: argparse.Namespace, level: str) -> argparse.Namespace:
    """Files of their own for one level of readers."""
    own = argparse.Namespace(
        **{**vars(args), "audience": level, "out": args.out.parent / level / args.out.name}
    )
    own.asking = Asking(own) if args.warehouse else None
    return own


def _write(
    args: argparse.Namespace, past: Past | None = None, heard: datetime | None = None
) -> list[dict[str, Any]]:
    """Every file, for each audience. The runs come back with nothing cut, so not to be shown."""
    now = args.now or datetime.now(UTC)
    planned, asked = timetable.plans([*args.airflow, *args.actions])
    if not past and asked and asked < now:  # What happened after that is not in the file.
        heard = asked
    full, runs_seen, project = _build(args, now, heard, past and past.clocks)
    gone = {plan.name for plan in planned.values() if plan.gone}
    runs, older = past.join(runs_seen, gone) if past else (runs_seen, set())
    changed, codes = _changes(args, full, runs_seen, past) if args.repo else (None, {})
    shelves = live.shelves(args)
    if past:  # One that nobody reads for a while misses runs.
        past.shown_to = {a: known for a, known in past.shown_to.items() if a in {s.audience for s in shelves}}

    def cut(audience: str, runs: list[dict[str, Any]], earlier: list[dict[str, Any]]) -> tuple:
        graph, shown = for_audience(full, audience), traces_for_audience(runs, full, audience)
        if audience == "secret":
            graph.replies = full.replies
        domains.infer(graph)
        its = None if changed is None else changes_for_audience(changed, runs, full, audience)
        suspects = Suspects(its or [], codes, graph)
        found = add_answers(shown, graph, heard or now, suspects, planned, earlier)
        if past:
            past.lasts(found, audience)
        return graph, shown, its, found

    for shelf in shelves:
        hidden = above_clearance(full, shelf.audience)
        shown, stay = past.show(runs, older, hidden, shelf.audience) if past else (runs, older)
        earlier = published(shelf.out.with_suffix(""), stay)
        _publish(shelf, full, project, cut(shelf.audience, shown, earlier), hidden, earlier, past, now)
        if past:  # Only now: had it stopped halfway, older runs could still show what is hidden since.
            past.shown_to[shelf.audience] = hidden
    if teller := getattr(args, "teller", None):
        graph, shown, _, found = cut(teller.audience, runs, [])
        teller.learn(graph, shown, found)
    return runs_seen


def _publish(
    args: argparse.Namespace,
    full: Graph,
    project: columns.Project,
    cut: tuple,
    hidden: set[str],
    earlier: list[dict[str, Any]],
    past: Past | None,
    now: datetime,
) -> None:
    graph, runs_shown, changed, found = cut
    folder, about = args.out.with_suffix(""), (args.platform, now, args.audience)
    doc = document(graph, *about)
    replace(args.out, dump(doc))
    write_columns(folder, graph, *about)
    answered = found.pop("answered")
    write_traces(folder, runs_shown, found, *about, earlier)
    if asking := getattr(args, "asking", None):  # Before old answers are looked through, so none slips by.
        asking.learn(full, project, runs_shown, {s["id"] for s in earlier})
    keep_values(folder, graph, *about, bool(asking))
    write_access(folder, full.access | {"closed": closed(full), "answered": answered}, *about)
    write_changes(folder, changed, *about)
    tables = set(graph.nodes)
    if past is None or past.given.get(args.audience) != tables:  # Not every few seconds.
        given = {"platform": args.platform, "audience": args.audience, "file": str(args.out)}
        given |= {"sha256": record.fingerprint(args.out), "tables": len(tables), "cut": len(hidden)}
        record.add(args.log, "collect", **given)
    if past:
        past.given[args.audience] = tables
        return
    if changed is not None:
        print(f"{folder}/changes.json: {len(changed)} changes")
    by_status = ", ".join(f"{count} {state}" for state, count in sorted(doc["counts"]["by_status"].items()))
    print(f"{args.out}: {doc['counts']['nodes']} nodes, {doc['counts']['edges']} links ({by_status})")
    print(f"{folder}/: {len(runs_shown)} runs")
    if loose := [n["name"] for n in graph.nodes.values() if n.get("carries")]:
        more = f" and {len(loose) - 5} more" if len(loose) > 5 else ""
        print(f"Show more than their label says: {', '.join(loose[:5])}{more}")


def _github(args: argparse.Namespace) -> int:
    saved = github.fetch(args.repository, args.most)
    args.out.write_text(json.dumps(saved))
    print(f"{args.out}: {len(saved['pulls'])} pull requests")
    return 0


def _actions(args: argparse.Namespace) -> int:
    known = json.loads(args.out.read_text()) if args.out.exists() else None
    since = (datetime.now(UTC) - timedelta(days=args.days)).strftime("%Y-%m-%d")
    saved = actions.fetch(args.repository, since, Config.load(args.config), args.branch, known)
    args.out.write_text(json.dumps(saved))
    names = [w["dag_id"] for w in saved["pipelines"]]
    print(f"{args.out}: {len(saved['runs'])} runs of {_few(names) if names else 'no workflow'}")
    if saved["left_out"]:
        _say(f"left out, neither running dbt nor named in pipeops.yml: {_few(saved['left_out'])}")
    return 0


def _bigquery(args: argparse.Namespace) -> int:
    project, region = (quoted(name, "bigquery") for name in (args.project, f"region-{args.region}"))
    with warehouse.connect(f"bigquery://{args.project}?gib={args.gib}", 10 * warehouse.SECONDS) as ask:
        saved = ask(reads.JOBS.format(project=project, region=region, days=args.days))
    args.out.write_text("".join(f"{line}\n" for (line,) in saved))
    print(f"{args.out}: {len(saved)} queries")
    return 0


def _grants(args: argparse.Namespace) -> int:
    saved = grants.fetch(args.warehouse, args.policy)
    replace(args.out, json.dumps(saved))
    tables = {r["table"] for r in saved["rights"]}
    print(f"{args.out}: {len(saved['accounts'])} accounts, {len(tables)} tables")
    if saved.get("lacks"):
        _say(f"BigQuery does not say here: {', '.join(saved['lacks'])}")
    return 0


def _versions(args: argparse.Namespace) -> int:
    for version, (commit, folder) in _reader(args, Graph(), set(), Config()).wanted().items():
        print(version, commit, folder or ".")
    return 0


def _changes(
    args: argparse.Namespace, full: Graph, runs_seen: list[dict[str, Any]], past: Past | None
) -> tuple[list[dict[str, Any]], dict]:
    """Reading the history takes long, so `live` does it again only when the code moved."""
    paths = [p for p in (args.dbt / "manifest.json", args.github, args.versions) if p]
    moved = (Repo(args.repo).git("show-ref"), *(p.stat().st_mtime_ns for p in paths))
    if past is None or past.history is None or past.history[0] != moved:
        pipelines = {t["summary"]["name"] for t in runs_seen}
        reader = _reader(args, full, pipelines, Config.load(args.config))
        links = history.links(args.repo, args.dbt / "manifest.json")
        known = (moved, reader.collect(), reader.codes_of, links)
        if past:
            past.history = known
    else:
        known = past.history
    found = [dict(change) for change in known[1]]
    changes.first_runs(found, runs_seen, known[2])
    changes.arrived(found, args.dbt)
    for node in full.nodes.values():
        if url := known[3].get(node.get("dbt_id")):
            node["sql"] = url
    return found, known[2]


def _reader(args: argparse.Namespace, graph: Graph, pipelines: set[str], config: Config) -> changes.Changes:
    known = json.loads(args.github.read_text()) if args.github else {}
    sources = changes.Sources(Repo(args.repo), known, args.versions, args.branch)
    return changes.Changes(sources, args.dbt, graph, pipelines, config)


def _value(args: argparse.Namespace) -> int:
    """Written for the audience of the graph it belongs to, which `collect` has to write first."""
    head = json.loads(args.out.read_text())
    platform, audience, now = head["platform"], head["audience"], datetime.now(UTC)
    if not (url := args.warehouse or os.environ.get("PIPEOPS_WAREHOUSE")):
        raise ConfigError("which warehouse? Give --warehouse or PIPEOPS_WAREHOUSE")
    full, runs_seen, project = _build(args, now)
    runs = traces_for_audience(runs_seen, full, audience)
    with warehouse.connect(url) as ask:
        trail, other = (values.Trail(project, full, ask, audience, runs, args.repo) for _ in "12")
        found = trail.follow(args.table, args.column, dict(args.row))
        if args.against is not None:
            found["against"] = compare(trail, other, args.against)
    for one in [other.answer, found] if "against" in found else [found]:
        path = write_value(args.out.with_suffix(""), one, platform, now, audience)
        asked = {k: v for k, v in one["asked"].items() if k in ("table", "column", "through")}
        record.add(args.log, "value", platform=platform, audience=audience, file=str(path), **asked)
    print(f"{path}: {found['asked'].get('value', 'the row')}, followed through {len(found['steps'])} steps")
    if "against" in found:
        print("\n".join(told(found["against"])))
    return 0


def _log(args: argparse.Namespace) -> int:
    entries, broken = record.read(args.log)
    for e in entries:
        what = {
            "value": "{table} {column}", "collect": "{tables} tables, {cut} cut",
            "tell": "{problems}", "open": "{reader}",
        }[e["did"]].format(**e)  # fmt: skip
        print(f"{e['at']}  {e['who']}  {e['did']}  {e['platform']} for {e['audience']}: {what}  {e['file']}")
    if broken:
        print(f"pipeops: line {broken} of {args.log} was changed, or one before it is gone", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
