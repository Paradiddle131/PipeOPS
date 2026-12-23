"""Read OpenLineage events, one JSON object per line, plain or gzipped."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC
from pathlib import Path
from typing import Any

from .files import documents
from .graph import Graph, file_name, parse_time, table_address, uri_address


@dataclass
class Job:
    """One run of one job."""

    run_id: str
    name: str
    root: str
    integration: str | None
    label: str | None = None  # which one of a mapped task's copies
    start: str = ""
    end: str | None = None
    state: str | None = None
    error: str | None = None
    inputs: set[str] = field(default_factory=set)
    outputs: set[str] = field(default_factory=set)
    rows: int | None = None
    facets: dict[str, Any] = field(default_factory=dict)  # of the job and the run together
    source: str = "openlineage"
    by_hand: str | None = None  # What it was before someone changed what its tool says about it.


@dataclass
class Events:
    graph: Graph
    jobs: list[Job]


def _events(files: list[Path]) -> Iterator[dict[str, Any]]:
    for event in documents(files, _about):
        if "run" in event:  # Events about jobs and datasets describe, not observe.
            at = parse_time(event["eventTime"]).astimezone(UTC).isoformat().replace("+00:00", "Z")
            lists = {side: event.get(side) or [] for side in ("inputs", "outputs")}
            yield {**event, "eventTime": at, **lists}


def _about(event: dict[str, Any]) -> tuple[Any, Any]:
    job = event.get("job", {})
    return (job.get("namespace"), job.get("name")), event.get("run", {}).get("runId")


def _facet(item: dict[str, Any], name: str) -> dict[str, Any]:
    return (item.get("facets") or {}).get(name) or {}


def _same_tables(files: list[Path], tables: set[str]) -> tuple[set[str], dict[tuple[str, str], str]]:
    """Namespaces that hold tables dbt knows, and files that are such a table under another name.

    Elsewhere the same name is another database's table. A symlink may leave out the database.
    """
    home, same = set(), {}
    short: dict[str, list[str]] = {}
    for table in tables:
        short.setdefault(".".join(table.split(".")[-2:]), []).append(table)
    for event in _events(files):
        for item in event["inputs"] + event["outputs"]:
            if table_address(*item["name"].split(".")) in tables:
                home.add(item["namespace"])
                continue
            for link in _facet(item, "symlinks").get("identifiers", []):
                name = table_address(*link["name"].split("."))
                fits = [name] if name in tables else short.get(name, [])
                if len(fits) == 1:
                    same[item["namespace"], item["name"]] = fits[0]
    return home, same


def collect(files: list[Path], known_tables: set[str]) -> Events:
    graph, jobs = Graph(), {}
    home, same = _same_tables(files, known_tables)

    def address(item: dict[str, Any]) -> str:
        if table := same.get((item["namespace"], item["name"])):
            return table
        if item["namespace"] in home:
            return table_address(*item["name"].split("."))
        return uri_address(f"{item['namespace']}/{item['name'].lstrip('/')}")

    def dataset(item: dict[str, Any]) -> str:
        at = address(item)
        name = file_name(item["name"])
        if name == item["name"] and name.count(".") == 2:  # database.schema.table
            name = name.split(".")[-1]
        node = graph.nodes.setdefault(at, {"id": at, "name": name, "columns": [], "seen_by": ["openlineage"]})
        if fields := _facet(item, "schema").get("fields"):
            node["columns"] = [{"name": f["name"].lower(), "type": f.get("type")} for f in fields]
        if text := _facet(item, "documentation").get("description"):
            node["description"] = text
        rows = ((item.get("outputFacets") or {}).get("outputStatistics") or {}).get("rowCount")
        if rows is not None:
            node["rows"] = rows
        return at

    for event in _events(files):
        run, info = event["run"], event["job"]
        root = (_facet(run, "parent").get("root") or {}).get("job") or {}
        job = jobs.setdefault(
            run["runId"],
            Job(
                run["runId"],
                info["name"],
                root.get("name") or info["name"],
                _facet(info, "jobType").get("integration"),
            ),
        )
        job.facets |= (info.get("facets") or {}) | (run.get("facets") or {})
        what, at = event.get("eventType"), event["eventTime"]
        if what in ("START", "RUNNING", "OTHER"):  # Any of them can arrive after the end.
            job.start = min(job.start or at, at, key=parse_time)
        elif not job.end or parse_time(at) >= parse_time(job.end):
            job.end, job.state = at, "FAIL" if what == "ABORT" else what
            job.start = job.start or job.end  # Some scripts only say what they did once it is done.
        if label := (_facet(run, "airflow").get("taskInstance") or {}).get("rendered_map_index"):
            job.label = label
        if message := _facet(run, "errorMessage").get("message"):
            job.error = message[:300]

        inputs = [dataset(i) for i in event["inputs"]]
        outputs = [dataset(o) for o in event["outputs"]]
        job.inputs.update(inputs)
        job.outputs.update(outputs)
        if len(outputs) == 1:
            job.rows = graph.nodes[outputs[0]].get("rows", job.rows)
        for source in inputs:
            for target in outputs:
                graph.link(source, target, ["openlineage"], job=job.root)

        for item in event["outputs"]:
            for column, lineage in _facet(item, "columnLineage").get("fields", {}).items():
                for origin in lineage["inputFields"]:
                    how = (origin.get("transformations") or [{}])[0].get("subtype") or "transformation"
                    graph.column_edges.add(
                        (address(origin), origin["field"].lower(), address(item), column.lower(), how.lower())
                    )
        for item in event["inputs"] + event["outputs"]:
            # dbt's wrapper names a table's exposures in a facet, not as datasets.
            for exposure in _facet(item, "dbt_exposures").get("exposures", []):
                if key := exposure.get("unique_id"):
                    graph.nodes.setdefault(
                        key,
                        {
                            "id": key,
                            "name": exposure.get("label") or exposure["name"],
                            "kind": exposure.get("type"),
                            "columns": [],
                            "seen_by": ["openlineage"],
                        },
                    )
                    graph.link(address(item), key, ["openlineage"])
    return Events(graph, sorted(jobs.values(), key=lambda j: j.start))
