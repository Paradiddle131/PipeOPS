"""Write the files the canvas reads: graph.json, and the runs beside it."""

import json
import threading
from collections import Counter
from collections.abc import Iterable, Set
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema

from .graph import SENSITIVITY, Graph
from .joins import by_table
from .values import personal_columns

SCHEMA_VERSION = "1"
INTERNAL_FIELDS = ("run", "last_success", "kept_at", "address", "source_name", "listed_at", "checked_at")
LISTED = threading.RLock()  # Held while values.json is read and written again.


class ContractError(Exception):
    pass


def replace(path: Path, text: str) -> None:
    """Whole or not at all: someone may be reading it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    part.write_text(text)
    part.replace(path)


def document(graph: Graph, platform: str, now: datetime, audience: str) -> dict[str, Any]:
    joined = by_table(graph)
    nodes = [
        {
            k: v
            for k, v in (node | {"joins": joined.get(at)}).items()
            if v is not None and k not in INTERNAL_FIELDS
        }
        for at, node in graph.nodes.items()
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
    for table, column, to in sorted(graph.column_unsure):
        tables.setdefault(to, {}).setdefault("unsure", []).append([table, column])
    folder.mkdir(parents=True, exist_ok=True)
    doc = {**_head(platform, now, audience), "tables": tables}
    replace(folder / "columns.json", dump(doc, "columns"))


def published(folder: Path, runs: Set[str]) -> list[dict[str, Any]]:
    """What traces.json says of these runs."""
    if not runs:
        return []
    return [s for s in json.loads((folder / "traces.json").read_text())["traces"] if s["id"] in runs]


def write_traces(
    folder: Path,
    traces: list[dict[str, Any]],
    found: dict[str, list[dict[str, Any]]],
    platform: str,
    now: datetime,
    audience: str,
    earlier: Iterable[dict[str, Any]] = (),
) -> None:
    """The list of runs in traces.json and each run in its own file, so a page loads only what it shows.

    `found` is what `add_answers` says of them together. Of all runs written before, only those in `earlier`
    stay: an earlier audience may have seen more.
    """
    head = _head(platform, now, audience)
    summaries = [*(t["summary"] for t in traces), *earlier]
    for trace in traces:
        path = folder / "traces" / f"{trace['summary']['id']}.json"
        if trace["summary"]["status"] == "running" or not _says(path, head, trace):
            replace(path, dump({**head, **trace}, "traces"))
    replace(folder / "traces.json", dump({**head, "traces": summaries, **found}, "traces"))
    ids = {s["id"] for s in summaries}
    for old in (folder / "traces").glob("[0-9a-f]" * 32 + ".json"):
        if old.stem not in ids:
            old.unlink()


def _says(path: Path, head: dict[str, Any], body: dict[str, Any]) -> bool:
    """It is there already, except for the time it was made. Checking a file against its schema is slow."""
    if not path.exists():
        return False
    now = {**head, **json.loads(json.dumps(body))}
    return {**json.loads(path.read_text()), "generated_at": now["generated_at"]} == now


def write_access(folder: Path, access: dict[str, Any], platform: str, now: datetime, audience: str) -> None:
    """Who read what, in access.json. It names colleagues, so it is only for those who may see everything."""
    path = folder / "access.json"
    if audience == max(SENSITIVITY, key=SENSITIVITY.__getitem__):
        replace(path, dump({**_head(platform, now, audience), **access}, "access"))
    else:
        path.unlink(missing_ok=True)  # From an earlier collect, for others.


def write_changes(
    folder: Path, changes: list[dict[str, Any]] | None, platform: str, now: datetime, audience: str
) -> None:
    """What changed the tables, in changes.json. Without a clone (None) there is no file."""
    path = folder / "changes.json"
    if changes is None:
        path.unlink(missing_ok=True)  # From an earlier collect, perhaps for others.
    else:
        replace(path, dump({**_head(platform, now, audience), "changes": changes}, "changes"))


def write_value(folder: Path, found: dict[str, Any], platform: str, now: datetime, audience: str) -> Path:
    """One followed value in its own file, and in the list of them, newest first."""
    head = _head(platform, now, audience)
    path = folder / "values" / f"{found['id']}.json"
    replace(path, dump({**head, **found}, "values"))
    listed = {"id": found["id"], "at": head["generated_at"], **found["asked"]}
    with LISTED:
        others = [v for v in listed_values(folder) if v["id"] != found["id"]]
        replace(folder / "values.json", dump({**head, "values": [listed, *others]}, "values"))
    return path


def listed_values(folder: Path) -> list[dict[str, Any]]:
    path = folder / "values.json"
    return json.loads(path.read_text())["values"] if path.exists() else []


def keep_values(
    folder: Path, graph: Graph, platform: str, now: datetime, audience: str, always: bool = False
) -> None:
    """Keep the values followed earlier, except those that show what today's audience may not see."""
    with LISTED:
        _keep_values(folder, graph, platform, now, audience, always)


def _keep_values(
    folder: Path, graph: Graph, platform: str, now: datetime, audience: str, always: bool
) -> None:
    kept, personal = [], personal_columns(graph)
    for listed in listed_values(folder):
        path = folder / "values" / f"{listed['id']}.json"
        doc = json.loads(path.read_text())
        beside = doc.get("against", {"steps": [], "parted": []})
        tables = [graph.nodes.get(step["table"]) for step in doc["steps"] + beside["steps"]]
        shown = {(s["table"], s["column"]) for s in doc["steps"] if not s.get("personal")}
        shown |= {(s["table"], s["column"]) for s in beside["steps"] if "totals" in s}
        shown |= {(s["table"], name) for s in doc["steps"] for cell in s["cells"] for name in cell["row"]}
        over = doc["asked"].get("over", {})
        shown |= {(doc["asked"]["table"], n) for n in (*doc["asked"]["row"], over.get("column"))}
        for item in beside["parted"]:
            names = {name for cell in item.get("cells", []) for name in cell["row"]}
            shown |= {(item[at], name) for at in ("table", "from") if at in item for name in names}
        same = SENSITIVITY[doc["audience"]] <= SENSITIVITY[audience]
        if same and not shown & personal and all(node and not node.get("restricted") for node in tables):
            kept.append(listed)
        else:
            path.unlink()
    if always or kept or (folder / "values.json").exists():
        replace(folder / "values.json", dump({**_head(platform, now, audience), "values": kept}, "values"))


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
