"""Put on the map who reads the warehouse without anybody having declared it, and what nobody reads.

Works from what `reads` found in the query log. An account is explained when `pipeops.yml` gives it to a
consumer, or when a known dashboard of the same tool reads the same table. What is left is a reader that
somebody should know about before they change the table.
"""

from typing import Any

from .config import Config
from .graph import ROWS, Graph, file_name, parse_time

LONG_ENOUGH_DAYS = 7  # A shorter log says little about tables that are read once a week.


def add(graph: Graph, access: dict[str, Any], config: Config) -> None:
    unsure = set(map(tuple, access.pop("unsure", [])))
    for delivery in access.pop("delivered", []):
        _file(graph, delivery)
    mark_unknown_ends(graph)
    if "since" not in access:
        return
    span = parse_time(access["until"]) - parse_time(access["since"])
    owners = {who.lower(): at for at, who in accounts(config).items()}
    shown = _shown_by_tool(graph)
    long = span.days >= LONG_ENOUGH_DAYS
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
            if not long and (table["id"], reader) in graph.edges:  # Declared, and it may ask for more.
                graph.column_unsure.add((table["id"], ROWS, reader))
            graph.link(table["id"], reader, ["queries"], queries=count)
            _use(graph, read, reader)
            if (read["who"], table["id"]) in unsure:
                graph.column_unsure.add((table["id"], ROWS, reader))
        else:
            _use_by_tool(graph, read, shown)
    if long:
        for at, node in graph.nodes.items():
            if node["stage"] not in ("source", "output"):
                node["reads"] = counted.get(at, 0)
        for at in _unused(graph, {*counted, *(at for _, at in unsure)}):
            graph.nodes[at]["unused_since"] = access["since"]
    for read in access["reads"]:
        graph.nodes[read["table"]].pop("reader_unknown", None)


def _use(graph: Graph, read: dict[str, Any], reader: str) -> None:
    table = read["table"]
    for column in read.get("columns", []):
        graph.column_edges.add((table, column, reader, column, "identity"))
    for column, how in read.get("used", {}).items():
        name = column if how == "aggregation" else ROWS
        graph.column_edges.add((table, column, reader, name, how))
    graph.column_edges.add(
        (table, ROWS, reader, ROWS, "identity")
    )  # Its rows, also when it only counts them.


def _use_by_tool(graph: Graph, read: dict[str, Any], shown: dict[str, set[str]]) -> None:
    """What a tool asks for beyond what its dashboards are known to show, such as for a filter on one."""
    table = read["table"]
    boards = [b for tool in _tools(read, shown) for b in shown[tool] if (table, b) in graph.edges]
    known = {e[1] for e in graph.column_edges if e[0] == table and e[2] in boards}
    for column in {*read.get("columns", []), *read.get("used", {})} - known:
        graph.column_unsure |= {(table, column, board) for board in boards}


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
    """The known dashboards of each tool."""
    shown: dict[str, set[str]] = {}
    for at, node in graph.nodes.items():
        if tool := node.get("tool"):
            shown.setdefault(tool.lower(), set()).add(at)
    return shown


def _tools(read: dict[str, Any], shown: dict[str, set[str]]) -> list[str]:
    called = " ".join([read["who"], *read.get("through", [])]).lower()
    return [tool for tool in shown if tool in called]


def _account(graph: Graph, read: dict[str, Any], shown: dict[str, set[str]]) -> str | None:
    if any((read["table"], board) in graph.edges for tool in _tools(read, shown) for board in shown[tool]):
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
