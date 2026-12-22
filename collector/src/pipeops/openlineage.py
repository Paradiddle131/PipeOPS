"""Read OpenLineage events, one JSON object per line, plain or gzipped."""

import gzip
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .graph import Graph, file_name, table_address, uri_address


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


@dataclass
class Events:
    graph: Graph
    jobs: list[Job]


def _events(files: list[Path]) -> Iterator[dict[str, Any]]:
    for path in files:
        with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as lines:
            for line in lines:
                if line.strip():
                    event = json.loads(line)
                    if "run" in event:  # Job and dataset events describe; only run events observe.
                        yield event


def _facet(item: dict[str, Any], name: str) -> dict[str, Any]:
    return (item.get("facets") or {}).get(name) or {}


def _warehouse_namespaces(files: list[Path], tables: set[str]) -> set[str]:
    """Namespaces that hold tables dbt knows. Elsewhere the same name is another database's table."""
    found = set()
    for event in _events(files):
        for item in event.get("inputs", []) + event.get("outputs", []):
            if table_address(*item["name"].split(".")) in tables:
                found.add(item["namespace"])
    return found


def collect(files: list[Path], known_tables: set[str]) -> Events:
    graph, jobs = Graph(), {}
    home = _warehouse_namespaces(files, known_tables)

    def address(item: dict[str, Any]) -> str:
        if item["namespace"] in home:
            return table_address(*item["name"].split("."))
        return uri_address(f"{item['namespace']}/{item['name']}")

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
        if event.get("eventType") == "START":
            job.start = event["eventTime"]
        else:
            job.end, job.state = event["eventTime"], event.get("eventType")
        if label := (_facet(run, "airflow").get("taskInstance") or {}).get("rendered_map_index"):
            job.label = label
        if message := _facet(run, "errorMessage").get("message"):
            job.error = message[:300]

        inputs = [dataset(i) for i in event.get("inputs", [])]
        outputs = [dataset(o) for o in event.get("outputs", [])]
        job.inputs.update(inputs)
        job.outputs.update(outputs)
        if len(outputs) == 1:
            job.rows = graph.nodes[outputs[0]].get("rows", job.rows)
        for source in inputs:
            for target in outputs:
                graph.link(source, target, ["openlineage"], job=job.root)

        for item in event.get("outputs", []):
            for column, lineage in _facet(item, "columnLineage").get("fields", {}).items():
                for origin in lineage["inputFields"]:
                    how = (origin.get("transformations") or [{}])[0].get("subtype") or "transformation"
                    graph.column_edges.add(
                        (address(origin), origin["field"].lower(), address(item), column.lower(), how.lower())
                    )
        for item in event.get("inputs", []) + event.get("outputs", []):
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
