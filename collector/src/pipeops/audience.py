"""Cut a graph down to what one audience may see.

Confidential: the table stays, with its owner and state; its contents go.
Secret: the table and its name go. Paths through it stay as links marked `restricted`, which don't say
how many steps they hide.
"""

import re
from typing import Any

from .graph import SENSITIVITY, Graph

CONFIDENTIAL_FIELDS = (
    "id", "name", "kind", "stage", "layer", "domain", "owner", "sensitivity", "sensitivity_inherited",
    "status", "upstream_status", "last_run_at", "knowledge", "little_known",
)  # fmt: skip
WITHHELD = "[withheld]"


def level(node: dict[str, Any]) -> str:
    """A label someone gave is their decision. Without one, a table is as strict as what it is built from."""
    label = node["sensitivity"]
    return label if label in SENSITIVITY else node["sensitivity_inherited"]


def for_audience(graph: Graph, clearance: str) -> Graph:
    top = SENSITIVITY[clearance]
    above = {at for at, n in graph.nodes.items() if SENSITIVITY[level(n)] > top}
    secret = {at for at in above if level(graph.nodes[at]) == "secret"}
    names = _names([graph.nodes[at] for at in secret])

    out = Graph()
    for at, node in graph.nodes.items():
        if at in secret:
            continue
        if at in above:
            node = {k: node.get(k) for k in CONFIDENTIAL_FIELDS} | {"restricted": True, "columns": []}
        elif node.get("system") in secret:
            node = {k: v for k, v in node.items() if k != "system"}
        out.nodes[at] = _scrub(node, names)

    children: dict[str, list[str]] = {}
    for source, target in graph.edges:
        children.setdefault(source, []).append(target)
    for (source, target), edge in graph.edges.items():
        if source in secret:
            continue
        if target not in secret:
            out.link(source, target, edge["seen_by"], job=_scrub(edge.get("job"), names))
            continue
        for end in _first_visible(target, children, secret):
            if (source, end) not in graph.edges:
                out.link(source, end, [], restricted=True)
    out.column_edges = {c for c in graph.column_edges if c[0] not in above and c[2] not in above}
    return out


def _first_visible(start: str, children: dict[str, list[str]], secret: set[str]) -> set[str]:
    found, seen, stack = set(), {start}, [start]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in secret:
                found.add(child)
            elif child not in seen:
                seen.add(child)
                stack.append(child)
    return found


def _names(nodes: list[dict[str, Any]]) -> re.Pattern[str] | None:
    """Text such as a neighbour's description or error message may still mention a secret table."""
    names = {str(n[k]) for n in nodes for k in ("id", "dbt_id", "name") if n.get(k)}
    if not names:
        return None
    longest_first = sorted(names, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, longest_first)) + r")(?!\w)", re.IGNORECASE)


def _scrub(value: Any, names: re.Pattern[str] | None, field: str = "") -> Any:
    if names is None or field in ("id", "name", "dbt_id"):  # A visible table keeps its own name.
        return value
    if isinstance(value, str):
        return names.sub(WITHHELD, value)
    if isinstance(value, dict):
        return {k: _scrub(v, names, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, names) for v in value]
    return value
