"""Which loaded columns could go empty without a dbt test that notices."""

import pytest
from conftest import make_graph
from test_columns import RAW, project

from pipeops import unwatched
from pipeops.audience import for_audience
from pipeops.columns import follow

DAILY = """select placed_at as day, sum(amount) as sales, sum(tax) as tax
from db.raw.orders where state = 'paid' group by placed_at"""
MODELS = [("daily", DAILY), ("people", "select id, name from db.raw.customers")]
NULLS = "select {1} from {0} where {1} is null"
SUMS = """select a.total from (select sum({0}) as total from {1}) a
cross join (select sum({2}) as total from {3}) b where a.total <> b.total"""


def test_of(sql, table, name="own", column=None):
    return {
        "resource_type": "test", "unique_id": f"test.shop.{name}.{column}", "compiled_code": sql,
        "test_metadata": {"name": name}, "column_name": column, "depends_on": {"nodes": [table]},
    }  # fmt: skip


test_of.__test__ = False


def unseen(tmp_path, *tests, reader="daily", clearance=None, **about):
    shop = project(tmp_path, *MODELS)
    shop.tests = list(tests)
    names = {at: {"columns": [{"name": c} for c in RAW.get(at.split(".")[-1], [])]} for at in shop.items}
    links = [("db.raw.orders", "db.shop.daily"), ("db.raw.customers", "db.shop.people")]
    board = {"board": {"stage": "output", "sensitivity": "internal", **about}}
    graph = make_graph({**names, **board}, [*links, (f"db.shop.{reader}", "board")])
    for node in graph.nodes.values():
        node.setdefault("sensitivity", "internal")
    follow(graph, shop)
    unwatched.add(graph, shop)
    if clearance:
        graph = for_audience(graph, clearance)
    return {
        f"{at.split('.')[-1]}.{c['name']}"
        for at, n in graph.nodes.items() for c in n["columns"] if c.get("unwatched")
    }  # fmt: skip


ID = test_of(NULLS.format("db.raw.orders", "id"), "source.shop.orders", "not_null", "id")
SALES = test_of(NULLS.format("db.shop.daily", "sales"), "model.shop.daily", "not_null", "sales")


def test_a_column_that_reaches_a_dashboard_and_no_test_reads_is_named(tmp_path):
    # Without a state or a day there are other rows, so the test on the sales may notice.
    assert unseen(tmp_path, SALES) == {"orders.tax"}
    assert unseen(tmp_path, ID, reader="people") == {"customers.id", "customers.name"}


def test_tests_that_skip_missing_values_do_not_count(tmp_path):
    allowed = "select tax from db.shop.daily where tax not in (0, 21)"
    skips = test_of(allowed, "model.shop.daily", "accepted_values", "tax")
    assert unseen(tmp_path, SALES, skips) == {"orders.tax"}
    assert unseen(tmp_path, SALES, test_of(allowed, "model.shop.daily")) == set()


def test_a_comparison_of_two_tables_only_sees_what_went_wrong_in_between(tmp_path):
    same = SUMS.format("tax", "db.raw.orders", "tax", "db.shop.daily")
    assert unseen(tmp_path, SALES, test_of(same, "model.shop.daily")) == {"orders.tax"}


@pytest.mark.parametrize("sql", [None, "select from where"])
def test_a_test_nobody_can_read_may_notice(tmp_path, sql):
    assert unseen(tmp_path, SALES, test_of(sql, "model.shop.daily")) == set()
    assert unseen(tmp_path, SALES, test_of(sql, "model.shop.daily", "in_range", "sales")) == {"orders.tax"}


def test_nothing_is_said_without_tests_or_about_a_dashboard_that_is_not_shown(tmp_path):
    assert unseen(tmp_path) == set()
    assert unseen(tmp_path, SALES, clearance="internal") == {"orders.tax"}
    assert unseen(tmp_path, SALES, clearance="internal", sensitivity="secret") == set()
