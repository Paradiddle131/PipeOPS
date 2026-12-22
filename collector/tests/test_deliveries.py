import json
from datetime import timedelta

import pytest
from conftest import NOW, make_graph
from test_reads import Project

from pipeops import deliveries, readers, reads, status
from pipeops.config import Config
from pipeops.graph import iso
from pipeops.openlineage import Job

AT = "gs://partner/net_sales/<date>.csv"
RAN = iso((NOW - timedelta(hours=2)).timestamp())


def one(name: str, at=NOW, size: int = 9) -> dict:
    return {"bucket": "partner", "name": name, "updated": iso(at.timestamp()), "size": str(size)}


@pytest.fixture
def check(tmp_path):
    """The graph of one delivery whose run went well, held against what is in the bucket."""

    def check(*found: dict):
        path = tmp_path / "files.json"
        path.write_text(json.dumps({"items": list(found)}))
        output = {"stage": "output", "kind": "dataset"}
        graph = make_graph({"db.marts.sales": {"status": "ok"}, AT: output}, [("db.marts.sales", AT)])
        deliveries.add(graph, [str(path)])
        job = Job("1", "deliver", "daily", "PYTHON", start=RAN, end=RAN, state="COMPLETE", outputs={AT})
        status.apply(graph, [job], Config(), NOW)
        return graph

    return check


@pytest.mark.parametrize(
    ("found", "state", "reason"),
    [
        (
            [one("net_sales/2026-12-21.csv", NOW - timedelta(days=1)), one("net_sales/2026-12-22.csv")],
            "ok",
            None,
        ),
        ([one("net_sales/2026-12-22.csv", size=0)], "failed", "the newest file is empty"),
        ([one("net_sales/2026-12-21.csv", NOW - timedelta(days=1))], "failed", "the newest file is from"),
        ([one("else/a.csv")], "unknown", "no file is there now"),
    ],
)
def test_a_run_that_went_well_is_held_against_the_files(check, found, state, reason):
    node = check(*found).nodes[AT]
    assert node["status"] == state
    assert reason in node["status_reason"] if reason else node["status_reason"] is None


def test_files_nobody_reported_are_put_on_the_map_in_few_tiles(check):
    many = [one(f"dump/table_{letter}.csv") for letter in "abcdefghijk"]
    graph = check(
        one("net_sales/2026-12-22.csv"), one("acks/2026-12-21.json"), one("acks/2026-12-22.json"), *many
    )
    strange = {at: n for at, n in graph.nodes.items() if n["seen_by"] == ["files"]}
    assert {at: (n["name"], n["files"]["count"]) for at, n in strange.items()} == {
        "gs://partner/acks/<date>.json": ("acks.json", 2),
        "gs://partner/dump": ("dump", 11),
    }
    assert all(n["source_unknown"] for n in strange.values())


def test_a_listing_has_to_say_where_the_files_are(tmp_path):
    path = tmp_path / "in.json"
    path.write_text(json.dumps([{"Path": "a.csv", "ModTime": "2026-12-22T01:02:03.123456789Z", "Size": 3}]))
    with pytest.raises(deliveries.ConfigError):
        deliveries.read(str(path))
    assert [f.uri for f in deliveries.read(f"sftp://partner/in={path}")] == ["sftp://partner/in/a.csv"]


def test_a_query_that_writes_a_file_is_a_delivery(tmp_path):
    project = Project()
    project.dialect = "bigquery"
    path = tmp_path / "jobs.json"
    to = "uri='gs://partner/2026-12-22/sales-*.csv', format='CSV'"
    export = f"EXPORT DATA OPTIONS({to}) AS SELECT 1 FROM marts.sales"
    job = {"user_email": "loader", "creation_time": RAN, "query": export, "project_id": "db", "state": "DONE"}
    path.write_text(json.dumps(job))
    graph = make_graph({"db.marts.sales": {"kind": "table"}}, [])
    readers.add(graph, reads.collect([path], graph, project, own=["loader"]), Config())
    at = "gs://partner/<date>/sales-*.csv"
    assert ("db.marts.sales", at) in graph.edges
    assert graph.nodes[at]["last_success"]["at"][:16] == RAN[:16]
