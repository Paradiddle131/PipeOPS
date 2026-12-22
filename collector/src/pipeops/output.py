"""Write the files the canvas reads: graph.json, and the runs beside it."""

import json
from collections import Counter
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema

from .graph import Graph

SCHEMA_VERSION = "1"
INTERNAL_FIELDS = ("run", "last_success", "address", "source_name")


class ContractError(Exception):
    pass


def document(graph: Graph, platform: str, now: datetime, audience: str) -> dict[str, Any]:
    nodes = [
        {k: v for k, v in node.items() if v is not None and k not in INTERNAL_FIELDS}
        for node in graph.nodes.values()
    ]
    counts = {f"by_{k}": dict(Counter(n[k] for n in nodes)) for k in ("stage", "status", "sensitivity")}
    return {
        "schema_version": SCHEMA_VERSION,
        "platform": platform,
        "generated_at": now.isoformat(),
        "audience": audience,
        "counts": {"nodes": len(nodes), "edges": len(graph.edges), **counts},
        "nodes": nodes,
        "edges": list(graph.edges.values()),
    }


def _head(platform: str, now: datetime, audience: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION, "platform": platform, "generated_at": now.isoformat(),
        "audience": audience,
    }  # fmt: skip


def write_columns(folder: Path, graph: Graph, platform: str, now: datetime, audience: str) -> None:
    """What every column is made of, in columns.json. A page needs it only when someone follows a column."""
    tables: dict[str, dict[str, Any]] = {}
    for table, column, to, name, how in sorted(graph.column_edges):
        tables.setdefault(to, {}).setdefault("from", {}).setdefault(name, []).append([table, column, how])
    for to, name in sorted(graph.column_gaps):
        tables.setdefault(to, {}).setdefault("restricted", []).append(name)
    folder.mkdir(parents=True, exist_ok=True)
    doc = {**_head(platform, now, audience), "tables": tables}
    (folder / "columns.json").write_text(dump(doc, "columns"))


def write_traces(
    folder: Path,
    traces: list[dict[str, Any]],
    late: list[dict[str, Any]],
    platform: str,
    now: datetime,
    audience: str,
) -> None:
    """The list of runs in traces.json and each run in its own file, so a page loads only what it shows."""
    head = _head(platform, now, audience)
    (folder / "traces").mkdir(parents=True, exist_ok=True)
    for old in (folder / "traces").glob("[0-9a-f]" * 32 + ".json"):  # An earlier audience may have seen more.
        old.unlink()
    summaries = [t["summary"] for t in traces]
    (folder / "traces.json").write_text(dump({**head, "traces": summaries, "late": late}, "traces"))
    for trace in traces:
        path = folder / "traces" / f"{trace['summary']['id']}.json"
        path.write_text(dump({**head, **trace}, "traces"))


def schema(name: str = "graph") -> dict[str, Any]:
    return json.loads(files("pipeops").joinpath(f"{name}.schema.json").read_text())


def dump(doc: dict[str, Any], name: str = "graph") -> str:
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    error = jsonschema.exceptions.best_match(
        jsonschema.Draft202012Validator(schema(name)).iter_errors(json.loads(text))
    )
    if error:
        raise ContractError(f"{name} breaks its schema at {error.json_path}: {error.message[:300]}")
    return text
