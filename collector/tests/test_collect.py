import json

import pytest
from conftest import EXAMPLE, NOW

from pipeops import dbt, openlineage
from pipeops.cli import build, main
from pipeops.config import Config, ConfigError
from pipeops.graph import Graph, file_name, uri_address
from pipeops.merge import collect_config, merge
from pipeops.openlineage import Events


def test_one_table_reported_by_two_tools_is_one_node(shop):
    orders = shop.nodes["platform_small.staging.stg_orders"]
    assert orders["seen_by"] == ["dbt", "openlineage"]
    assert len(shop.nodes) == 21
    assert len(shop.edges) == 23


def test_path_runs_from_the_source_system_to_the_recipient(shop):
    parents = shop.parents()
    reached, stack = set(), ["consumer:mail_agency"]
    while stack:
        for parent in parents[stack.pop()]:
            if parent not in reached:
                reached.add(parent)
                stack.append(parent)
    assert "system:shop" in reached


def test_sources_are_raw_and_a_late_one_is_stale(shop):
    products = shop.nodes["platform_small.raw.products"]
    assert products["stage"] == "raw"
    assert products["status"] == "stale"


def test_the_same_table_name_in_another_database_stays_apart(tmp_path):
    def event(namespace):
        return {
            "eventType": "COMPLETE",
            "eventTime": "2026-12-22T00:00:00Z",
            "run": {"runId": namespace},
            "job": {"name": "copy"},
            "inputs": [{"namespace": namespace, "name": "crm.public.leads"}],
            "outputs": [{"namespace": "postgres://warehouse:5432", "name": "dwh.raw.leads"}],
        }

    file = tmp_path / "events.ndjson"
    file.write_text(json.dumps(event("postgres://crm:5432")) + "\n")
    graph = openlineage.collect([file], {"dwh.raw.leads"}).graph
    assert set(graph.edges) == {("postgres://crm:5432/crm.public.leads", "dwh.raw.leads")}


def test_a_landed_file_is_the_table_dbt_reads_it_as(tmp_path):
    link = {"identifiers": [{"namespace": "duckdb", "name": "landed.leads", "type": "TABLE"}]}
    written = {"namespace": "file", "name": "/landing/leads.parquet", "facets": {"symlinks": link}}
    about = {"run": {"runId": "1"}, "job": {"name": "fetch"}, "inputs": [], "outputs": [written]}
    file = tmp_path / "events.ndjson"
    file.write_text(json.dumps({"eventType": "COMPLETE", "eventTime": "2026-12-22T00:00:00Z", **about}))
    found = openlineage.collect([file], {"dwh.landed.leads", "dwh.raw.orders"})
    assert [j.outputs for j in found.jobs] == [{"dwh.landed.leads"}]


def test_a_source_is_known_by_its_address_also_when_its_path_starts_with_a_slash(tmp_path):
    read = {"namespace": "https://data.city.org", "name": "/resource/leads.csv"}
    about = {"run": {"runId": "1"}, "job": {"name": "fetch"}, "inputs": [read], "outputs": []}
    file = tmp_path / "events.ndjson"
    file.write_text(json.dumps({"eventType": "COMPLETE", "eventTime": "2026-12-22T00:00:00Z", **about}))
    (job,) = openlineage.collect([file], set()).jobs
    assert job.inputs == {"https://data.city.org/resource/leads.csv"}


def test_a_file_written_every_day_is_one_node():
    for path, address, name in (
        ("out/net_sales/2026-12-10.csv", "out/net_sales/<date>.csv", "net_sales.csv"),
        ("out/sales_20261210.csv", "out/sales_<date>.csv", "sales.csv"),
        ("out/dt=2026-12-10/part-0.parquet", "out/dt=<date>/part-0.parquet", "part-0.parquet"),
        ("out/order-202612109.csv", "out/order-202612109.csv", "order-202612109.csv"),
    ):
        assert (uri_address(path), file_name(path)) == (address, name)


def test_a_misspelt_reference_names_the_entry(shop):
    config = Config(systems=[{"id": "till", "name": "Till", "feeds": ["ds:raw.till_exprot"]}])
    with pytest.raises(
        ConfigError, match="system:till: nothing in the platform is called ds:raw.till_exprot"
    ):
        collect_config(config, set(shop.nodes))


def test_a_file_that_no_run_has_written_yet_is_there_and_not_known(shop):
    file = "gs://out/sales/<date>.csv"
    reader = {"id": "accountant", "name": "Accountant", "reads": [file]}
    graph = collect_config(Config(consumers=[reader]), set(shop.nodes))
    assert (file, "consumer:accountant") in graph.edges
    assert (graph.nodes[file]["name"], graph.nodes[file]["stage"]) == ("sales.csv", "output")


def test_an_unknown_setting_is_refused(tmp_path):
    file = tmp_path / "pipeops.yml"
    file.write_text("sytems: []\n")
    with pytest.raises(ConfigError, match="sytems"):
        Config.load(file)


def test_people_are_cleared_for_a_label_that_exists(tmp_path):
    file = tmp_path / "pipeops.yml"
    file.write_text("cleared: {analysts: privat}\n")
    with pytest.raises(ConfigError, match="privat"):
        Config.load(file)


def test_command_writes_a_graph_that_matches_the_schema(tmp_path, capsys):
    out = tmp_path / "graph.json"
    arguments = ["collect", "--dbt", str(EXAMPLE / "dbt"), "--config", str(EXAMPLE / "pipeops.yml")]
    assert main([*arguments, "--events", str(EXAMPLE / "openlineage.ndjson.gz"), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["counts"]["nodes"] == 21


def test_dbt_files_alone_are_enough(tmp_path):
    out = tmp_path / "graph.json"
    assert main(["collect", "--dbt", str(EXAMPLE / "dbt"), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["counts"]["nodes"] > 10


@pytest.mark.parametrize("command", ["compile", "generate", "show"])
def test_results_of_a_command_that_builds_nothing_say_nothing_about_tables(tmp_path, command):
    results = json.loads((EXAMPLE / "dbt" / "run_results.json").read_text())
    results["args"]["which"] = command
    saved = tmp_path / "run_results.json"
    saved.write_text(json.dumps(results))
    graph, runs = build(EXAMPLE / "dbt", [saved], [], Config(), NOW)
    assert not runs
    assert not any(
        n.get("last_run_at") or n["status"] == "ok" for n in graph.nodes.values() if n["kind"] == "model"
    )


def test_a_stand_in_says_so_on_what_dbt_declared(shop):
    exposure = next(n for n in shop.nodes.values() if n["kind"] == "dashboard")
    config = Config(stand_ins={exposure["dbt_id"]: "No dashboard exists."})
    graph = merge(dbt.collect(EXAMPLE / "dbt", [], config), Events(Graph(), []), config)
    assert graph.nodes[exposure["id"]]["stand_in"] == "No dashboard exists."
