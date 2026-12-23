"""dbt's metrics: what each is made of, who asks for them, and which of them a fault reaches."""

import json
import shutil

import pytest
from conftest import EXAMPLE, NOW, make_graph

from pipeops import cli, metrics
from pipeops.audience import for_audience
from pipeops.carried import Flaw, carry
from pipeops.graph import ROWS

SHOP = {f"model.shop.{t}": f"db.shop.{t}" for t in ("orders", "customers", "days")}


def model(name, entities, dimensions, measures=()):
    return {
        "name": name, "depends_on": {"nodes": [f"model.shop.{name}"]},
        "defaults": {"agg_time_dimension": "day"},
        "entities": [{"name": n, "type": t, "expr": e} for n, t, e in entities],
        "dimensions": [{"name": n, "expr": e} for n, e in dimensions], "measures": list(measures),
    }  # fmt: skip


def metric(name, kind, on, label=None, filter=None, **how):
    where = {"where_filters": [{"where_sql_template": filter}]} if filter else None
    return {"name": name, "label": label, "type": kind, "filter": where, "type_params": how,
            "depends_on": {"nodes": on}}  # fmt: skip


ORDERS, CUSTOMERS = "semantic_model.shop.orders", "semantic_model.shop.customers"


def layer(*items):
    models = {
        ORDERS: model(
            "orders", [("order", "primary", "order_id"), ("customer", "foreign", "customer_id")],
            [("day", "ordered_on"), ("status", None)],
            [{"name": "paid", "agg": "sum", "expr": "price * amount"}],
        ),
        CUSTOMERS: model("customers", [("customer", "primary", "id")], [("day", "since"), ("country", None)]),
    }  # fmt: skip
    spine = {"model.shop.days": {"time_spine": {"standard_granularity_column": "date_day"}}}
    manifest = {"metadata": {"adapter_type": "duckdb"}, "nodes": spine, "semantic_models": models}
    return metrics.read(manifest | {"metrics": {f"metric.shop.{i['name']}": i for i in items}}, SHOP)


def simple(name, agg, expr, on=ORDERS, **more):
    return metric(name, "simple", [on], expr=expr, metric_aggregation_params={"agg": agg}, **more)


def made_of(found, name):
    return {(t.rpartition(".")[2], c) for t, c in found[f"metric.shop.{name}"].uses}


def test_a_metric_is_made_of_its_sum_its_day_and_its_filter():
    shipped = {"filter": "{{ Dimension('order__status') }} = 'shipped'"}
    found = layer(simple("revenue", "sum", "price * amount", **shipped), simple("orders", "count", "1"))
    names = {"price", "amount", "status", "ordered_on"}
    assert made_of(found, "revenue") == {("orders", n) for n in names}
    assert (
        found["metric.shop.revenue"].part["formula"] == "sum(price * amount) where order__status = 'shipped'"
    )
    assert made_of(found, "orders") == {("orders", ROWS), ("orders", "ordered_on")}


def test_older_projects_say_it_in_a_measure():
    found = layer(metric("revenue", "simple", [ORDERS], measure={"name": "paid"}))
    assert made_of(found, "revenue") == {("orders", n) for n in ("price", "amount", "ordered_on")}
    assert found["metric.shop.revenue"].part["formula"] == "sum(price * amount)"


def test_a_metric_of_metrics_has_all_that_they_are_made_of():
    revenue, signups = simple("revenue", "sum", "price"), simple("signups", "count", "id", CUSTOMERS)
    both = ["metric.shop.revenue", "metric.shop.signups"]
    names = {"numerator": {"name": "revenue"}, "denominator": {"name": "signups"}}
    so_far = metric("so_far", "cumulative", both[:1])
    found = layer(revenue, signups, metric("per_signup", "ratio", both, **names), so_far)
    alone = made_of(found, "revenue")
    assert made_of(found, "per_signup") == alone | made_of(found, "signups")
    assert made_of(found, "so_far") == alone | {("days", "date_day")}
    assert found["metric.shop.per_signup"].part["formula"] == "revenue / signups"


def test_a_filter_can_ask_for_another_table_or_another_metric():
    dutch = simple("dutch", "sum", "price", filter="{{ Dimension('order__customer__country') }} = 'NL'")
    often = simple("often", "sum", "price", filter="{{ Metric('orders', group_by=['customer']) }} >= 2")
    found = layer(dutch, often, simple("orders", "count", "1"))
    assert ("customers", "country") in made_of(found, "dutch")
    assert ("orders", ROWS) in made_of(found, "often")


def test_a_fault_reaches_the_metrics_that_use_it():
    found = layer(
        simple("revenue", "sum", "price", label="Revenue"), simple("signups", "count", "id", CUSTOMERS)
    )
    graph = make_graph({at: {} for at in SHOP.values()} | {"agent": {"stage": "output"}}, [])
    metrics.show(graph, "agent", found.values(), "yaml")

    def hit(*flaws):
        names = {p["name"] for p in graph.nodes["agent"]["parts"]}
        return {n for c in carry(graph, [Flaw(*f) for f in flaws], {}) for n in names & {*c["columns"]}}

    assert hit(("db.shop.orders", "price")) == {"Revenue"}
    assert hit(("db.shop.customers",)) == {"signups"}
    assert hit(("db.shop.orders", "status")) == set()


def test_two_with_one_label_go_by_their_names():
    found = layer(
        *(simple(name, "sum", "price", label="Revenue") for name in ("net", "gross")),
        simple("orders", "count", "1", label="Orders"),
    )
    assert [m.part["name"] for m in found.values()] == ["net", "gross", "Orders"]


def test_what_nobody_asks_for_stands_beside_its_tables():
    found = layer(simple("revenue", "sum", "price"), simple("signups", "count", "id", CUSTOMERS))
    graph = make_graph(
        {"db.shop.orders": {"domain": "web_sales"}, "db.shop.customers": {}, "agent": {"stage": "output"}}, []
    )
    metrics.show(graph, "agent", [found["metric.shop.signups"]], "yaml")
    metrics.add_unread(graph, found)
    [(at, node)] = [(at, n) for at, n in graph.nodes.items() if n.get("kind") == "metrics"]
    assert (at, node["name"], node["domain"]) == ("metrics:web_sales", "Web sales metrics", "web_sales")
    assert [p["metric"] for p in node["parts"]] == ["revenue"]


def test_a_metric_of_a_closed_table_is_left_out_everywhere():
    found = layer(simple("revenue", "sum", "price"), simple("signups", "count", "id", CUSTOMERS))
    open_ = {"sensitivity": "public", "sensitivity_inherited": "public"}
    for closed in ("confidential", "secret"):
        shut = {"sensitivity": closed, "sensitivity_inherited": closed}
        nodes = {"db.shop.orders": open_, "db.shop.customers": shut, "agent": {**open_, "stage": "output"}}
        graph = make_graph(nodes, [])
        metrics.show(graph, "agent", found.values(), "yaml")
        seen = for_audience(graph, "internal")
        assert [p["name"] for p in seen.nodes["agent"]["parts"]] == ["revenue"]
        assert "signups" not in str((seen.column_edges, seen.column_gaps))
        assert "country" not in str((seen.column_edges, seen.column_gaps))


@pytest.fixture
def collect(tmp_path):
    shutil.copytree(EXAMPLE / "dbt", tmp_path / "dbt")
    path = tmp_path / "dbt" / "manifest.json"
    manifest = json.loads(path.read_text())
    sales = "semantic_model.corner_shop.daily_sales"
    manifest["semantic_models"] = {
        sales: {**model("daily_sales", [], []), "depends_on": {"nodes": ["model.corner_shop.daily_sales"]}}
    }
    items = [simple("revenue", "sum", "revenue", sales), simple("days", "count", "1", sales)]
    manifest["metrics"] = {f"metric.corner_shop.{i['name']}": i for i in items}
    board = manifest["exposures"]["exposure.corner_shop.sales_dashboard"]
    board["depends_on"]["nodes"].append("metric.corner_shop.revenue")
    path.write_text(json.dumps(manifest))

    def run(reads):
        config = tmp_path / "pipeops.yml"
        config.write_text(f"consumers: [{{id: agent, name: Agent, reads: [{reads}]}}]")
        out = tmp_path / "shop.json"
        given = ("--dbt", tmp_path / "dbt", "--config", config, "--out", out, "--now", NOW.isoformat())
        code = cli.main(["collect", *map(str, given)])
        if code:
            return None
        nodes = {n["id"]: n for n in json.loads(out.read_text())["nodes"]}
        return {at: [p["metric"] for p in n["parts"]] for at, n in nodes.items() if n.get("parts")}

    return run


def test_a_dashboard_and_an_agent_say_which_they_ask_for(collect, capsys):
    board = {"exposure.corner_shop.sales_dashboard": ["revenue"]}
    assert collect("metrics") == board | {"consumer:agent": ["days", "revenue"]}
    one = collect("metric.corner_shop.revenue")
    [(tile, left)] = [(at, names) for at, names in one.items() if at.startswith("metrics:")]
    assert left == ["days"]
    assert one == board | {"consumer:agent": ["revenue"], tile: ["days"]}
    assert collect("metric.corner_shop.gone") is None
    assert "dbt has no metric.corner_shop.gone" in capsys.readouterr().err
