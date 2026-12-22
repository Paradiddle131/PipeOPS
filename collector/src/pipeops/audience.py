"""Cut a graph down to what one audience may see.

Confidential: the table stays, with its owner and state; its contents go.
Secret: the table and its name go. Paths through it stay as links marked `restricted`, which don't say
how many steps they hide.
"""

import re
from typing import Any

from .graph import SENSITIVITY, Graph
from .traces import summarise

CONFIDENTIAL_FIELDS = (
    "id", "name", "kind", "stage", "layer", "domain", "owner", "sensitivity", "sensitivity_inherited",
    "status", "upstream_status", "last_run_at", "knowledge", "little_known", "stand_in",
)  # fmt: skip
CONFIDENTIAL_SPAN_FIELDS = (
    "id", "parent", "name", "step", "kind", "tool", "worker", "status", "queued_at", "start", "end", "reads",
    "writes", "checks", "after", "seen_by",
)  # fmt: skip
SIDES = ("reads", "writes", "checks")
WITHHELD = "[withheld]"


def level(node: dict[str, Any]) -> str:
    """A label someone gave is their decision. Without one, a table is as strict as what it is built from."""
    label = node["sensitivity"]
    return label if label in SENSITIVITY else node["sensitivity_inherited"]


def for_audience(graph: Graph, clearance: str) -> Graph:
    above, secret, names = _withheld(graph, clearance)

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
    into = {e for e in graph.column_edges if e[2] not in above}
    out.column_edges = {e for e in into if e[0] not in above}
    out.column_gaps = {e[2:4] for e in into - out.column_edges}
    for at, name in out.column_gaps:  # A formula names the columns it is made of.
        out.nodes[at]["columns"] = [
            {k: v for k, v in c.items() if k != "formula" or c["name"] != name}
            for c in out.nodes[at]["columns"]
        ]
    return out


def above_clearance(graph: Graph, clearance: str) -> set[str]:
    """The tables this audience may not open."""
    return {at for at, n in graph.nodes.items() if SENSITIVITY[level(n)] > SENSITIVITY[clearance]}


def _withheld(graph: Graph, clearance: str) -> tuple[set[str], set[str], re.Pattern[str] | None]:
    """The tables this audience may not open, those it may not know about, and the names to cut from text."""
    above = above_clearance(graph, clearance)
    secret = {at for at in above if level(graph.nodes[at]) == "secret"}
    return above, secret, _names([graph.nodes[at] for at in secret])


def traces_for_audience(traces: list[dict[str, Any]], graph: Graph, clearance: str) -> list[dict[str, Any]]:
    """Cut the runs like the graph they belong to. `graph` is the full one."""
    above, secret, names = _withheld(graph, clearance)
    if not above:
        return traces
    kept = [(t, _visible_spans(t["spans"], above, secret)) for t in traces]
    shown = {(t["summary"]["id"], s["id"]) for t, spans in kept for s in spans}
    out = []
    for trace, spans in kept:
        about = {k: v for k, v in trace["summary"].items() if k in ("id", "data_from", "data_to", "trigger")}
        for span in spans:
            links = [x for x in span.get("after", []) if (x.get("trace", about["id"]), x["span"]) in shown]
            if len(links) < len(span.get("after", [])):
                links.append({"why": "data", "restricted": True})
            if links:
                span["after"] = links
        touched = {at for s in trace["spans"] for side in SIDES for at in s.get(side, [])}
        if not spans or (touched and touched <= secret):
            continue
        cut = summarise(about, _scrub(spans, names, "spans"))
        if len(spans) < len(trace["spans"]):
            cut["summary"]["restricted"] = True
        out.append(cut)
    return out


def _visible_spans(spans: list[dict[str, Any]], above: set[str], secret: set[str]) -> list[dict[str, Any]]:
    gone, inside, out = set(), set(), []
    for span in spans:  # Parents come first, so a span also gets the rules of the one it is in.
        reads, writes, checks = (set(span.get(side, [])) for side in SIDES)
        if span.get("parent") in gone or (writes or reads | checks) & secret:
            gone.add(span["id"])
            continue
        if (reads | writes | checks) & above or span.get("parent") in inside:
            inside.add(span["id"])
            span = {k: v for k, v in span.items() if k in CONFIDENTIAL_SPAN_FIELDS} | {"restricted": True}
            if left := sorted(reads - secret):
                span["reads"] = left
            else:
                span.pop("reads", None)
            if span["kind"] in ("test", "query"):  # Named after the column it checks, or after its SQL.
                span |= {"name": span["kind"], "step": f"{span['step'].rsplit('/', 1)[0]}/{span['kind']}"}
        if "tail" in span.get("log", {}):  # A log can hold any value the step came across.
            span = span | {"log": {k: v for k, v in span["log"].items() if k != "tail"}}
        out.append(dict(span))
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
    if field in SIDES:  # Ids of tables that were left in.
        return value
    if isinstance(value, list):
        return [_scrub(v, names) for v in value]
    return value
