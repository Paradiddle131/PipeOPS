"""What is wrong with one table, in whatever is built on it."""

from conftest import make_graph

from pipeops.carried import Flaw, carry

# Revenue per day beside what came back that day, for a dashboard, and orders with the name of the customer.
COLUMNS = {
    ("orders", "*", "sales", "*", "identity"), ("orders", "amount", "sales", "revenue", "aggregation"),
    ("orders", "day", "sales", "day", "identity"), ("orders", "day", "sales", "*", "group_by"),
    ("sales", "day", "net", "day", "identity"), ("returns", "day", "net", "day", "identity"),
    ("sales", "day", "net", "*", "join"), ("returns", "day", "net", "*", "join"),
    ("sales", "revenue", "net", "revenue", "identity"), ("returns", "amount", "net", "back", "aggregation"),
    ("orders", "*", "named", "*", "identity"), ("orders", "customer", "named", "*", "join"),
    ("customers", "id", "named", "*", "join"), ("customers", "name", "named", "name", "identity"),
}  # fmt: skip
LINKS = [
    ("orders", "sales"), ("sales", "net"), ("returns", "net"), ("net", "board"), ("orders", "named"),
    ("customers", "named"),
]  # fmt: skip


def carried(*flaws, built=None, columns=COLUMNS, **nodes):
    names = {at: {} for link in LINKS for at in link} | {"board": {"stage": "output"}}
    graph = make_graph({at: {**about, **nodes.get(at, {})} for at, about in names.items()}, LINKS)
    graph.column_edges = set(columns)
    return {(c["node"], c["from"]): c.get("columns") for c in carry(graph, list(flaws), built or {})}


def test_only_the_columns_that_lack_something_are_named():
    assert carried(Flaw("returns")) == {("net", "returns"): ["back"], ("board", "returns"): None}
    assert carried(Flaw("customers")) == {("named", "customers"): ["name"]}


def test_a_table_without_some_of_its_rows_is_wrong_in_every_column():
    found = carried(Flaw("orders"))
    assert found["sales", "orders"] is None and found["named", "orders"] is None
    assert found["net", "orders"] == ["revenue"]


def test_a_wrong_value_goes_where_its_column_goes():
    assert ("sales", "orders") not in carried(Flaw("orders", "customer"))
    assert carried(Flaw("sales", "revenue")) == {("net", "sales"): ["revenue"], ("board", "sales"): None}


def test_rows_that_are_there_twice_repeat_what_they_are_joined_to():
    assert carried(Flaw("customers", more=True))["named", "customers"] is None


def test_what_was_built_before_has_none_of_it():
    assert carried(Flaw("orders", since=5), built={"orders": 5, "sales": 3, "named": 6}) == {
        ("named", "orders"): None
    }


def test_a_table_that_is_empty_because_of_another_is_no_origin_of_its_own():
    empty = frozenset(["all"])
    found = carried(Flaw("orders", lacks=empty), Flaw("sales", lacks=empty), Flaw("returns", lacks=empty))
    assert {origin for _, origin in found} == {"orders", "returns"}


def test_a_table_nobody_can_read_may_hold_it_anywhere():
    columns = {c for c in COLUMNS if c[2] != "net"}
    assert carried(Flaw("returns"), columns=columns)["net", "returns"] is None
