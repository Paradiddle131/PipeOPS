import json

import pytest
from conftest import make_graph
from test_columns import project

from pipeops.columns import Project, follow
from pipeops.joins import by_table


def read(shop: Project) -> dict[str, list[str]]:
    graph = make_graph({at: {} for at in shop.items}, [])
    follow(graph, shop)
    return {
        at.split(".")[-1]: [
            j["to"].split(".")[-1] + " " + " and ".join("=".join(pair) for pair in j["on"])
            + (" and more" if "more" in j else "")
            + (f", used {j['used']}" if "used" in j else "") + (", declared" if "declared" in j else "")
            for j in found
        ]
        for at, found in by_table(graph).items()
    }  # fmt: skip


ORDERS, CUSTOMERS = "db.raw.orders", "db.raw.customers"
KEY = "customers customer=id"


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (f"select o.id from {ORDERS} o join {CUSTOMERS} c on o.customer = c.id", KEY),
        (f"select o.id from {ORDERS} o, {CUSTOMERS} c where o.customer = c.id and o.tax > 1", KEY),
        # Through queries that hand the column on under another name.
        (
            f"with paid as (select customer as who from {ORDERS}),"
            " sums as (select who from paid group by who)"
            f" select c.name from {CUSTOMERS} c left join sums on (sums.who = c.id)",
            KEY,
        ),
        (
            f"with a as (select customer as id from {ORDERS}) select name from {CUSTOMERS} join a using (id)",
            KEY,
        ),
        # There is more to it.
        (
            f"select o.id from {ORDERS} o join {CUSTOMERS} c on o.customer = c.id and c.name > 'a'",
            f"{KEY} and more",
        ),
        (
            f"select o.id from {ORDERS} o join {CUSTOMERS} c on o.customer = c.id and lower(o.tax) = c.name",
            f"{KEY} and more",
        ),
        # Not clear what belongs together.
        (f"select o.id from {ORDERS} o join {CUSTOMERS} c on upper(o.customer) = c.id", None),
        (f"select o.id from {ORDERS} o join {CUSTOMERS} c on o.customer = c.id or o.state = c.name", None),
        (f"select o.id from {ORDERS} o join {CUSTOMERS} c on coalesce(o.customer, o.id) = c.id", None),
        (f"select o.id from {ORDERS} o cross join {CUSTOMERS} c", None),
        # Both are sums by name: they meet on it, but no order belongs to a customer that way.
        (
            f"with a as (select state, count(*) n from {ORDERS} group by state),"
            f" b as (select name, count(*) n from {CUSTOMERS} group by name)"
            " select a.n from a join b on a.state = b.name",
            None,
        ),
        # The same names, put together from both tables, and compared with themselves.
        (
            f"with a as (select state as name from {ORDERS} union all select name from {CUSTOMERS})"
            " select a.name from a join a as b on a.name = b.name",
            None,
        ),
        (f"select o.id from {ORDERS} o join {ORDERS} p on o.id = p.id", None),
        (
            f"select o.id from {ORDERS} o join {ORDERS} p on o.tax = p.id and p.amount = o.state",
            "orders amount=state and id=tax",
        ),
    ],
)
def test_what_a_query_says(tmp_path, sql, expected):
    assert read(project(tmp_path, ("made", sql))).get("orders") == (
        None if expected is None else [f"{expected}, used 1"]
    )


def test_a_union_joins_each_of_its_tables(tmp_path):
    both = f"select customer as who from {ORDERS} union all select id from {CUSTOMERS}"
    names = "select id as who from db.raw.orders"
    shop = project(
        tmp_path,
        ("names", names),
        ("made", f"with b as ({both}) select n.who from b join db.shop.names n on n.who = b.who"),
    )
    assert read(shop)["names"] == ["customers who=id, used 1", "orders who=customer, used 1"]


def test_the_most_used_first_and_an_ephemeral_model_once(tmp_path):
    join = f"select o.customer, c.name from {ORDERS} o join {CUSTOMERS} c on o.customer = c.id"
    other = f"select o.id from {ORDERS} o join {CUSTOMERS} c on o.state = c.name"
    shop = project(
        tmp_path,
        ("first", join, {"materialized": "ephemeral"}),
        ("second", f"with __dbt__cte__first as ({join}) select * from __dbt__cte__first"),
        ("third", join),
        ("fourth", other),
    )
    assert read(shop)["orders"] == ["customers customer=id, used 2", "customers state=name, used 1"]
    assert read(shop)["customers"] == ["orders id=customer, used 2", "orders name=state, used 1"]


def test_what_dbt_declares(tmp_path):
    join = f"select o.id from {ORDERS} o join {CUSTOMERS} c on o.customer = c.id"
    project(
        tmp_path, ("made", join), ("lines", "select 1 as line, 2 as order_id"), ("tags", "select 1 as id")
    )
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text())

    def test(name, table, to, column, field):
        told = {"column_name": column, "field": field}
        return {
            "resource_type": "test", "unique_id": name, "attached_node": table, "column_name": column,
            "depends_on": {"nodes": [to, table]},
            "test_metadata": {"name": "relationships", "kwargs": told}, "config": {},
        }  # fmt: skip

    orders, lines, tags = "source.shop.orders", "model.shop.lines", "model.shop.tags"
    manifest["nodes"] |= {
        "a": test("a", orders, "source.shop.customers", "customer", "id"),
        "b": test("b", lines, tags, "line", "id") | {"config": {"where": "line > 1"}},
        "c": test("c", lines, tags, "line", "lower(id)"),
    }
    key = {"type": "foreign_key", "to": '"db"."raw"."orders"', "to_columns": ["id"]}
    manifest["nodes"][lines]["columns"] = {"order_id": {"name": "order_id", "constraints": [key]}}
    manifest["semantic_models"] = {
        table: {"depends_on": {"nodes": [table]}, "entities": [{"name": "tag", "type": kind, "expr": column}]}
        for table, kind, column in ((tags, "primary", "id"), (orders, "foreign", "state"))
    }
    path.write_text(json.dumps(manifest))
    found = read(Project(tmp_path))
    assert found["orders"] == [
        "customers customer=id, used 1, declared", "lines id=order_id, declared", "tags state=id, declared",
    ]  # fmt: skip
    assert found["tags"] == ["orders id=state, declared", "lines id=line and more, declared"]
