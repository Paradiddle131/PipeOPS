import json
import re

import pytest
from conftest import EXAMPLE, NOW, make_graph

from pipeops.audience import for_audience
from pipeops.cli import main
from pipeops.columns import Project, follow
from pipeops.graph import ROWS
from pipeops.output import write_columns

RAW = {"orders": ["id", "customer", "amount", "tax", "state", "placed_at"], "customers": ["id", "name"]}


def project(tmp_path, *models, columns=RAW):
    """A dbt project. A model is its name, its SQL and, where it matters, how it is stored."""

    def item(name, kind, schema, **more):
        return {
            "resource_type": kind, "unique_id": f"{kind}.shop.{name}", "name": name, "database": "db",
            "schema": schema, "alias": name, "identifier": name, **more,
        }  # fmt: skip

    built = [
        item(name, more.pop("kind", "model"), "shop", compiled_code=sql, config=more)
        for name, sql, more in ((*m, {})[:3] for m in models)
    ]
    sources = [item(name, "source", "raw") for name in RAW]
    manifest = {
        "metadata": {"adapter_type": "postgres"},
        "nodes": {n["unique_id"]: n for n in built},
        "sources": {n["unique_id"]: n for n in sources},
    }
    described = {f"source.shop.{t}": {"columns": dict.fromkeys(names, {})} for t, names in columns.items()}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "catalog.json").write_text(json.dumps({"nodes": {}, "sources": described}))
    return Project(tmp_path)


def origins(shop, name, column):
    """`orders.amount: aggregation` for each column behind one of a table's columns."""
    graph = make_graph({at: {} for at in shop.items}, [])
    assert follow(graph, shop) == {}
    return {
        f"{a.split('.')[-1]}.{b}": how
        for a, b, to, c, how in graph.column_edges
        if (to, c) == (f"db.shop.{name}", column)
    }


SPENT = """
with paid as (select *, amount - tax as net from db.raw.orders where state = 'paid')
select c.name, sum(p.net) as spent, count(*) as orders,
  sum(p.net) filter (where p.placed_at > '2026-01-01') as lately,
  case when max(p.amount) > 100 then 'big' else c.name end as label
from db.raw.customers c left join paid p on p.customer = c.id group by c.name
"""


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        ("name", {"customers.name": "identity"}),
        ("spent", {"orders.amount": "aggregation", "orders.tax": "aggregation"}),
        ("orders", {"orders.*": "aggregation", "customers.*": "aggregation"}),
        (
            "lately",
            {"orders.amount": "aggregation", "orders.tax": "aggregation", "orders.placed_at": "conditional"},
        ),
        ("label", {"customers.name": "transformation", "orders.amount": "conditional"}),
        (
            ROWS,
            {
                "orders.state": "filter", "orders.customer": "join", "customers.id": "join",
                "customers.name": "group_by", "customers.*": "identity",
            },
        ),
    ],
)  # fmt: skip
def test_a_column_leads_to_what_it_is_made_of_and_what_steers_it(tmp_path, column, expected):
    assert origins(project(tmp_path, ("spend", SPENT)), "spend", column) == expected


def test_a_formula_keeps_the_names_its_author_gave(tmp_path):
    sql = """select coalesce(a.spent, 0) as spent, a.spent - b.paid as open, a.customer
      from (select customer, sum(amount + tax) as spent from db.raw.orders group by 1) a
      join (select customer, sum(amount) as paid from db.raw.orders where state = 'paid' group by 1) b
      using (customer)"""
    shop = project(tmp_path, ("shares", sql))
    columns = [{"name": name} for name in ("spent", "open", "customer")]
    graph = make_graph({"db.shop.shares": {"columns": columns}}, [])
    follow(graph, shop)
    assert [c.get("formula") for c in columns] == ["COALESCE(SUM(amount + tax), 0)", "spent - paid", None]


def test_a_union_has_the_origins_of_every_part(tmp_path):
    shop = project(
        tmp_path, ("names", "select name from db.raw.customers union select state from db.raw.orders")
    )
    assert origins(shop, "names", "name") == {"customers.name": "identity", "orders.state": "identity"}
    assert origins(shop, "names", ROWS) == {"customers.name": "group_by", "orders.state": "group_by"}


def test_a_top_ten_depends_on_what_it_is_sorted_by(tmp_path):
    sql = "select customer, sum(amount) as total from db.raw.orders group by 1 order by total desc limit 10"
    decides = origins(project(tmp_path, ("best", sql)), "best", ROWS)
    assert decides == {"orders.customer": "group_by", "orders.amount": "sort", "orders.*": "identity"}


@pytest.mark.parametrize(
    ("sql", "tables"),
    [
        ("select o.id from orders o join customers c on c.id = o.customer", ["customers", "orders"]),
        ("select o.id, c.name from orders o left join customers c on c.id = o.customer", ["orders"]),
        ("select c.name from orders o right join customers c on c.id = o.customer", ["customers"]),
        ("select coalesce(o.id, c.id) as id from orders o full join customers c on c.id = o.id", []),
        ("select id from orders where customer in (select id from customers)", ["customers", "orders"]),
        ("select id from orders union all select id from customers", ["customers", "orders"]),
        ("with ids as (select id from orders union select id from customers) select id from ids", []),
        (
            "select x.id, count(*) as n from (select id from orders union all select id from customers) x "
            "join orders o on o.id = x.id group by 1",
            ["orders"],
        ),
    ],
)  # fmt: skip
def test_the_rows_of_a_table_are_those_of_others(tmp_path, sql, tables):
    for name in RAW:
        sql = re.sub(rf"\b(from|join) {name}\b", rf"\1 db.raw.{name}", sql)
    found = origins(project(tmp_path, ("made", sql)), "made", ROWS)
    assert sorted(k.removesuffix(".*") for k in found if k.endswith(".*")) == tables


def test_an_ephemeral_model_is_a_step_of_its_own(tmp_path):
    shop = project(
        tmp_path,
        ("net", "select id, amount - tax as net from db.raw.orders", {"materialized": "ephemeral"}),
        (
            "total",
            "with __dbt__cte__net as (select id, amount - tax as net from db.raw.orders) "
            "select sum(net) as total from __dbt__cte__net",
        ),
    )
    assert origins(shop, "total", "total") == {"net.net": "aggregation"}
    assert origins(shop, "net", "net") == {"orders.amount": "transformation", "orders.tax": "transformation"}


def test_an_incremental_model_does_not_lead_to_itself(tmp_path):
    sql = """select id, amount from db.raw.orders
      where state = 'paid' and placed_at > (select max(placed_at) from db.shop.paid)"""
    shop = project(tmp_path, ("paid", sql, {"materialized": "incremental"}))
    assert origins(shop, "paid", ROWS) == {"orders.state": "filter", "orders.*": "identity"}


def test_a_snapshot_has_the_columns_dbt_adds(tmp_path):
    more = {"kind": "snapshot", "updated_at": "placed_at"}
    shop = project(tmp_path, ("history", "select * from db.raw.orders", more))
    assert origins(shop, "history", "dbt_valid_from") == {"orders.placed_at": "identity"}


def test_a_catalog_older_than_the_sql_still_leads_to_the_new_column(tmp_path):
    older = {**RAW, "orders": ["id"]}
    shop = project(tmp_path, ("a", "select o.id, amount from db.raw.orders o"), columns=older)
    assert origins(shop, "a", "amount") == {"orders.amount": "identity"}


def test_without_a_catalog_a_lone_star_still_tells_where_a_column_comes_from(tmp_path):
    sql = "with s as (select * from db.raw.orders), r as (select tax as vat from s) select * from r"
    shop = project(tmp_path, ("a", sql), columns={})
    assert origins(shop, "a", "vat") == {"orders.tax": "identity"}
    graph = make_graph({at: {} for at in shop.items}, [])
    follow(graph, shop)
    assert [c["name"] for c in graph.nodes["db.shop.a"]["columns"]] == ["vat"]


def test_the_sql_that_ran_last_counts_and_not_the_one_that_failed(tmp_path):
    project(tmp_path, ("total", None))
    files = []
    for day, status, column in [(3, "error", "id"), (2, "success", "tax"), (1, "success", "amount")]:
        ran = {"unique_id": "model.shop.total", "status": status}
        ran["compiled_code"] = f"select sum({column}) as total from db.raw.orders"
        files.append(tmp_path / f"{day}.json")
        doc = {
            "metadata": {"invocation_id": day, "generated_at": f"2026-12-0{day}T00:00:00Z"},
            "results": [ran],
        }
        files[-1].write_text(json.dumps(doc))
    assert origins(Project(tmp_path, files), "total", "total") == {"orders.tax": "aggregation"}


def test_what_dbt_compiled_before_counts_where_the_last_run_left_it_out(tmp_path):
    project(tmp_path, ("total", None))
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["nodes"]["model.shop.total"] |= {"package_name": "shop", "original_file_path": "total.sql"}
    path.write_text(json.dumps(manifest))
    (tmp_path / "compiled/shop").mkdir(parents=True)
    (tmp_path / "compiled/shop/total.sql").write_text("select sum(tax) as total from db.raw.orders")
    assert origins(Project(tmp_path), "total", "total") == {"orders.tax": "aggregation"}


TWO_STARS = "with s as (select * from db.raw.new_a, db.raw.new_b) select tax from s"


@pytest.mark.parametrize("sql", [
    None,
    "select * from db.raw.unheard_of",
    "select from where",
    "select x from (select 1)",
    "select id, amount from db.raw.orders union all select * from db.raw.unheard_of",
    TWO_STARS,
])  # fmt: skip
def test_what_cannot_be_followed_is_not_known(tmp_path, sql):
    shop = project(tmp_path, ("odd", sql))
    graph = make_graph({at: {} for at in shop.items}, [])
    assert list(follow(graph, shop)) == ["db.shop.odd"]
    assert graph.nodes["db.shop.odd"]["columns_unknown"] is True


def on_files(tmp_path, places, *models):
    """The same project on DuckDB, with its sources read straight from files."""
    project(tmp_path, *models)
    manifest = json.loads((path := tmp_path / "manifest.json").read_text())
    manifest["metadata"]["adapter_type"] = "duckdb"
    for name, place in places.items():
        manifest["sources"][f"source.shop.{name}"]["relation_name"] = place
    path.write_text(json.dumps(manifest))
    return Project(tmp_path)


@pytest.mark.parametrize("place", [
    "read_parquet('/landing/orders')",
    "read_csv_auto('/landing/orders/*.csv', header = true)",
    "'orders.parquet'",
    "'s3://landing/orders.parquet'",
])  # fmt: skip
def test_a_file_that_a_source_names_is_that_source(tmp_path, place):
    sql = f"with o as (select * from {place}) select o.amount - o.tax as net from o join {place} x using (id)"
    shop = on_files(tmp_path, {"orders": place, "customers": "'customers.csv'"}, ("total", sql))
    assert origins(shop, "total", "net") == {
        "orders.amount": "transformation",
        "orders.tax": "transformation",
    }


@pytest.mark.parametrize("places", [
    {},
    {"orders": "read_parquet('/landing/order')"},
    dict.fromkeys(RAW, "read_parquet('/landing/orders')"),
])  # fmt: skip
def test_a_file_that_no_source_names_for_certain_is_not_known(tmp_path, places):
    shop = on_files(tmp_path, places, ("total", "select amount from read_parquet('/landing/orders')"))
    graph = make_graph({at: {} for at in shop.items}, [])
    assert "read_parquet('/landing/orders')" in follow(graph, shop)["db.shop.total"].lower()
    assert graph.nodes["db.shop.total"]["columns_unknown"] is True


def test_a_file_beside_a_table_keeps_the_name_it_has_in_the_query(tmp_path):
    place = "read_parquet('/landing/orders')"
    sql = f"select o.amount, c.name from {place} as o left join db.raw.customers as c on c.id = o.customer"
    shop = on_files(tmp_path, {"orders": place}, ("total", sql))
    del shop.columns["db.raw.orders"], shop.columns["db.raw.customers"]
    assert origins(shop, "total", "amount") == {"orders.amount": "identity"}
    assert origins(shop, "total", "name") == {"customers.name": "identity"}


def test_rows_made_on_the_spot_are_no_file(tmp_path):
    shop = on_files(tmp_path, {}, ("total", "select n from generate_series(1, 9) as t(n)"))
    assert origins(shop, "total", "n") == {}


def test_a_column_made_of_something_above_clearance_says_so_and_no_more():
    team = {"name": "team", "formula": "UPPER(team)"}
    salary = {"name": "average", "formula": "AVG(salary)"}
    graph = make_graph(
        {
            "pay": {"sensitivity": "secret"},
            "teams": {"sensitivity": "internal", "columns": [team, salary]},
            "staff": {"sensitivity": "internal"},
        },
        [("pay", "teams"), ("staff", "teams")],
    )  # fmt: skip
    graph.column_edges = {
        ("staff", "team", "teams", "team", "transformation"),
        ("pay", "salary", "teams", "average", "aggregation"),
    }
    seen = for_audience(graph, "internal")
    assert seen.column_edges == {("staff", "team", "teams", "team", "transformation")}
    assert seen.column_gaps == {("teams", "average")}
    assert seen.nodes["teams"]["columns"] == [team, {"name": "average"}]


def test_the_example_writes_its_columns_beside_the_graph(tmp_path):
    main(["collect", "--dbt", str(EXAMPLE / "dbt"), "--out", str(tmp_path / "shop.json")])
    tables = json.loads((tmp_path / "shop" / "columns.json").read_text())["tables"]
    assert tables["platform_small.marts.daily_margin"]["from"]["margin"] == [
        ["platform_small.intermediate.int_paid_orders", "amount", "aggregation"],
        ["platform_small.intermediate.int_paid_orders", "cost", "aggregation"],
    ]


def test_the_example_keeps_columns_above_clearance_out(shop, tmp_path):
    secret = [n["id"] for n in shop.nodes.values() if n["sensitivity"] == "secret"]
    write_columns(tmp_path, for_audience(shop, "internal"), "shop", NOW, "internal")
    text = (tmp_path / "columns.json").read_text()
    assert not [at for at in secret if at in text]
    assert "restricted" in text


def test_a_query_read_before_is_read_again_when_its_tables_changed(tmp_path):
    model = ("copy", "select * from db.raw.customers")
    assert origins(project(tmp_path, model), "copy", "city") == {}
    wider = RAW | {"customers": ["id", "name", "city"]}
    assert origins(project(tmp_path, model, columns=wider), "copy", "city") == {"customers.city": "identity"}
