"""Write graph.json, the one file the canvas reads."""

import json
from collections import Counter
from datetime import datetime
from importlib.resources import files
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
        "column_edges": sorted(graph.column_edges),
    }


def schema() -> dict[str, Any]:
    return json.loads(files("pipeops").joinpath("graph.schema.json").read_text())


def dump(doc: dict[str, Any]) -> str:
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    error = next(jsonschema.Draft202012Validator(schema()).iter_errors(json.loads(text)), None)
    if error:
        raise ContractError(f"the graph breaks its schema at {error.json_path}: {error.message[:300]}")
    return text
