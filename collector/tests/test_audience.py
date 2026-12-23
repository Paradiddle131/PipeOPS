import json

import pytest
from conftest import NOW, make_graph

from pipeops import status
from pipeops.audience import closed, for_audience, traces_for_audience
from pipeops.config import Config
from pipeops.graph import SENSITIVITY
from pipeops.output import document, dump
from pipeops.text import WITHHELD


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


def test_a_guessed_loader_does_not_hint_at_a_hidden_table():
    raw = {**OPEN, "loader": {"task": "shop.load", "why": "order"}}
    assert "loader" in view({"raw": raw}, []).nodes["raw"]
    assert "loader" not in view({"raw": raw, "salaries": SECRET}, []).nodes["raw"]
    assert "loader" not in view({"raw": raw | {"sensitivity": "confidential"}}, []).nodes["raw"]


def test_a_test_against_a_secret_table_is_left_out():
    tests = [{"is": "relationships", "to": "salaries"}, {"is": "not_null"}, {"is": "hop_salaries_to_end"}]
    end = {**OPEN, "columns": [{"name": "id", "tests": tests}], "tests": tests[:1]}
    seen = view({"salaries": SECRET, "end": end}, [("salaries", "end")]).nodes["end"]
    assert "salaries" not in json.dumps(seen)
    assert [t["is"] for t in seen["columns"][0]["tests"]][0] == "not_null"
    assert "tests" not in seen


def test_a_left_out_test_is_not_counted_either():
    odd = {"is": "totals_match", "state": "fail", "asks": ["salaries"]}
    tests = [{"is": "unique", "state": "fail", "asks": ["end"]}, {"is": "not_null", "state": "pass"}, odd]
    counts = {"tests_run": 3, "tests_failed": 2, "tests_warned": 0, "status_reason": "2 of 3 tests failed"}
    nodes = {"salaries": SECRET, "end": {**OPEN, **counts, "columns": [], "tests": tests}}
    seen = view(nodes, []).nodes["end"]
    assert seen["tests"] == [{"is": "unique", "state": "fail"}, {"is": "not_null", "state": "pass"}]
    assert (seen["tests_run"], seen["tests_failed"]) == (2, 1)
    assert seen["status_reason"] == "1 of 2 tests failed"


def test_unlabelled_tables_behind_a_secret_one_are_cut_too():
    assert set(view({"salaries": SECRET, "copy": {}}, [("salaries", "copy")]).nodes) == set()


def test_the_example_hides_its_secret_tables_everywhere(shop):
    secret = [n for n in shop.nodes.values() if n["sensitivity"] == "secret"]
    assert secret
    text = dump(document(for_audience(shop, "internal"), "shop", NOW, "internal"))
    for node in secret:
        assert node["id"] not in text
        assert node["name"] not in text


HIDDEN = {
    **SECRET, "name": "fct_salaries", "dbt_id": "model.hr.fct_salaries", "file": "models/hr/fct_pay_scale.sql"
}  # fmt: skip


@pytest.mark.parametrize(
    "said",
    [
        "reads db.hr.salary_facts",
        'from "db"."hr"."salary_facts"',
        "See FCT_SALARIES.",
        "not_null_fct_salaries_amount",
        "Copied from the fct salaries table",
        "models/hr/fct_pay_scale.sql line 3",
        "x" * 190 + " fct_salar",
        "x" * 190 + ' from "db"."hr"."salary_f…',
    ],
)
def test_no_way_to_write_a_secret_name_gets_through(said):
    end = {**OPEN, "description": said, "columns": [{"name": "id", "description": said, "formula": said}]}
    text = json.dumps(view({"db.hr.salary_facts": HIDDEN, "end": end}, []).nodes["end"])
    assert WITHHELD in text
    assert not any(part in text.lower() for part in ("salar", "pay_scale"))


def test_a_longer_name_that_is_shown_is_left_alone():
    nodes = {"db.a.orders": {**SECRET, "name": "orders"}, "db.a.fct_orders": {**OPEN, "name": "fct_orders"}}
    nodes["end"] = {**OPEN, "description": "Joins fct_orders with orders."}
    assert view(nodes, []).nodes["end"]["description"] == f"Joins fct_orders with {WITHHELD}."


def test_the_name_of_a_test_does_not_give_a_secret_table_away():
    graph = make_graph({"db.hr.salary_facts": HIDDEN, "end": OPEN}, [])
    status.apply(graph, [], Config(), NOW)
    span = {"id": "b", "parent": "a", "kind": "test", "status": "ok", "checks": ["end"]}
    span["name"] = span["step"] = "relationships_end_id__ref_fct_salaries_"
    spans = [{"id": "a", "name": "nightly", "step": "nightly", "kind": "pipeline", "status": "ok"}, span]
    run = {"summary": {"id": "t", "name": "nightly"}, "spans": spans}
    assert "salaries" not in json.dumps(traces_for_audience([run], graph, "internal"))


def test_whatever_happens_to_a_secret_table_the_cut_graph_stays_the_same(shop):
    before = dump(document(for_audience(shop, "internal"), "shop", NOW, "internal"))
    for node in shop.nodes.values():
        if node["sensitivity"] == "secret":
            node |= {
                "rows": 7,
                "status": "failed",
                "owner": "Someone",
                "domain": "x",
                "columns": [],
                "tags": [],
            }
    assert dump(document(for_audience(shop, "internal"), "shop", NOW, "internal")) == before


def test_what_is_closed_to_an_audience_is_what_its_own_graph_lacks(shop):
    said = closed(shop)
    assert "secret" not in said
    for clearance in list(SENSITIVITY)[:-1]:
        cut = for_audience(shop, clearance).nodes
        hidden = set(shop.nodes) - set(cut)
        contents = {at for at, node in cut.items() if node.get("restricted")}
        assert set(said[clearance]["hidden"]) == hidden
        assert set(said[clearance]["tables"]) == hidden | contents
