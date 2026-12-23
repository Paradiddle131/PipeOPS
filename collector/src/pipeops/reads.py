"""Who read which columns, from the queries a warehouse logged.

Takes Postgres's own log (`log_destination = jsonlog`, `log_statement = all`) and BigQuery's list of jobs
(`INFORMATION_SCHEMA.JOBS` as JSON). The SQL of a query tells which columns it showed, and which it only
counted or filtered on. What dbt and other pipelines read to fill a known table is lineage, and left out.
"""

import functools
import gzip
import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from .columns import Project, Query, table_of
from .files import damaged
from .graph import CARRIES, NUMBER, ROWS, ConfigError, Graph, parse_time, table_address, uri_address
from .sql import COMMENTS, describe
from .values import personal_columns
from .warehouse import OURS

LOGGED = re.compile(r"^(?:duration: ([\d.]+) ms +)?(?:statement|execute [^:]*): ", re.DOTALL)
TOOK = re.compile(r"^duration: ([\d.]+) ms$")
MOST = 100  # Queries kept, the heaviest first.
COMMENT = re.compile(r"^\s*(?:/\*.*?\*/|--[^\n]*\n)\s*", re.DOTALL)
CURSOR = re.compile(r"^\s*declare\s.*?\scursor\s.*?for\s+", re.IGNORECASE | re.DOTALL)
COPY = re.compile(r"^\s*copy\s+(?:\((?P<query>.*)\)|(?P<table>[^\s(]+)\s*(?:\((?P<columns>[^)]*)\))?)\s+to\s",
                  re.IGNORECASE | re.DOTALL)  # fmt: skip
EXPORT = re.compile(r"^\s*export\s+data\b(?P<how>.*?)\bas\s+(?P<query>\(?\s*(?:select|with)\b.*)$",
                    re.IGNORECASE | re.DOTALL)  # fmt: skip
URI = re.compile(r"\buri\s*=\s*r?(['\"])(.+?)\1", re.IGNORECASE)
READS = re.compile(r"^\s*\(*\s*(?:select|with|create|insert|merge)\b", re.IGNORECASE)
# Our own queries, dbt's, and the rows Metabase samples from every table to learn what is in it.
MACHINERY = re.compile(rf'^{re.escape(OURS)}|"app": "dbt"|^-- Metabase [^\n]*\bcontext: table-rows-sample\b')
WORD = re.compile(r"\w+")
LITERALS = {t for t in TokenType if t.name.endswith("STRING")} | {TokenType.NUMBER}
SHARD = re.compile(r"_\d{8}$")  # BigQuery's way to have a table for every day.
# What BigQuery keeps for 180 days. A script stands next to each of its statements, so it would count twice.
JOBS = """
select to_json_string(struct(
  creation_time, start_time, end_time, user_email, project_id, state, statement_type, query,
  total_bytes_billed, error_result, labels, destination_table
)) from {project}.{region}.INFORMATION_SCHEMA.JOBS
where creation_time >= timestamp_sub(current_timestamp(), interval {days} day)
  and job_type in ('QUERY', 'LOAD') and state = 'DONE' and coalesce(statement_type, '') != 'SCRIPT'
order by creation_time"""
FILLS = re.compile(r"\b(?:insert|merge|copy|update|create)\b", re.IGNORECASE)
ROWLESS = re.compile(r"\s*(?:truncate|delete)\b", re.IGNORECASE)
ZONE = re.compile(r" ([A-Z]{3,5})$")
HOURS = {"UTC": 0, "GMT": 0, "WET": 0, "WEST": 1, "BST": 1, "CET": 1, "CEST": 2, "EET": 2, "EEST": 3}
REFUSED = re.compile(r"permission denied for (?:table|view|materialized view|relation) \"?([^\s\"]+)")


@dataclass
class Asked:
    """One query as it was logged."""

    who: str
    at: str
    sql: str
    database: str = ""
    through: str = ""
    refused: str | None = None  # The table, or nothing when the log doesn't say which of them.
    seconds: float = 0
    bytes: int = 0


@dataclass
class Shown:
    """What one query showed: by table, the columns whose values came out."""

    tables: dict[str, set[str]] = field(default_factory=dict)
    used: dict[str, dict[str, str]] = field(default_factory=dict)  # Of all it names, how it used it.
    into: str | None = None
    exported: bool = False
    file: str | None = None  # Where BigQuery wrote it.


@dataclass
class Read:
    """All that one account read from one table."""

    days: Counter[str] = field(default_factory=Counter)
    first: str = ""
    last: str = ""
    columns: set[str] = field(default_factory=set)
    used: dict[str, str] = field(default_factory=dict)
    through: set[str] = field(default_factory=set)
    copied_to: set[str] = field(default_factory=set)
    exported: int = 0
    refused: int = 0
    seconds: float = 0
    bytes: int = 0


def collect(files: list[Path], graph: Graph, project: Project, own: Iterable[str] = ()) -> dict[str, Any]:
    """The readers of every table. `own` are the accounts pipelines use."""
    reader = _Reader(graph, project)
    found: dict[tuple[str, str], Read] = {}
    unclear, times, delivered = 0, [], []
    heavy: dict[str, dict[str, Any]] = {}
    unsure: set[tuple[str, str]] = set()
    for asked in sorted(_asked(files), key=lambda a: a.at):
        if (
            asked.refused is None
            and EXPORT.search(asked.sql)
            and (shown := reader.shown(asked))
            and shown.file
        ):
            delivered.append({"file": shown.file, "tables": sorted(shown.tables), "at": asked.at})
        if asked.who in own or MACHINERY.search(asked.sql):
            continue
        times.append(asked.at)
        if asked.refused is not None:
            tables = (reader.shown(asked) or Shown()).tables
            if asked.refused:
                tables = [reader.place(asked.refused, asked.database)]
            shown = Shown({at: set() for at in tables if at})
        elif (shown := reader.shown(asked)) is None:
            unclear += 1
            named = set(WORD.findall(asked.sql.lower())) & reader.by_name.keys()
            unsure |= {(asked.who, at) for name in named for at in reader.by_name[name]}
            continue
        if shown.tables and asked.refused is None:
            _weigh(heavy, asked, shown, project.dialect)
        for at, columns in shown.tables.items():
            read = found.setdefault((asked.who, at), Read())
            read.first, read.last = read.first or asked.at, asked.at
            read.through |= {asked.through} - {""}
            if asked.refused is not None:
                read.refused += 1
                continue
            read.days[asked.at[:10]] += 1
            read.columns |= columns
            read.used = shown.used.get(at, {}) | read.used
            read.seconds += asked.seconds
            read.bytes += asked.bytes
            read.exported += shown.exported
            read.copied_to |= {shown.into} - {None}
    personal = personal_columns(graph)
    reads = [_told(who, at, read, personal) for (who, at), read in sorted(found.items())]
    span = {"since": times[0], "until": times[-1]} if times else {}
    queries = sorted(heavy.values(), key=lambda q: (-q.get("bytes", 0), -q["seconds"]))[:MOST]
    return {
        **span, "reads": reads, "queries": queries, "unclear": unclear, "delivered": delivered,
        "unsure": sorted(unsure),
    }  # fmt: skip


def _weigh(heavy: dict[str, dict[str, Any]], asked: Asked, shown: Shown, dialect: str) -> None:
    """Add up the same question asked again, whatever values it asks for."""
    if not (asked.seconds or asked.bytes):
        return
    text = _without_literals(asked.sql, dialect)
    query = heavy.setdefault(
        text, {"sql": text, "who": [], "tables": sorted(shown.tables), "times": 0, "seconds": 0}
    )
    query["who"] = sorted({*query["who"], asked.who})
    query["times"] += 1
    query["seconds"] = round(query["seconds"] + asked.seconds, 3)
    query["last"] = asked.at
    if asked.bytes:
        query["bytes"] = query.get("bytes", 0) + asked.bytes


@functools.lru_cache(maxsize=10_000)
def _without_literals(sql: str, dialect: str) -> str:
    """Its text is shown to people, and what it looks for can be somebody's name."""
    tokens = Dialect.get_or_raise(dialect).tokenize(sql)
    out, end = "", 0
    for token in tokens:
        if token.token_type in LITERALS:
            out, end = out + sql[end : token.start] + "?", token.end + 1
    return " ".join(COMMENTS.sub(" ", out + sql[end:]).split())


def given(graph: Graph) -> list[dict[str, Any]]:
    """Every report and file that can show personal data, and who gets it after that."""
    personal, parents = personal_columns(graph), graph.parents()
    onward: dict[str, list[str]] = {}
    for source, target in graph.edges:
        onward.setdefault(source, []).append(target)
    out = []
    for at, node in graph.nodes.items():
        shows = sorted((p, c["name"]) for p in parents[at] for c in graph.nodes[p]["columns"])
        if node["stage"] == "output" and (found := [list(place) for place in shows if place in personal]):
            out.append({"node": at, "personal": found, "to": sorted(onward.get(at, []))})
    return out


def _told(who: str, at: str, read: Read, personal: set[tuple[str, str]]) -> dict[str, Any]:
    more = {
        "personal": sorted(c for c in read.columns if (at, c) in personal), "through": sorted(read.through),
        "copied_to": sorted(read.copied_to), "exported": read.exported, "refused": read.refused,
        "used": {c: how for c, how in sorted(read.used.items()) if c not in read.columns},
        "seconds": round(read.seconds, 3), "bytes": read.bytes,
    }  # fmt: skip
    return {
        "who": who, "table": at, "columns": sorted(read.columns), "days": dict(read.days),
        "first": read.first, "last": read.last, **{k: v for k, v in more.items() if v},
    }  # fmt: skip


def _records(files: list[Path]) -> Iterator[list[dict[str, Any]]]:
    for path in files:
        with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as lines:
            records: list[dict[str, Any]] = []
            for line in lines:
                if line.strip():
                    try:  # One per line, or all in one list, as `bq` prints them.
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        damaged.add(path)
                        continue
                    records += record if isinstance(record, list) else [record]
        yield records


def _asked(files: list[Path]) -> Iterator[Asked]:
    for records in _records(files):
        if any("error_severity" in r for r in records):
            yield from _postgres(records)
        else:
            yield from _bigquery(records)


def _postgres(records: list[dict[str, Any]]) -> Iterator[Asked]:
    last: dict[str, Asked] = {}  # By session: a query is logged before anybody knows whether it works.
    for r in records:
        if not r.get("user"):
            continue
        message, session = r["message"], r["session_id"]
        if r["error_severity"] in ("ERROR", "FATAL"):
            asked = last.pop(session, None)
            if table := REFUSED.search(message):
                asked = asked or _from_postgres(r, r.get("statement", ""))
                # The message has no schema, but the query does.
                named = re.search(rf"[\w.\"]*\b{re.escape(table[1])}\b", asked.sql)
                asked.refused = named[0] if named else table[1]
                yield asked
        elif logged := LOGGED.match(message):
            if session in last:
                yield last.pop(session)
            last[session] = _from_postgres(r, message[logged.end() :])
            last[session].seconds = float(logged[1] or 0) / 1000
        elif (
            took := TOOK.match(message)
        ) and session in last:  # `log_duration` says it on a line of its own.
            last[session].seconds = float(took[1]) / 1000
    yield from last.values()


def _from_postgres(r: dict[str, Any], sql: str) -> Asked:
    at = datetime.fromtimestamp(_moment(r["timestamp"]), UTC).isoformat(timespec="seconds")
    return Asked(r["user"], at, sql, r.get("dbname", ""), r.get("application_name", ""))


def _bigquery(records: list[dict[str, Any]]) -> Iterator[Asked]:
    for r in records:
        script = r.get("statement_type") == "SCRIPT"  # Its statements are listed as well.
        if not r.get("query") or r.get("state", "DONE") != "DONE" or script:
            continue
        at = str(r["creation_time"]).replace(" UTC", "+00:00")
        at = parse_time(at if re.search(r"[+-]\d\d:\d\d$|Z$", at) else f"{at}+00:00").isoformat(
            timespec="seconds"
        )
        labels = {pair["key"]: pair["value"] for pair in r.get("labels") or []}
        who = r.get("user_email") or "not known"
        asked = Asked(who, at, r["query"], r.get("project_id", ""), labels.get("requestor", ""))
        asked.bytes = int(r.get("total_bytes_billed") or 0)
        if r.get("start_time") and r.get("end_time"):
            start, end = (parse_time(str(r[k]).replace(" UTC", "+00:00")) for k in ("start_time", "end_time"))
            asked.seconds = (end - start).total_seconds()
        if error := r.get("error_result"):
            if "Access Denied" not in str(error):
                continue
            table = re.search(r"Access Denied: Table ([^\s:]+:[^\s:]+)", str(error))
            asked.refused = table[1].replace(":", ".") if table else ""  # A column can be refused as well.
        yield asked


@dataclass
class Write:
    table: str  # As the statement names it, often without its database.
    at: float
    task: tuple[str, str] | None = None  # The pipeline and the task of Airflow that BigQuery has as labels.


def writes(files: list[Path]) -> Iterator[Write]:
    """Every statement that put rows into a table."""
    for records in _records(files):
        for r in records:
            if "error_severity" in r:
                if logged := LOGGED.match(r["message"]):
                    for at in _written(r["message"][logged.end() :], r.get("dbname", "")):
                        yield Write(at, _moment(r["timestamp"]))
            elif r.get("state", "DONE") == "DONE" and not r.get("error_result"):
                labels = {pair["key"]: pair["value"] for pair in r.get("labels") or []}
                task = (labels.get("airflow-dag"), labels.get("airflow-task"))
                into = r.get("destination_table") or {}
                kept = into.get("table_id") and not into["dataset_id"].startswith("_")  # Not an answer.
                named = [
                    table_address(into["project_id"], into["dataset_id"], into["table_id"].partition("$")[0])
                ]
                for at in named if kept else _written(r.get("query") or "", r.get("project_id", "")):
                    yield Write(
                        at, _moment(r.get("start_time") or r["creation_time"]), task if all(task) else None
                    )


def _written(statement: str, database: str) -> list[str]:
    if not FILLS.search(statement):  # Most queries, and quickly told.
        return []
    _, _, tables = describe(statement, database)
    return [] if ROWLESS.match(COMMENTS.sub(" ", statement)) else tables


def _moment(time: str) -> float:
    """Postgres names the zone of its `log_timezone`: 2026-12-22 16:45:26.123 CET."""
    if zone := ZONE.search(time):
        if zone[1] not in HOURS:
            raise ConfigError(f"PipeOPS does not know the time zone {zone[1]}. Set log_timezone to UTC")
        return parse_time(time[: zone.start()]).timestamp() - HOURS[zone[1]] * 3600
    return parse_time(time.replace(" ", "T", 1).replace(" ", "")).timestamp()


class _Reader:
    """Works out what a query showed. The same text always shows the same."""

    def __init__(self, graph: Graph, project: Project):
        self.graph, self.project = graph, project
        self.known: dict[tuple[str, str], Shown | None] = {}
        self.by_name: dict[str, list[str]] = {}
        for at in graph.nodes:
            self.by_name.setdefault(at.rsplit(".", 1)[-1], []).append(at)

    def place(self, name: str, database: str) -> str | None:
        """The table a query means, which often leaves out the database, and sometimes the schema."""
        at = table_address(*name.split("."))
        if at.count(".") == 1:
            at = f"{database.lower()}.{at}"
        elif "." not in at and len(same := self.by_name.get(at, [])) == 1:
            [at] = same
        if at not in self.graph.nodes:
            at = SHARD.sub("_*", at)
        return at if at in self.graph.nodes else None

    def shown(self, asked: Asked) -> Shown | None:
        """None when the query can't be read."""
        key = (asked.database, asked.sql)
        if key not in self.known:
            try:
                self.known[key] = self._read(asked)
            except (SqlglotError, KeyError, ValueError, RecursionError):
                self.known[key] = None
        return self.known[key]

    def _read(self, asked: Asked) -> Shown:
        sql = asked.sql
        while comment := COMMENT.match(sql):
            sql = sql[comment.end() :]
        sql, exported, file = CURSOR.sub("", sql).strip().rstrip(";"), False, None
        if export := EXPORT.match(sql):
            exported, sql, uri = True, export["query"], URI.search(export["how"])
            file = uri_address(uri[2]) if uri else None
        if copy := COPY.match(sql):
            exported = True
            sql = copy["query"] or f"select {copy['columns'] or '*'} from {copy['table']}"
        if not READS.match(sql):
            return Shown()
        tree, into = parse_one(sql, dialect=self.project.dialect), None
        if isinstance(tree, exp.Create | exp.Insert | exp.Merge):
            target = tree.find(exp.Table)
            into = table_of(target) if target else None
            if into and into.count(".") == 1:
                into = f"{asked.database.lower()}.{into}"
            if target and self._ours(target, asked.database):
                return Shown()
            tree = tree.args.get("using") if isinstance(tree, exp.Merge) else tree.expression
            tree = tree.unnest() if isinstance(tree, exp.Subquery) else tree
            if not isinstance(tree, exp.Query):
                return Shown()
        shown = Shown(into=into, exported=exported, file=file)
        here = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
        for table in tree.find_all(exp.Table):
            if (table.db or table.name.lower() not in here) and (at := self._at(table, asked.database)):
                shown.tables[at] = set()
                for part, name in zip(("catalog", "db", "this"), at.split("."), strict=False):
                    table.set(part, exp.to_identifier(name))
        if shown.tables:
            self._columns(tree, shown)
        return shown

    def _at(self, table: exp.Table, database: str) -> str | None:
        return self.place(".".join(p for p in (table.catalog, table.db, table.name) if p), database)

    def _ours(self, table: exp.Table, database: str) -> bool:
        """A table of the platform, or the one dbt builds next to it before it swaps them."""
        name = table_of(table)
        return bool(self.place(name, database) or self.place(re.sub(r"__dbt_\w+$", "", name), database))

    def _columns(self, tree: exp.Expression, shown: Shown) -> None:
        whole = Query(tree.sql(dialect=self.project.dialect), self.project, "")
        order = whole.scope.expression.args.get("order")
        needs = [whole.uses(whole.scope, order, "sort")] if order else []
        needs += [whole.rows(), *(whole.value(i) for i in range(len(whole.names)))]
        for (at, name), how in (item for uses in needs for item in uses.items()):
            if at in shown.tables and name[0] not in f"{ROWS}_":
                shown.used.setdefault(at, {})[name] = "aggregation" if how in CARRIES else how
        for count in list(tree.find_all(exp.Count)):  # How many addresses there are shows none of them.
            count.replace(exp.Count(this=exp.Star()))
        query = Query(tree.sql(dialect=self.project.dialect), self.project, "")
        for i in range(len(query.names)):
            for (at, name), how in query.value(i).items():
                total = how == "aggregation" and NUMBER.search(self.project.types.get(at, {}).get(name, ""))
                if at in shown.tables and how in CARRIES and not total and name[0] not in f"{ROWS}_":
                    shown.tables[at].add(name)  # What starts with _ is a loader's own.
