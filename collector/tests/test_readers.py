import copy

from conftest import make_graph

from pipeops import readers
from pipeops.audience import for_audience
from pipeops.config import Config

LEVELS = {"sensitivity": "public", "sensitivity_inherited": "public"}


def platform():
    return make_graph(
        {
            "raw.orders": {"stage": "raw", "kind": "table"},
            "sales": {"kind": "model"},
            "stock": {"kind": "model"},
            "old": {"kind": "model"},
            "board": {"stage": "output", "kind": "dashboard", "tool": "superset"},
        },
        [("raw.orders", "sales"), ("raw.orders", "stock"), ("raw.orders", "old"), ("sales", "board")],
    )


def log(*reads: tuple[str, str], until: str = "2026-12-21T00:00:00+00:00") -> dict:
    return {
        "since": "2026-12-01T00:00:00+00:00",
        "until": until,
        "reads": [
            {"who": who, "table": table, "days": {"2026-12-20": 3}, "last": "2026-12-20T09:00:00+00:00"}
            for who, table in reads
        ],
    }


def test_only_a_reader_that_nothing_explains_gets_a_tile():
    graph = platform()
    graph.nodes["consumer:agent"] = {"id": "consumer:agent", "stage": "output", "kind": "app", "columns": []}
    config = Config(consumers=[{"id": "agent", "name": "Agent", "account": "svc_agent"}])
    readers.add(graph, log(("superset", "sales"), ("superset", "stock"), ("svc_agent", "sales")), config)
    assert ("sales", "consumer:agent") in graph.edges
    assert [at for at in graph.nodes if at.startswith("account:")] == ["account:superset"]
    # Superset reads `sales` for its dashboard, but nobody knows why it reads `stock`.
    assert ("sales", "account:superset") not in graph.edges
    assert graph.edges["stock", "account:superset"]["queries"] == 3


def test_a_table_nobody_reads_says_so_only_after_a_week_of_log():
    graph = platform()
    readers.add(graph, log(("ann", "stock")), Config())
    assert (graph.nodes["old"]["reads"], graph.nodes["old"].get("reader_unknown")) == (0, True)
    assert (graph.nodes["stock"]["reads"], graph.nodes["stock"].get("reader_unknown")) == (3, None)
    graph = platform()
    readers.add(graph, log(("ann", "stock"), until="2026-12-03T00:00:00+00:00"), Config())
    assert "reads" not in graph.nodes["old"]


def test_the_map_says_where_it_stops():
    graph = platform()
    readers.add(graph, {"reads": []}, Config())
    assert graph.nodes["raw.orders"]["source_unknown"]
    assert {at for at, n in graph.nodes.items() if n.get("reader_unknown")} == {"stock", "old"}


def test_colleagues_are_only_named_for_the_strictest_audience():
    graph = platform()
    readers.add(graph, log(("ann", "stock")), Config())
    for node in graph.nodes.values():
        node.update(LEVELS)
    assert "account:ann" in for_audience(graph, "secret").nodes
    cut = for_audience(graph, "confidential")
    assert "ann" not in str(cut.nodes) + str(cut.edges)
    assert cut.nodes["stock"]["reads"] == 3


def test_nobody_uses_a_table_when_nothing_after_it_is_read_either():
    graph = platform()
    graph.nodes["older"] = {"id": "older", "stage": "mart", "columns": []}
    graph.link("old", "older", ["dbt"])
    readers.add(graph, log(("ann", "stock")), Config())
    assert {at for at, n in graph.nodes.items() if n.get("unused_since")} == {"old", "older"}
    graph = platform()
    readers.add(graph, log(("ann", "stock")) | {"unsure": [("ann", "old")]}, Config())
    assert not any(n.get("unused_since") for n in graph.nodes.values())


def test_what_someone_uses_of_a_table_is_known_from_the_log():
    graph = platform()
    graph.nodes["consumer:agent"] = {"id": "consumer:agent", "stage": "output", "kind": "app", "columns": []}
    graph.link("sales", "consumer:agent", ["yaml"])
    config = Config(consumers=[{"id": "agent", "name": "Agent", "account": "svc_agent"}])
    said = log(("ann", "stock"), ("svc_agent", "sales"), ("superset", "sales"))
    for read, used in zip(said["reads"], ({"day": "filter"}, {}, {"till": "filter"}), strict=True):
        read |= {"columns": ["net"], "used": used}
    graph.column_edges = {("sales", "net", "board", "net", "transformation")}
    short = said | {"reads": [dict(r) for r in said["reads"]], "until": "2026-12-03T00:00:00+00:00"}
    again = copy.deepcopy(graph)
    readers.add(graph, said, config)
    assert {e[1:4] for e in graph.column_edges if e[0] == "stock"} == {
        ("net", "account:ann", "net"), ("day", "account:ann", "*"), ("*", "account:ann", "*"),
    }  # fmt: skip
    # Some dashboard of Superset asks for `till`, and nobody says which, or that its account is a person.
    assert graph.column_unsure == {("sales", "till", "board")}
    # In a log of two days a declared reader has not asked for all it needs.
    readers.add(again, short, config)
    assert again.column_unsure == {("sales", "till", "board"), ("sales", "*", "consumer:agent")}
    for node in graph.nodes.values():
        node |= LEVELS
    assert "account:ann" not in {e[2] for e in for_audience(graph, "internal").column_edges}
