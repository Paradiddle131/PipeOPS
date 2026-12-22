import json

import pytest
from conftest import EXAMPLE, NOW, make_graph

from pipeops import datahub
from pipeops.audience import for_audience
from pipeops.cli import build
from pipeops.config import Config
from pipeops.output import document, dump

BI = "urn:li:dataset:(urn:li:dataPlatform:superset,Lab.marts.{},PROD)"
SHOP = "urn:li:dataset:(urn:li:dataPlatform:duckdb,{},PROD)"


def fact(urn: str, name: str, value, change: str = "UPSERT") -> dict:
    return {"entityUrn": urn, "changeType": change, "aspectName": name, "aspect": {"json": value}}


def chart(number: int, title: str, *inputs: str) -> dict:
    return fact(f"urn:li:chart:(superset,{number})", "chartInfo", {"title": title, "inputs": list(inputs)})


def lineage(urn: str, *above: str, **more) -> dict:
    return fact(urn, "upstreamLineage", {"upstreams": [{"dataset": a} for a in above], **more})


def dashboard(number: int, title: str, *charts: int) -> dict:
    charts = [f"urn:li:chart:(superset,{c})" for c in charts]
    return fact(f"urn:li:dashboard:(superset,{number})", "dashboardInfo", {"title": title, "charts": charts})


@pytest.fixture
def read(tmp_path):
    def read(*records, tables=("db.marts.sales",)):
        path = tmp_path / "bi.json"
        path.write_text(json.dumps(records))
        known = make_graph({t: {} for t in tables}, [])
        return datahub.collect({"datahub": datahub.Records([path])}, known, "duckdb", Config())

    return read


def test_a_dashboard_reads_the_table_behind_the_tool_s_own_dataset(read):
    field = "urn:li:schemaField:({},{})"
    copied = {
        "upstreams": [field.format(SHOP.format("Lab.marts.sales"), "amount")],
        "downstreams": [field.format(BI.format("sales"), "Revenue")],
    }
    used = {"fields": [{"schemaFieldUrn": field.format(BI.format("sales"), "Revenue")}]}
    graph, _ = read(
        lineage(BI.format("sales"), SHOP.format("Lab.marts.sales"), fineGrainedLineages=[copied]),
        chart(1, "Per day", BI.format("sales")),
        fact("urn:li:chart:(superset,1)", "inputFields", used),
        dashboard(7, "Sales", 1),
    )
    # Superset calls the database by a name of its own.
    assert ("db.marts.sales", "dashboard:superset:7") in graph.edges
    assert graph.nodes["dashboard:superset:7"]["parts"] == [{"name": "Per day", "tables": ["db.marts.sales"]}]
    assert graph.column_edges == {
        ("db.marts.sales", "amount", "dashboard:superset:7", "revenue", "transformation")
    }


def test_what_a_dashboard_shows_from_an_unknown_place_is_said(read):
    graph, left_out = read(
        lineage(BI.format("sales"), SHOP.format("db.marts.sales")),
        chart(1, "Known", BI.format("sales")),
        chart(2, "Uploaded sheet", BI.format("sheet")),
        chart(3, "Elsewhere", "urn:li:dataset:(urn:li:dataPlatform:mysql,hr.people,PROD)"),
        dashboard(1, "Mixed", 1, 2, 3),
        dashboard(2, "Only elsewhere", 3),
    )
    mixed = graph.nodes["dashboard:superset:1"]
    assert mixed["source_unknown"]
    assert [p.get("source_unknown") for p in mixed["parts"]] == [None, True, None]
    assert graph.nodes["mysql://hr"]["parts"] == [{"name": "people"}]
    assert left_out == ["Only elsewhere"]


def test_a_patch_builds_a_dashboard_and_a_deleted_one_is_left_out(read):
    urn = "urn:li:dashboard:(powerbi,reports.1)"
    one = "urn:li:chart:(superset,1)"
    changes = [
        {"op": "add", "path": "/title", "value": "Loss report"},
        {"op": "add", "path": f"/charts/{one}", "value": one},
    ]
    graph, _ = read(
        chart(1, "Known", SHOP.format("db.marts.sales")),
        fact(urn, "dashboardInfo", changes, "PATCH"),
        dashboard(2, "Old", 1),
        fact("urn:li:dashboard:(superset,2)", "status", {"removed": True}),
    )
    assert [n["name"] for n in graph.nodes.values()] == ["Loss report"]


def test_a_sync_through_a_queue_leads_back_to_the_source_system(read):
    queue = "urn:li:dataset:(urn:li:dataPlatform:kafka,shop.orders,PROD)"
    shop = "urn:li:dataset:(urn:li:dataPlatform:mysql,shop.orders,PROD)"
    flows = [f"urn:li:dataFlow:(kafka-connect,{n},PROD)" for n in ("cdc", "sink")]
    jobs = [f"urn:li:dataJob:({flow},orders)" for flow in flows]
    graph, _ = read(
        fact(jobs[0], "dataJobInputOutput", {"inputDatasets": [shop], "outputDatasets": [queue]}),
        fact(
            jobs[1],
            "dataJobInputOutput",
            {"inputDatasets": [queue], "outputDatasets": [SHOP.format("db.raw.orders")]},
        ),
        fact(flows[1], "dataFlowInfo", {"name": "warehouse sink"}),
        tables=("db.raw.orders",),
    )
    assert graph.nodes["mysql://shop"]["parts"] == [{"name": "orders", "tables": ["db.raw.orders"]}]
    assert graph.edges["mysql://shop", "db.raw.orders"]["job"] == "warehouse sink"


def test_a_declared_dashboard_and_the_real_one_are_one_node(tmp_path):
    declared = json.loads((EXAMPLE / "dbt" / "manifest.json").read_text())
    exposure = next(e for e in declared["exposures"].values() if e["type"] == "dashboard")
    table = declared["nodes"][exposure["depends_on"]["nodes"][0]]
    at = ".".join(table[k] for k in ("database", "schema", "alias"))
    platform = declared["metadata"]["adapter_type"]
    path = tmp_path / "bi.json"
    source = f"urn:li:dataset:(urn:li:dataPlatform:{platform},{at},PROD)"
    path.write_text(
        json.dumps([chart(1, "One", source), dashboard(1, exposure["label"] or exposure["name"], 1)])
    )
    graph, _ = build(EXAMPLE / "dbt", [], [], Config.load(EXAMPLE / "pipeops.yml"), NOW, catalogs=[path])
    node = graph.nodes[exposure["unique_id"]]
    assert node["seen_by"] == ["dbt", "datahub"]
    assert node["parts"][0]["name"] == "One"
    assert "dashboard:superset:1" not in graph.nodes
    dump(document(graph, "shop", NOW, "secret"))


def test_a_chart_of_a_secret_table_is_not_named():
    levels = {"sensitivity": "public", "sensitivity_inherited": "public"}
    secret = {"sensitivity": "secret", "sensitivity_inherited": "secret"}
    parts = [
        {"name": "Salaries", "tables": ["pay"]},
        {"name": "pay beside sales", "tables": ["pay", "sales"]},
    ]
    graph = make_graph(
        {"pay": secret, "sales": levels, "board": {**levels, "parts": parts}},
        [("pay", "board"), ("sales", "board")],
    )
    cut = for_audience(graph, "internal")
    assert cut.nodes["board"]["parts"] == [{"name": "[withheld] beside sales", "tables": ["sales"]}]
