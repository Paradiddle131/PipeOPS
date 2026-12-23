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


def carried(*flaws, written=None, columns=COLUMNS, **nodes):
    names = {at: {} for link in LINKS for at in link} | {"board": {"stage": "output"}}
    graph = make_graph({at: {**about, **nodes.get(at, {})} for at, about in names.items()}, LINKS)
    graph.column_edges = set(columns)
    return {(c["node"], c["from"]): c.get("columns") for c in carry(graph, list(flaws), written or {})}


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
    written = {"orders": [5], "sales": [3], "named": [1, 6]}
    assert carried(Flaw("orders", since=5), written=written) == {("named", "orders"): None}


def test_what_was_built_before_it_was_put_right_still_has_it():
    thin = Flaw("orders", since=5, until=20)
    written = {"orders": [5, 20], "sales": [6], "net": [7], "named": [6, 21]}
    everywhere = carried(thin, written=written)
    assert set(everywhere) == {("sales", "orders"), ("net", "orders"), ("board", "orders")}
    assert everywhere["net", "orders"] == ["revenue"]

    written["sales"] = [6, 21]  # The one in between is fine, what was built on it before is not.
    assert carried(thin, written=written) == {("net", "orders"): ["revenue"], ("board", "orders"): None}
    written["net"] = [7, 22]
    assert carried(thin, written=written) == {}


def test_a_view_is_right_as_soon_as_its_tables_are():
    thin, written = Flaw("orders", since=5, until=20), {"orders": [5, 20]}
    assert carried(thin, written=written) == {}  # Nothing here but views on it.
    assert ("sales", "orders") in carried(Flaw("orders", since=5), written=written)
    assert set(carried(thin, written=written | {"net": [7]})) == {("net", "orders"), ("board", "orders")}


def test_a_table_that_is_empty_because_of_another_is_no_origin_of_its_own():
    empty = frozenset(["all"])
    found = carried(Flaw("orders", lacks=empty), Flaw("sales", lacks=empty), Flaw("returns", lacks=empty))
    assert {origin for _, origin in found} == {"orders", "returns"}


def test_a_table_nobody_can_read_may_hold_it_anywhere():
    columns = {c for c in COLUMNS if c[2] != "net"}
    assert carried(Flaw("returns"), columns=columns)["net", "returns"] is None
