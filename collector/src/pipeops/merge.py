"""Combine what each source reported into one graph, matched on the address of the table or file."""

import copy
from typing import Any

from .config import Config, ConfigError
from .graph import Graph, table_address, uri_address
from .openlineage import Events

EMPTY = (None, [], "", {})


def collect_config(config: Config, known: set[str]) -> Graph:
    """The hand-written systems and consumers. `ds:schema.table` names a table without its database."""

    def resolve(reference: str, owner: str) -> str:
        if not reference.startswith("ds:"):
            at = reference if reference in known else uri_address(reference)
        else:
            at = table_address(*reference[3:].split("."))
            matches = [k for k in known if k == at or k.split(".", 1)[-1] == at]
            if len(matches) > 1:
                raise ConfigError(
                    f"{owner}: {reference} matches several tables: {', '.join(sorted(matches))}"
                )
            at = matches[0] if matches else at
        if at not in known:
            raise ConfigError(f"{owner}: nothing in the platform is called {reference}")
        return at

    graph = Graph()
    for prefix, entries, stage, links in (
        ("system", config.systems, "source", "feeds"),
        ("consumer", config.consumers, "output", "reads"),
    ):
        for entry in entries:
            at = f"{prefix}:{entry['id']}"
            details = {k: v for k, v in entry.items() if k not in ("id", links)}
            graph.nodes[at] = {
                "id": at, "kind": "unknown", "stage": stage, "layer": prefix, "columns": [],
                "seen_by": ["yaml"], **details,
            }  # fmt: skip
            for reference in entry.get(links, []):
                other = resolve(reference, at)
                graph.link(*((at, other) if stage == "source" else (other, at)), ["yaml"])
    return graph


def merge(dbt: Graph, events: Events, config: Config) -> Graph:
    out = Graph()
    # dbt-ol names an exposure by its dbt id; the dbt reader may have placed it at its delivery address.
    alias = {n["dbt_id"]: at for at, n in dbt.nodes.items() if n.get("dbt_id")}

    def place(at: str) -> str:
        return alias.get(at, at)

    known = set(dbt.nodes) | {place(at) for at in events.graph.nodes} | set(alias)
    written = collect_config(config, known)

    # The first source to report a field wins, so this order is the precedence.
    for part in (written, dbt, events.graph):
        for at, node in part.nodes.items():
            target = out.nodes.setdefault(place(at), {"id": place(at), "columns": [], "seen_by": []})
            target["seen_by"] += [s for s in node["seen_by"] if s not in target["seen_by"]]
            for key, value in node.items():
                if target.get(key) in EMPTY and value not in EMPTY:
                    target[key] = copy.deepcopy(value)
    for part in (dbt, events.graph, written):
        for (source, target), edge in part.edges.items():
            out.link(place(source), place(target), edge["seen_by"], job=edge.get("job"))

    _place_undeclared(out)
    # The column facet also names a query's own subqueries as tables; those lead nowhere.
    out.column_edges = {c for c in events.graph.column_edges if c[0] in out.nodes and c[2] in out.nodes}
    return out


def _place_undeclared(graph: Graph) -> None:
    """A dataset only OpenLineage saw belongs to a declared system, or is something nobody declared."""
    systems = {uri_address(n["address"]): at for at, n in graph.nodes.items() if n.get("address")}
    read = {source for source, _ in graph.edges}
    for at, node in list(graph.nodes.items()):
        if node["seen_by"] != ["openlineage"]:
            continue
        details: dict[str, Any] = {"kind": node.get("kind") or "dataset"}
        details["stage"], details["layer"] = (
            ("source", "system dataset") if at in read else ("output", "undeclared")
        )
        homes = [a for a in systems if at == a or at.startswith(a + "/")]
        if homes:
            system = systems[max(homes, key=len)]
            inherited = ("owner", "sensitivity", "knowledge")
            details |= {k: graph.nodes[system][k] for k in inherited if graph.nodes[system].get(k)}
            details["system"] = system
            graph.link(system, at, ["yaml"])
        node.update(details)
