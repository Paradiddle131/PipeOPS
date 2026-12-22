import json

from conftest import NOW, make_graph

from pipeops import status
from pipeops.audience import WITHHELD, for_audience
from pipeops.config import Config
from pipeops.output import document, dump


def view(nodes, edges, clearance="internal"):
    graph = make_graph(nodes, edges)
    status.apply(graph, [], Config(), NOW)
    return for_audience(graph, clearance)


OPEN, SECRET = {"sensitivity": "internal"}, {"sensitivity": "secret"}


def test_the_path_through_secret_tables_stays_without_saying_how_long_it_is():
    nodes = {"start": OPEN, "salaries": SECRET, "bonuses": SECRET, "end": OPEN}
    seen = view(nodes, [("start", "salaries"), ("salaries", "bonuses"), ("bonuses", "end")])
    assert set(seen.nodes) == {"start", "end"}
    assert seen.edges == {("start", "end"): {"from": "start", "to": "end", "seen_by": [], "restricted": True}}


def test_a_neighbour_does_not_give_the_secret_name_away():
    end = {**OPEN, "description": "Totals from SALARIES, per team.", "tags": ["salaries"]}
    seen = view({"salaries": SECRET, "end": end}, [("salaries", "end")])
    assert seen.nodes["end"]["description"] == f"Totals from {WITHHELD}, per team."
    assert "salaries" not in json.dumps(list(seen.nodes.values())).lower()


def test_confidential_keeps_its_state_and_loses_its_contents():
    nodes = {
        "pay": {"sensitivity": "confidential", "owner": "People", "columns": [{"name": "iban"}], "rows": 9}
    }
    pay = view(nodes, []).nodes["pay"]
    assert pay["owner"] == "People"
    assert pay["restricted"] is True
    assert pay["columns"] == []
    assert "rows" not in pay


def test_unlabelled_tables_behind_a_secret_one_are_cut_too():
    assert set(view({"salaries": SECRET, "copy": {}}, [("salaries", "copy")]).nodes) == set()


def test_the_example_hides_its_secret_tables_everywhere(shop):
    secret = [n for n in shop.nodes.values() if n["sensitivity"] == "secret"]
    assert secret
    text = dump(document(for_audience(shop, "internal"), "shop", NOW, "internal"))
    for node in secret:
        assert node["id"] not in text
        assert node["name"] not in text
