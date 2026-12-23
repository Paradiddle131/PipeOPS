"""Combine what each source reported into one graph, matched on the address of the table or file."""

import copy
from typing import Any

from . import metrics
from .config import Config
from .graph import ConfigError, Graph, file_name, find, uri_address
from .openlineage import Events

EMPTY = (None, [], "", {})


def collect_config(config: Config, known: set[str]) -> Graph:
    """The hand-written systems and consumers."""
    graph = Graph()
    for prefix, entries, stage, links in (
        ("system", config.systems, "source", "feeds"),
        ("consumer", config.consumers, "output", "reads"),
    ):
        for entry in entries:
            at = f"{prefix}:{entry['id']}"
            details = {k: v for k, v in entry.items() if k not in ("id", "account", links)}
            graph.nodes[at] = {
                "id": at, "kind": "unknown", "stage": stage, "layer": prefix, "columns": [],
                "seen_by": ["yaml"], **details,
            }  # fmt: skip
            for reference in entry.get(links, []):
                if metrics.is_reference(reference):
                    continue
                file = uri_address(reference)
                if (
                    stage == "output" and "://" in reference and file not in known
                ):  # No run has written it yet.
                    name = file_name(file.replace("<date>", ""))
                    about = {"id": file, "name": name, "kind": "dataset", "stage": "output", "columns": []}
                    graph.nodes[file] = about | {"seen_by": ["yaml"]}
                other = find(reference, known | graph.nodes.keys(), at)
                graph.link(*((at, other) if stage == "source" else (other, at)), ["yaml"])
    return graph


def _same_outputs(declared: Graph, found: Graph) -> dict[str, str]:
    """Dashboards that dbt declares and a dashboard tool reports: the same link, or name and a table."""
    outputs = {at: n for at, n in declared.nodes.items() if n["stage"] == "output"}
    reads, declared_reads = found.parents(), declared.parents()
    same = {}
    for at, node in found.nodes.items():
        for known, other in outputs.items() if node.get("tool") else ():
            linked = node.get("url") and node["url"].rstrip("/") == (other.get("url") or "").rstrip("/")
            named = node["name"].casefold() == other["name"].casefold()
            if linked or (named and set(reads[at]) & set(declared_reads[known])):
                same[at] = known
    return same


def merge(dbt: Graph, events: Events, config: Config, found: Graph | None = None) -> Graph:
    """`found` is what DataHub's and Power BI's files say."""
    out, found = Graph(), found or Graph()
    # dbt-ol names an exposure by its dbt id; the dbt reader may have placed it at its delivery address.
    alias = {n["dbt_id"]: at for at, n in dbt.nodes.items() if n.get("dbt_id")}

    alias |= _same_outputs(dbt, found)
    alias |= {
        uri_address(s["address"]): f"system:{s['id']}"
        for s in config.systems
        if uri_address(s.get("address", "")) in found.nodes
    }

    def place(at: str) -> str:
        return alias.get(at, at)

    known = set(dbt.nodes) | {place(at) for at in [*events.graph.nodes, *found.nodes]} | set(alias)
    written = collect_config(config, known)
    known |= written.nodes.keys()

    # The first source to report a field wins, so this order is the precedence.
    for part in (written, dbt, found, events.graph):
        for at, node in part.nodes.items():
            target = out.nodes.setdefault(place(at), {"id": place(at), "columns": [], "seen_by": []})
            target["seen_by"] += [s for s in node["seen_by"] if s not in target["seen_by"]]
            for key, value in node.items():
                if target.get(key) in EMPTY and value not in EMPTY:
                    target[key] = copy.deepcopy(value)
    for node in out.nodes.values():
        for inner in node.get("parts", []):
            if "tables" in inner:
                inner["tables"] = sorted({place(at) for at in inner["tables"]})
    for part in (dbt, events.graph, found, written):
        for (source, target), edge in part.edges.items():
            out.link(place(source), place(target), edge["seen_by"], job=edge.get("job"))

    for reference, why in config.stand_ins.items():
        out.nodes[place(find(reference, known, "stand_ins"))]["stand_in"] = why

    _place_undeclared(out)
    # The column facet also names a query's own subqueries as tables; those lead nowhere.
    seen = events.graph.column_edges | found.column_edges | dbt.column_edges
    columns = {(place(a), b, place(c), *rest) for a, b, c, *rest in seen}
    out.column_edges = {c for c in columns if c[0] in out.nodes and c[2] in out.nodes}
    unsure = {(place(a), column, place(b)) for a, column, b in found.column_unsure}
    out.column_unsure = {u for u in unsure if u[0] in out.nodes and u[2] in out.nodes}
    _show_metrics(out, dbt.metrics, config)
    return out


def _show_metrics(graph: Graph, known: dict[str, metrics.Metric], config: Config) -> None:
    for consumer in config.consumers:
        named = [r for r in consumer.get("reads", []) if metrics.is_reference(r)]
        if wrong := [r for r in named if r != metrics.ALL and r not in known]:
            raise ConfigError(f"consumer:{consumer['id']}: dbt has no {wrong[0]}")
        if named:
            asked = known.values() if metrics.ALL in named else [known[r] for r in named]
            metrics.show(graph, f"consumer:{consumer['id']}", asked, "yaml")
    metrics.add_unread(graph, known)


def _place_undeclared(graph: Graph) -> None:
    """A dataset that only a run mentions belongs to a declared system, or is something nobody declared."""
    systems = {uri_address(n["address"]): at for at, n in graph.nodes.items() if n.get("address")}
    read = {source for source, target in graph.edges if not target.startswith("consumer:")}
    for at, node in list(graph.nodes.items()):
        if not {"dbt", "yaml", "datahub", "powerbi"}.isdisjoint(node["seen_by"]):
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
