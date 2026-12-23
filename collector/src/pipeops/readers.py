"""Put on the map who reads the warehouse without anybody having declared it, and what nobody reads.

Works from what `reads` found in the query log. An account is explained when `pipeops.yml` gives it to a
consumer, or when a known dashboard of the same tool reads the same table. What is left is a reader that
somebody should know about before they change the table.
"""

from typing import Any

from .config import Config
from .graph import Graph, file_name, parse_time

LONG_ENOUGH_DAYS = 7  # A shorter log says little about tables that are read once a week.


def add(graph: Graph, access: dict[str, Any], config: Config) -> None:
    unsure = set(access.pop("unsure", []))
    for delivery in access.pop("delivered", []):
        _file(graph, delivery)
    mark_unknown_ends(graph)
    if "since" not in access:
        return
    span = parse_time(access["until"]) - parse_time(access["since"])
    owners = {who.lower(): at for at, who in accounts(config).items()}
    shown = _shown_by_tool(graph)
    counted: dict[str, int] = {}
    for read in access["reads"]:
        if not (count := sum(read["days"].values())):  # Only refused.
            continue
        table = graph.nodes[read["table"]]
        counted[table["id"]] = counted.get(table["id"], 0) + count
        table["last_read_at"] = max(table.get("last_read_at", ""), read["last"])
        _add_up(table, count, read)
        reader = owners.get(read["who"].lower()) or _account(graph, read, shown)
        if reader:
            read["node"] = reader
            node = graph.nodes[reader]
            node["last_read_at"] = max(node.get("last_read_at", ""), read["last"])
            graph.link(table["id"], reader, ["queries"], queries=count)
    if span.days >= LONG_ENOUGH_DAYS:
        for at, node in graph.nodes.items():
            if node["stage"] not in ("source", "output"):
                node["reads"] = counted.get(at, 0)
        for at in _unused(graph, {*counted, *unsure}):
            graph.nodes[at]["unused_since"] = access["since"]
    for read in access["reads"]:
        graph.nodes[read["table"]].pop("reader_unknown", None)


def accounts(config: Config) -> dict[str, str]:
    """The declared consumers that are known to sign in with an account of their own."""
    return {f"consumer:{c['id']}": c["account"] for c in config.consumers if c.get("account")}


def _add_up(table: dict[str, Any], count: int, read: dict[str, Any]) -> None:
    """A query on three tables counts for each of them, so these do not add up across tables."""
    if read.get("seconds") or read.get("bytes"):
        asked = table.setdefault("asked", {"runs": 0, "seconds": 0})
        asked["runs"] += count
        asked["seconds"] = round(asked["seconds"] + read.get("seconds", 0), 3)
        if read.get("bytes"):
            asked["bytes"] = asked.get("bytes", 0) + read["bytes"]


def _unused(graph: Graph, read: set[str]) -> list[str]:
    """Tables that nobody asked anything, and nothing built from them reaches a reader either."""
    used = graph.behind(at for at, n in graph.nodes.items() if n["stage"] == "output" or at in read)
    return [at for at, n in graph.nodes.items() if at not in used and n["stage"] not in ("source", "output")]


def _file(graph: Graph, delivery: dict[str, Any]) -> None:
    """A file that a query wrote to a bucket, which is often another project's."""
    at = delivery["file"]
    node = graph.nodes.setdefault(
        at,
        {
            "id": at, "name": file_name(at), "kind": "dataset", "stage": "output", "layer": "undeclared",
            "columns": [], "seen_by": [],
        },
    )  # fmt: skip
    node["seen_by"] += [] if "queries" in node["seen_by"] else ["queries"]
    node["last_success"] = {"at": delivery["at"]}
    for table in delivery["tables"]:
        graph.link(table, at, ["queries"])


def mark_unknown_ends(graph: Graph) -> None:
    """Say where the map stops because nobody told how it goes on."""
    into = {target for _, target in graph.edges}
    out = {source for source, _ in graph.edges}
    for at, node in graph.nodes.items():
        read_only = node["stage"] == "raw" and node["kind"] == "table"  # dbt reads it, so something fills it.
        if at not in into and (read_only or node["stage"] == "output"):
            node["source_unknown"] = True
        if at not in out and node["stage"] not in ("source", "output"):
            node["reader_unknown"] = True


def _shown_by_tool(graph: Graph) -> dict[str, set[str]]:
    """The tables that the known dashboards of each tool read."""
    shown: dict[str, set[str]] = {}
    for source, target in graph.edges:
        if tool := graph.nodes[target].get("tool"):
            shown.setdefault(tool.lower(), set()).add(source)
    return shown


def _account(graph: Graph, read: dict[str, Any], shown: dict[str, set[str]]) -> str | None:
    called = " ".join([read["who"], *read.get("through", [])]).lower()
    if any(tool in called and read["table"] in tables for tool, tables in shown.items()):
        return None
    at = f"account:{read['who'].lower()}"
    through = f", through {read['through'][0]}" if read.get("through") else ""
    graph.nodes.setdefault(
        at,
        {
            "id": at, "name": read["who"], "kind": "account", "stage": "output", "layer": "account",
            "description": f"Known only from the query log{through}",
            "knowledge": "unknown", "columns": [], "seen_by": ["queries"],
        },
    )  # fmt: skip
    return at
