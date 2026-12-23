"""Find tables and reports that show more than their own label admits.

Built from something confidential does not mean it shows anything confidential: most of what is made from a
strict table only counts or filters it. So this follows single columns, and speaks up only when the values
themselves arrive.
"""

from collections import defaultdict
from typing import Any

from .graph import NUMBER, ROWS, SENSITIVITY, Graph

Place = tuple[str, str]  # table, column


def check(graph: Graph) -> None:
    """Put `carries` on every table or report that shows values stricter than its label."""
    into: dict[Place, list[Place]] = defaultdict(list)
    types = {(at, c["name"]): c.get("type") or "" for at, n in graph.nodes.items() for c in n["columns"]}
    for source, name, to, column, how in graph.column_edges:
        if ROWS in (name, column):
            continue
        # The highest or the last text of a group is still somebody's text; a sum is not.
        kept = how == "aggregation" and types.get((to, column)) and not NUMBER.search(types[to, column])
        if kept or how in ("identity", "transformation"):
            into[to, column].append((source, name))
    parents = graph.parents()
    for at, node in graph.nodes.items():
        if node["sensitivity"] not in SENSITIVITY or node["sensitivity"] == "secret":
            continue
        if any("metric" in part for part in node.get("parts") or []):  # Only sums, and what they go by.
            places = sorted({e[2:4] for e in graph.column_edges if e[2] == at})
        else:
            shows = [at] if node["columns"] else parents[at]  # A report shows the tables it reads.
            places = [(table, c["name"]) for table in shows for c in graph.nodes[table]["columns"]]
        found = []
        for place in places:
            if origins := _stricter(graph, into, place, node["sensitivity"], itself=at):
                found.append(max(origins, key=lambda f: SENSITIVITY[f["level"]]))
        if found:
            node["carries"] = sorted(found, key=lambda f: -SENSITIVITY[f["level"]])


def _stricter(
    graph: Graph, into: dict[Place, list[Place]], start: Place, than: str, itself: str
) -> list[dict[str, Any]]:
    """The nearest stricter tables a column gets its values from, and stricter ones behind those."""
    found, seen, stack = [], set(), [(start, than)]
    while stack:
        (at, name), limit = stack.pop()
        if (at, name, limit) in seen:
            continue
        seen.add((at, name, limit))
        label = graph.nodes[at]["sensitivity"]
        if at != itself and SENSITIVITY.get(label, 0) > SENSITIVITY[limit] and _strict(graph.nodes[at], name):
            limit = label
            found.append({"table": start[0], "column": start[1], "from": [at, name], "level": label})
        stack += [(place, limit) for place in into[at, name]]
    return found


def _strict(node: dict[str, Any], column: str) -> bool:
    """Where somebody marked the personal columns, those are why the table is strict."""
    marked = {c["name"] for c in node["columns"] if c.get("pii")}
    return not marked or column in marked
