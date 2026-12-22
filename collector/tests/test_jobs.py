import json
from dataclasses import replace

import pytest
from conftest import NOW, make_graph

from pipeops import jobs, openlineage, status
from pipeops.config import Config
from pipeops.graph import ConfigError, Graph
from pipeops.merge import merge

RULES = Config(
    jobs=[
        {"task": "{pipeline}_elt.extract[{source}.{entity}]", "writes": "ds:landing.{source}_{entity}"},
        {"task": "{pipeline}_elt.stage_{stage}.dbt_{stage}", "builds": ["{pipeline}", "{stage}"]},
    ]
)


def airflow(kind, name, at, run="r1", label=None, tasks=None, error=None):
    facets = {"parent": {"root": {"job": {"name": name.split(".")[0]}}}}
    if label:
        facets["airflow"] = {"taskInstance": {"rendered_map_index": label}}
    if tasks:
        facets["airflowState"] = {"tasksState": tasks}
    if error:
        facets["errorMessage"] = {"message": error}
    job = {"name": name, "facets": {"jobType": {"integration": "AIRFLOW"}}}
    return {
        "eventType": kind,
        "eventTime": f"2026-12-22T{at}:00Z",
        "run": {"runId": run, "facets": facets},
        "job": job,
    }


def platform(tmp_path, *events):
    """Two landed tables and two models of the sales pipeline, after these Airflow events."""
    graph = make_graph(
        {
            "db.landing.shop_orders": {"stage": "raw"},
            "db.landing.shop_customers": {"stage": "raw"},
            "db.silver.orders": {"tags": ["sales", "silver"], "run": None},
            "db.silver.leads": {"tags": ["marketing", "silver"]},
        },
        [("db.landing.shop_orders", "db.silver.orders")],
    )
    file = tmp_path / "events.ndjson"
    file.write_text("\n".join(json.dumps(e) for e in events))
    seen = openlineage.collect([file], set(graph.nodes)).jobs
    return graph, jobs.connect(seen, graph, RULES)


def test_a_mapped_task_fills_the_table_its_label_names(tmp_path):
    graph, seen = platform(
        tmp_path,
        airflow("START", "sales_elt.extract", "15:00"),
        airflow("COMPLETE", "sales_elt.extract", "15:01", label="shop.orders"),
    )
    status.apply(graph, seen, RULES, NOW)
    orders = graph.nodes["db.landing.shop_orders"]
    assert (orders["status"], orders["job"], orders["duration_s"]) == ("ok", "sales_elt", 60)
    assert [run["state"] for run in orders["history"]] == ["success"]
    assert graph.nodes["db.landing.shop_customers"]["status"] == "unknown"


def test_a_run_that_airflow_and_openlineage_both_report_counts_once(tmp_path):
    graph, seen = platform(
        tmp_path, airflow("COMPLETE", "sales_elt.extract", "15:01", label="shop.orders", run="r1")
    )
    about = {"dagRun": {"dag_id": "sales_elt", "run_id": "monday"}, "task": {"task_id": "extract"}}
    seen[0].facets["airflow"] = {**about, "taskInstance": {"map_index": 0, "try_number": 1}}
    status.apply(graph, [*seen, replace(seen[0], run_id="r2", source="airflow")], RULES, NOW)
    assert len(graph.nodes["db.landing.shop_orders"]["history"]) == 1


def test_a_file_only_airflow_knows_is_on_the_map_like_any_other():
    file = "gs://out/net_sales/<date>.csv"
    export = openlineage.Job("r1", "export.deliver", "export", "AIRFLOW", outputs={file}, source="airflow")
    events = openlineage.Events(Graph(), [export])
    jobs.add_files([export], events.graph)
    told = Config(consumers=[{"id": "accountant", "reads": [file]}], stand_ins={file: "A test file."})
    node = merge(Graph(), events, told).nodes[file]
    assert (node["name"], node["stage"], node["stand_in"]) == ("net_sales.csv", "output", "A test file.")


def test_a_task_that_builds_with_dbt_reaches_only_its_own_models(tmp_path):
    _, seen = platform(tmp_path, airflow("COMPLETE", "sales_elt.stage_silver.dbt_silver", "15:01"))
    assert seen[0].outputs == {"db.silver.orders"}


def test_a_dbt_task_that_died_before_dbt_reported_fails_its_models(tmp_path):
    task = "sales_elt.stage_silver.dbt_silver"
    graph, seen = platform(
        tmp_path, airflow("START", task, "15:00"), airflow("FAIL", task, "15:02", error="pod evicted")
    )
    orders = graph.nodes["db.silver.orders"]
    status.apply(graph, seen, RULES, NOW)
    assert (orders["status"], orders["status_reason"]) == ("failed", "pod evicted")

    orders["run"] = orders["last_success"] = {"state": "success", "at": "2026-12-22T15:01:00Z"}
    status.apply(graph, seen, RULES, NOW)
    assert orders["status"] == "ok"  # Another table in the task failed, not this one.


def test_a_task_that_never_started_blocks_its_tables(tmp_path):
    tasks = {"extract": "failed", "stage_silver.dbt_silver": "upstream_failed"}
    graph, seen = platform(tmp_path, airflow("FAIL", "sales_elt", "15:05", run="dag", tasks=tasks))
    status.apply(graph, seen, RULES, NOW)
    assert graph.nodes["db.silver.orders"]["status"] == "blocked"


def test_a_rule_that_names_no_table_says_which_rule(tmp_path):
    with pytest.raises(ConfigError, match=r"extract.*landing.shop_ordres"):
        platform(tmp_path, airflow("COMPLETE", "sales_elt.extract", "15:01", label="shop.ordres"))
