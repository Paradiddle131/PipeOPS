"""The graph every collector returns and the merge combines."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

SENSITIVITY = {"public": 0, "internal": 1, "confidential": 2, "secret": 3}

ColumnEdge = tuple[str, str, str, str]  # from table, from column, to table, to column


@dataclass
class Graph:
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    edges: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    column_edges: set[ColumnEdge] = field(default_factory=set)

    def link(self, source: str, target: str, seen_by: list[str], **extra: Any) -> None:
        """Add an edge, or add to what is known about it. A table that reads itself is not lineage."""
        if source == target:
            return
        edge = self.edges.setdefault((source, target), {"from": source, "to": target, "seen_by": []})
        edge.update({k: v for k, v in extra.items() if v is not None})
        edge["seen_by"] += [s for s in seen_by if s not in edge["seen_by"]]

    def parents(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {n: [] for n in self.nodes}
        for source, target in self.edges:
            found[target].append(source)
        return found


def table_address(*parts: str | None) -> str:
    """The id of a table: database.schema.table, the same in every tool."""
    return ".".join(p.strip('"`').lower() for p in parts if p)


def uri_address(uri: str) -> str:
    return uri.rstrip("/").lower()


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
