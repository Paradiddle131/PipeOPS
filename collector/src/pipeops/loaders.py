"""Which task fills a table that dbt only reads.

Certain are the assets a task declares, the writes traced inside a task, and the labels Airflow gives its
BigQuery jobs. The time of a write, names and the order of tasks only suggest a line for pipeops.yml:
where the real loader was unknown, they pointed at another task just as readily.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .files import documents
from .graph import Graph, parse_time, table_address, uri_address
from .openlineage import Job
from .reads import Write
from .traces import Spans, airflow_key, task_names

IN_DATABASE = ("postgres", "postgresql", "redshift", "mysql", "mssql", "trino", "snowflake", "duckdb")
FAILED = ("FAIL", "BLOCKED")
LOADS = set("copy download el extract fetch import ingest ingestion land load pull replicate sync".split())
OFTEN = 3  # Runs in which a task was busy when the table was written.


def landed(graph: Graph) -> set[str]:
    """Tables that dbt reads and does not build."""
    return {at for at, node in graph.nodes.items() if (node.get("dbt_id") or "").startswith("source.")}


def connect(jobs: list[Job], graph: Graph, records: list[Path], written: list[Write], spans: Spans) -> None:
    """Add these tables to the outputs of the tasks that surely fill them."""
    tables, tasks = landed(graph), [job for job in jobs if _task(job)]
    for job, at in (*_declared(tasks, records, tables), *_traced(tasks, spans), *_labelled(tasks, written)):
        if at in tables:
            job.outputs.add(at)
    usual = defaultdict(set)
    for job in tasks:
        usual[name(job)] |= job.outputs & tables
    for job in tasks:  # One that failed may not have got as far as writing.
        if job.state in FAILED and not job.outputs:
            job.outputs |= usual[name(job)]


def name(job: Job) -> str:
    """As pipeops.yml says it."""
    return f"{job.name}[{job.label}]" if job.label else job.name


def _task(job: Job) -> str | None:
    return ((job.facets.get("airflow") or {}).get("task") or {}).get("task_id")


def _declared(tasks: list[Job], records: list[Path], tables: set[str]) -> Iterator[tuple[Job, str]]:
    fills = defaultdict(set)
    for saved in documents(records):
        for asset in saved.get("assets", []):
            if at := _address(asset["uri"], tables):
                for producer in asset["producers"]:
                    fills[tuple(producer)].add(at)
    for job in tasks:
        for at in fills.get((job.root, _task(job)), ()):
            yield job, at


def _address(uri: str, tables: set[str]) -> str | None:
    parts = urlsplit(uri)
    if parts.scheme == "bigquery":
        at = table_address(parts.netloc, *parts.path.split("/"))
    elif parts.scheme in IN_DATABASE:
        at = table_address(*parts.path.split("/")[-3:])
    else:
        at = uri_address(uri)
    if at in tables:
        return at
    same = [t for t in tables if t.split(".", 1)[-1] == at]  # Many just call it schema.table.
    return same[0] if len(same) == 1 and "." in at else None


def _traced(tasks: list[Job], spans: Spans) -> Iterator[tuple[Job, str]]:
    known = {airflow_key(job): job for job in tasks}
    for span in spans.values():
        above = span
        while above and above["key"] not in known:
            above = spans.get(above.get("parent"))
        for at in span.get("writes", []) if above else ():
            yield known[above["key"]], at


def _labelled(tasks: list[Job], written: list[Write]) -> Iterator[tuple[Job, str]]:
    """BigQuery's list says which task started a job, but not in which run or which copy of it."""
    alike = defaultdict(list)
    for job in tasks:
        alike[job.root.lower(), _task(job).lower().replace(".", "-")].append(job)
    for write in written:
        busy = [job for job in alike.get(write.task, ()) if _busy(job, write.at)]
        if len(busy) == 1:
            yield busy[0], write.table


def _busy(job: Job, at: float) -> bool:
    return bool(job.start and job.end) and _seconds(job.start) <= at <= _seconds(job.end)


def _seconds(time: str) -> float:
    return parse_time(time).timestamp()


def suggest(graph: Graph, jobs: list[Job], runs: list[dict[str, Any]], written: list[Write]) -> None:
    """Tell each of these tables without a known loader which task probably is it, and why."""
    filled = {at for job in jobs for at in job.outputs}
    tables = landed(graph)
    open_ = tables - filled
    tasks = [job for job in jobs if _task(job) and not _waits(job)] if open_ else []
    if not tasks:
        return
    builders, before = _builders(graph, runs, open_), _before(tasks)
    dbt = {task for found in builders.values() for task in found}
    dbt |= {job.name for job in tasks if job.facets["airflow"].get("taskInstance", {}).get("runs_dbt")}
    copied = {job.name for job in tasks if job.label}
    by_name = defaultdict(list)
    for job in tasks:
        if job.name not in dbt and (job.label or job.name not in copied):  # Else it never got its copies.
            by_name[name(job)].append(job)
    times = [_seconds(at) for found in by_name.values() for job in found for at in (job.start, job.end) if at]
    moments = defaultdict(list)
    for write in written:
        if min(times, default=0) <= write.at <= max(times, default=0):  # Before and after, no task is known.
            moments[write.table].append(write.at)
    for at in open_:
        above = {n for task in builders.get(at, ()) for n in before(task)}
        others = {n for n in by_name if any(_same_name(n, t) for t in tables - {at})}
        free = {n: found for n, found in by_name.items() if n not in others}
        near = [n for n, found in free.items() if found[0].name in above]
        for why, found in (
            ("time", _at_that_time(free, _placed(at, moments))),
            ("name", [n for n in near if _same_name(n, at)]),
            ("order", [n for n in near if _loads(n)]),
        ):
            if len(found) == 1:
                graph.nodes[at]["loader"] = {"task": found[0], "why": why}
                break


def _waits(job: Job) -> bool:
    return "Sensor" in (job.facets["airflow"]["task"].get("operator_class") or "")


def _placed(at: str, moments: dict[str, list[float]]) -> list[float]:
    return moments.get(at) or moments.get(at.split(".", 1)[-1]) or []


def _at_that_time(tasks: dict[str, list[Job]], times: list[float]) -> list[str]:
    """Tasks that were busy at every one of these moments, in enough runs."""
    found = []
    for known, jobs in tasks.items():
        hits = [{job.run_id for job in jobs if _busy(job, at)} for at in times]
        if hits and all(hits) and len(set().union(*hits)) >= OFTEN:
            found.append(known)
    return found


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w and w not in LOADS | {"raw", "to"}]


def _same_name(task: str, at: str) -> bool:
    """`extract[shop.orders]` or `load_shop_orders` for the table shop_orders."""
    called = re.search(r"\[(.+)\]$", task) or re.search(r"([^.]+)$", task)
    return bool(called) and bool(_words(called[1])) and _words(called[1]) == _words(at.rsplit(".", 1)[-1])


def _loads(task: str) -> bool:
    return bool(LOADS & set(re.split(r"[^a-z0-9]+", task.partition(".")[2].lower())))


def _before(tasks: list[Job]) -> Any:
    needs = {job.name: task_names(job.facets["airflow"]["task"].get("upstream_task_ids")) for job in tasks}

    def before(task: str) -> set[str]:
        found, left = set(), [task]
        while left:
            at = left.pop()
            for above in (f"{at.partition('.')[0]}.{n}" for n in needs.get(at, ())):
                if above not in found:
                    found.add(above)
                    left.append(above)
        return found

    return before


def _builders(graph: Graph, runs: list[dict[str, Any]], tables: Iterable[str]) -> dict[str, set[str]]:
    """For each table, the tasks in which something was built from it."""
    readers, found = defaultdict(set), defaultdict(set)
    for source, target in graph.edges:
        if source in tables:
            readers[target].add(source)
    for run in runs:
        spans = {span["id"]: span for span in run["spans"]}
        for span in run["spans"]:
            for at in readers.keys() & set(span.get("writes", [])):
                task = span
                while task and task["kind"] != "task":
                    task = spans.get(task.get("parent"))
                if task:
                    for source in readers[at]:
                        found[source].add(f"{run['spans'][0]['name']}.{task['name']}")
    return found


def lines(graph: Graph) -> list[str]:
    """What to add to pipeops.yml, one line for each task."""
    fills = defaultdict(list)
    for at, node in sorted(graph.nodes.items()):
        if loader := node.get("loader"):
            fills[loader["task"]].append(at)
    return [f'  - {{task: "{task}", writes: [{", ".join(tables)}]}}' for task, tables in fills.items()]
