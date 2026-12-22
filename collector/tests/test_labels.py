import json

from conftest import NOW, make_graph

from pipeops import labels
from pipeops.audience import for_audience
from pipeops.output import document, dump


def columns(**types):
    return [{"name": name, "type": kind} for name, kind in types.items()]


def platform(how, kind="text", **customers):
    """customers (confidential) > daily (internal) > report (internal)"""
    graph = make_graph(
        {
            "customers": {"sensitivity": "confidential", "columns": columns(email="text")} | customers,
            "daily": {"sensitivity": "internal", "columns": columns(who=kind)},
            "report": {"sensitivity": "internal", "stage": "output"},
        },
        [("customers", "daily"), ("daily", "report")],
    )
    graph.column_edges = {("customers", "email", "daily", "who", how)}
    for node in graph.nodes.values():
        node |= {"sensitivity_inherited": node["sensitivity"], "status": "ok", "kind": "model"}
    labels.check(graph)
    return graph


def test_a_copied_value_is_found_in_the_table_and_in_the_report_that_shows_it():
    nodes = platform("identity").nodes
    said = {"table": "daily", "column": "who", "from": ["customers", "email"], "level": "confidential"}
    assert nodes["daily"]["carries"] == nodes["report"]["carries"] == [said]
    assert "carries" not in nodes["customers"]


def test_a_total_or_a_filter_shows_nothing_but_the_highest_text_does():
    assert "carries" not in platform("aggregation", kind="bigint").nodes["report"]
    assert "carries" not in platform("filter").nodes["report"]
    assert "carries" in platform("aggregation", kind="text").nodes["report"]


def test_only_the_marked_columns_make_a_table_strict():
    marked = [{"name": "email"}, {"name": "iban", "pii": True}]
    assert "carries" not in platform("identity", columns=marked).nodes["daily"]


def test_readers_without_clearance_are_not_told_where_to_look():
    graph = platform("identity")
    assert "carries" not in json.dumps(for_audience(graph, "internal").nodes)
    shown = document(for_audience(graph, "confidential"), "p", NOW, "confidential")
    assert "carries" in dump(shown)
