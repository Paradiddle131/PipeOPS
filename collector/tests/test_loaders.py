"""Which task fills a table that dbt only reads: what is certain, and what is only suggested."""

import json

import pytest
from conftest import make_graph

from pipeops import loaders, reads
from pipeops.openlineage import Job

ORDERS, STOCK = "db.raw.shop_orders", "db.raw.shop_stock"


def task(name, day=1, at="06:00", until="06:10", label=None, state="COMPLETE", after=(), copy=-1):
    dag, _, task_id = name.partition(".")
    about = {
        "dagRun": {"dag_id": dag, "run_id": f"day-{day}"},
        "task": {"task_id": task_id, "upstream_task_ids": list(after)},
        "taskInstance": {"map_index": copy, "try_number": 1},
    }
    start, end = (f"2026-12-{day:02}T{t}:00+00:00" for t in (at, until))
    facets = {"airflow": about, "jobType": {"jobType": "TASK"}}
    key = f"{name}/{day}/{label}"
    return Job(key, name, dag, "AIRFLOW", label, start, end, state, facets=facets, source="airflow")


@pytest.fixture
def graph():
    nodes = {at: {"stage": "raw", "dbt_id": f"source.shop.{at}"} for at in (ORDERS, STOCK)}
    nodes["db.stg.orders"] = {"dbt_id": "model.shop.orders"}
    return make_graph(nodes, [(ORDERS, "db.stg.orders"), (STOCK, "db.stg.orders")])


def saved(tmp_path, *records):
    file = tmp_path / "saved.json"
    file.write_text(json.dumps(list(records) if len(records) != 1 else records[0]))
    return [file]


@pytest.mark.parametrize(
    "uri",
    [
        "postgres://warehouse:5432/db/raw/shop_orders",
        "bigquery://db/raw/shop_orders",
        "snowflake://account/DB/RAW/SHOP_ORDERS",
        "raw.shop_orders",
    ],
)
def test_a_task_fills_what_it_declares(graph, tmp_path, uri):
    load, other = task("shop.load"), task("shop.check")
    records = saved(tmp_path, {"assets": [{"uri": uri, "producers": [["shop", "load"]]}]})
    loaders.connect([load, other], graph, records, [], {})
    assert (load.outputs, other.outputs) == ({ORDERS}, set())


def test_a_table_that_dbt_builds_is_left_to_dbt(graph, tmp_path):
    build = task("shop.build")
    records = saved(tmp_path, {"assets": [{"uri": "stg.orders", "producers": [["shop", "build"]]}]})
    loaders.connect([build], graph, records, [], {})
    assert not build.outputs


def test_a_write_traced_inside_a_task_is_that_tasks(graph):
    first, second = task("shop.load", day=1), task("shop.load", day=2, state="FAIL")
    key = "airflow:shop/day-1/load#1"
    spans = {
        key: {"key": key, "parent": None},
        "request": {"key": "request", "parent": key, "writes": [ORDERS]},
        "elsewhere": {"key": "elsewhere", "parent": None, "writes": [STOCK]},
    }
    loaders.connect([first, second], graph, [], [], spans)
    # the second run failed before it wrote anything
    assert first.outputs == second.outputs == {ORDERS}


def bigquery(at, table="shop_orders", dag="shop", **more):
    into = {"project_id": "db", "dataset_id": "raw", "table_id": table}
    labels = [{"key": "airflow-dag", "value": dag}, {"key": "airflow-task", "value": "land-load"}]
    times = {"creation_time": f"2026-12-01 {at}:00 UTC", "start_time": f"2026-12-01T{at}:00Z"}
    return {"state": "DONE", "job_type": "LOAD", "destination_table": into, "labels": labels, **times, **more}


def test_bigquery_names_the_task_of_a_job(graph, tmp_path):
    load = task("Shop.land.load")
    written = list(
        reads.writes(
            saved(tmp_path, bigquery("06:05", "shop_orders$20261201"), bigquery("09:00", "shop_stock"))
        )
    )
    loaders.connect([load], graph, [], written, {})
    assert load.outputs == {ORDERS}  # Nobody knows a run of it at nine.


def test_two_copies_of_a_task_at_once_leave_it_open_which_one_wrote(graph, tmp_path):
    copies = [task("shop.land.load", label=name, copy=n) for n, name in enumerate(("orders", "stock"))]
    written = list(reads.writes(saved(tmp_path, bigquery("06:05"))))
    loaders.connect(copies, graph, [], written, {})
    assert not any(copy.outputs for copy in copies)


def test_only_what_puts_rows_into_a_table_counts_as_a_write(tmp_path):
    def logged(statement):
        about = {"error_severity": "LOG", "user": "etl", "dbname": "db", "session_id": "1"}
        return about | {"timestamp": "2026-12-01 06:05:00.250 UTC", "message": f"statement: {statement}"}

    statements = (
        "copy raw.shop_orders (id) from stdin with (format csv)", "truncate raw.shop_stock",
        "delete from raw.shop_stock", "select * from raw.shop_stock", "copy raw.shop_stock to stdout",
        "insert into raw.shop_stock values (1)",
    )  # fmt: skip
    found = list(reads.writes(saved(tmp_path, *map(logged, statements))))
    assert [w.table for w in found] == [ORDERS, STOCK]
    assert found[0].at % 60 == 0.25


def runs(*built_by):
    """One run whose tasks built the table made from the raw ones."""
    spans = [{"id": "0", "name": "shop", "kind": "pipeline"}]
    for n, name in enumerate(built_by, 1):
        spans.append({"id": f"t{n}", "parent": "0", "name": name, "kind": "task"})
        spans.append(
            {"id": f"m{n}", "parent": f"t{n}", "kind": "model", "name": "x", "writes": ["db.stg.orders"]}
        )
    return [{"spans": spans}]


def suggested(graph, jobs, written=()):
    loaders.suggest(graph, jobs, runs("dbt"), list(written))
    return {at: n["loader"] for at, n in graph.nodes.items() if n.get("loader")}


def test_the_only_loading_task_before_dbt_is_suggested_for_all_it_reads(graph):
    jobs = [task("shop.make"), task("shop.load_raw", after=["make"]), task("shop.dbt", after=["load_raw"])]
    jobs.append(task("shop.load_report", after=["dbt"]))
    assert suggested(graph, jobs) == dict.fromkeys((ORDERS, STOCK), {"task": "shop.load_raw", "why": "order"})
    assert loaders.lines(graph) == [f'  - {{task: "shop.load_raw", writes: [{ORDERS}, {STOCK}]}}']


def test_a_name_tells_one_loading_task_from_another_and_two_say_nothing(graph):
    jobs = [task("shop.extract", label=f"shop.{name}") for name in ("orders", "returns", "leads")]
    jobs.append(task("shop.dbt", after=["extract"]))
    assert suggested(graph, jobs) == {ORDERS: {"task": "shop.extract[shop.orders]", "why": "name"}}


def test_a_task_named_after_another_table_is_not_suggested(graph):
    jobs = [task("shop.load_shop_orders"), task("shop.dbt", after=["load_shop_orders"])]
    assert set(suggested(graph, jobs)) == {ORDERS}


def test_a_task_that_ran_at_every_write_is_suggested_once_it_was_seen_often(graph):
    def at(days):
        return [
            reads.Write("raw.shop_orders", loaders._seconds(f"2026-12-{d:02}T06:05:00+00:00")) for d in days
        ]

    jobs = [task("night.job", day=day) for day in (1, 2, 3)]
    jobs += [task("night.other", day=day, at="06:04") for day in (1, 2)]
    assert not suggested(graph, jobs, at([1, 2]))
    assert suggested(graph, jobs, at([1, 2, 3, 9])) == {ORDERS: {"task": "night.job", "why": "time"}}


def test_a_task_that_runs_dbt_is_not_suggested_for_being_busy(graph):
    jobs = [task("shop.dbt", day=day) for day in (1, 2, 3)]
    times = [loaders._seconds(f"2026-12-{day:02}T06:05:00+00:00") for day in (1, 2, 3)]
    late = make_graph({"db.raw.other": {"dbt_id": "source.shop.other"}, "db.stg.orders": {}}, [])
    assert suggested(late, jobs, [reads.Write("raw.other", at) for at in times]) == {}


def test_nothing_is_suggested_where_a_task_is_known(graph):
    load = task("shop.load")
    load.outputs = {ORDERS, STOCK}
    assert suggested(graph, [load, task("shop.dbt", after=["load"])]) == {}
