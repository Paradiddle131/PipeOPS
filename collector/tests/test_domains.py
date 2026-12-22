from conftest import make_graph

from pipeops import domains
from pipeops.audience import for_audience

SALES, FINANCE = {"domain": "sales"}, {"domain": "finance"}


def test_a_source_system_takes_the_domain_of_most_tables_behind_it():
    nodes = {"crm": {}, "raw": {}, "a": SALES, "b": SALES, "c": FINANCE}
    graph = make_graph(nodes, [("crm", "raw"), ("raw", "a"), ("raw", "b"), ("raw", "c")])
    domains.infer(graph)
    assert graph.nodes["crm"]["domain"] == "sales"
    assert graph.nodes["crm"]["domain_guessed"] is True
    assert "domain_guessed" not in graph.nodes["a"]


def test_the_dbt_source_name_is_the_last_resort():
    graph = make_graph({"lonely": {"source_name": "vendor_drop"}, "nothing": {}}, [])
    domains.infer(graph)
    assert graph.nodes["lonely"]["domain"] == "vendor_drop"
    assert "domain" not in graph.nodes["nothing"]


def test_a_guess_does_not_name_the_domain_of_a_hidden_table():
    levels = {"sensitivity": "public", "sensitivity_inherited": "public"}
    hidden = {"domain": "layoffs", "sensitivity": "secret", "sensitivity_inherited": "secret"}
    graph = for_audience(make_graph({"hr": levels, "plan": hidden}, [("hr", "plan")]), "internal")
    domains.infer(graph)
    assert "domain" not in graph.nodes["hr"]
