"""Records that are damaged, contradict each other or belong elsewhere must not look like a good answer."""

import argparse
import copy
import json
import shutil
import urllib.error
from datetime import timedelta

import pytest
from conftest import EXAMPLE, NOW, make_graph

from pipeops import airflow, cli, dbt, files, kubernetes, live, openlineage, otel, reads, status
from pipeops.config import Config
from pipeops.graph import ConfigError

RESULTS = json.loads((EXAMPLE / "dbt/run_results.json").read_text())


@pytest.fixture(autouse=True)
def nothing_damaged():
    files.damaged.clear()


@pytest.fixture
def collect(tmp_path):
    """The state of each table, by the name it ends with."""
    shutil.copytree(EXAMPLE / "dbt", tmp_path / "dbt")

    def run(*more, now=NOW):
        out = tmp_path / "graph.json"
        args = ["collect", "--dbt", tmp_path / "dbt", "--now", now.isoformat(), "--out", out, *more]
        assert cli.main([str(a) for a in args]) == 0
        nodes = json.loads(out.read_text())["nodes"]
        return {n["id"].rpartition(".")[2]: (n["status"], n.get("status_reason")) for n in nodes}

    return run


def event(run, what, at, out="orders", **facets):
    return {
        "eventType": what, "eventTime": at, "run": {"runId": run, "facets": facets},
        "job": {"namespace": "x", "name": "load"}, "outputs": [{"namespace": "db", "name": out}],
    }  # fmt: skip


def heard(tmp_path, *events):
    path = tmp_path / "events.ndjson"
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return openlineage.collect([path], set()).jobs


def test_a_line_cut_in_the_middle_costs_only_that_line(tmp_path):
    path = tmp_path / "spans.jsonl"
    path.write_text('{"n":1}\n{"n":2,"text":"ab\n{"n":3}\n{"n":4,"te')
    assert [d["n"] for d in files.documents([path])] == [1, 3]
    assert files.damaged == {path}


def test_what_a_run_says_after_its_end_does_not_undo_a_failure(tmp_path):
    [job] = heard(
        tmp_path,
        event("a", "START", "2026-12-22T10:00:00Z"),
        event("a", "FAIL", "2026-12-22T10:02:00Z"),
        event("a", "RUNNING", "2026-12-22T10:01:00Z"),
    )
    assert (job.state, job.end) == ("FAIL", "2026-12-22T10:02:00Z")
    [job] = heard(tmp_path, event("a", "RUNNING", "2026-12-22T10:01:00Z"))
    assert (job.state, job.end) == (None, None)


def test_events_are_told_in_utc_whatever_their_zone(tmp_path):
    times = ("2026-12-22T19:30:00+05:30", "2026-12-22T14:00:00", "2026-12-22T14:00:00Z")
    jobs = heard(tmp_path, *(event(str(n), "COMPLETE", at) for n, at in enumerate(times)))
    assert {job.end for job in jobs} == {"2026-12-22T14:00:00Z"}


def test_tries_that_share_an_id_stay_apart_in_any_order(tmp_path):
    def span(at, name, attempt, start, above=None, state=None, code=0):
        about = {"dag_id": "shop", "dag_run.run_id": "r", "task_id": "load"}
        about |= {"task_instance.state": state} if state else {}
        numbers = {"task_instance.map_index": -1, "task_instance.try_number": attempt}
        return {
            "traceId": "t", "spanId": at, "parentSpanId": above, "name": f"{name}.load",
            "status": {"code": code},
            "startTimeUnixNano": f"{start}000000000", "endTimeUnixNano": f"{start + 5}000000000",
            "attributes": [{"key": f"airflow.{k}", "value": {"stringValue": v}} for k, v in about.items()]
            + [{"key": f"airflow.{k}", "value": {"intValue": v}} for k, v in numbers.items()],
        }  # fmt: skip

    spans = [
        span("same", "task_run", 1, 10, state="up_for_retry", code="STATUS_CODE_ERROR"),
        span("w1", "worker", 1, 11, "same"),
        span("same", "task_run", 2, 20, state="success"),
        span("w2", "worker", 2, 21, "same"),
    ]
    found = []
    for order in (spans, spans[::-1]):
        path = tmp_path / "spans.jsonl"
        path.write_text(json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": order}]}]}))
        found.append(otel.collect([path]))
    assert found[0] == found[1]
    tries = [found[0][f"airflow:shop/r/load#{n}"] for n in (1, 2)]
    assert [t["status"] for t in tries] == ["failed", "ok"]
    assert tries[0]["id"] != tries[1]["id"]


def test_a_pod_without_a_status_is_left_out(tmp_path):
    path = tmp_path / "pods.json"
    path.write_text(json.dumps({"kind": "Pod", "metadata": {"name": "a"}}))
    assert kubernetes.collect([path], {}) == {}


def test_a_run_into_other_tables_says_nothing_about_these(collect, tmp_path):
    before = collect()
    other = copy.deepcopy(RESULTS)
    other["metadata"] |= {"invocation_id": "d" * 32, "generated_at": NOW.isoformat()}
    for result in other["results"]:
        if name := result.get("relation_name"):
            result |= {"status": "error", "relation_name": name.replace("platform_small", "of_ann")}
    (tmp_path / "other.json").write_text(json.dumps(other))
    assert collect("--runs", tmp_path / "dbt/run_results.json", tmp_path / "other.json") == before
    alone, left = dbt.here(tmp_path / "dbt", [tmp_path / "other.json"])
    assert len(alone) == 1 and not left  # Then the manifest is the odd one.


def test_a_source_that_was_fresh_weeks_ago_is_not_known_to_be_now(collect):
    assert collect()["order_lines"][0] == "ok"
    state, reason = collect(now=NOW + timedelta(days=20))["order_lines"]
    assert state == "unknown" and reason.startswith("last checked 2026-12-22")


def test_a_table_read_back_as_its_own_source_ends(collect, tmp_path):
    path = tmp_path / "dbt/manifest.json"
    manifest = json.loads(path.read_text())
    first, then = (manifest["nodes"][f"model.corner_shop.{n}"] for n in ("stg_orders", "int_paid_orders"))
    back = copy.deepcopy(next(iter(manifest["sources"].values())))
    back |= {"unique_id": "source.x", "database": then["database"], "schema": then["schema"]}
    manifest["sources"]["source.x"] = back | {"identifier": then["alias"]}
    first["depends_on"]["nodes"].append("source.x")
    for node in (first, then):
        node |= {"name": f"q_{node['name']}", "original_file_path": "models/some/q.sql"}
        node["fqn"] = ["corner_shop", "some", "q"]
    path.write_text(json.dumps(manifest))
    assert "stg_orders" in collect()


def test_postgres_may_log_in_its_own_zone():
    assert reads._moment("2026-12-22 16:10:00.123 CET") == reads._moment("2026-12-22 15:10:00.123 UTC")
    assert reads._moment("2026-07-22 10:10:00 -05") == reads._moment("2026-07-22 15:10:00")
    with pytest.raises(ConfigError, match="log_timezone"):
        reads._moment("2026-12-22 16:10:00 XYZ")


def test_two_airflows_keep_their_records_apart(tmp_path):
    a, b = (live.AirflowSource(f"http://user:pw@{at}:8080", tmp_path, 14, of=2) for at in ("one", "two"))
    assert a.path != b.path and (a.name, b.name) == ("Airflow at one:8080", "Airflow at two:8080")
    platform = argparse.Namespace(airflow=[a, b])
    a.known, b.known = {"pipelines": [{"dag_id": "sales"}]}, {"pipelines": [{"dag_id": "stock"}]}
    live.Live._share(platform)
    assert (a.problem, b.problem) == (None, None)
    b.known["pipelines"].append({"dag_id": "sales"})
    live.Live._share(platform)
    assert a.problem is None and "sales" in b.problem and not b.silent


def test_only_one_writes_the_same_files(tmp_path):
    held = live.hold(tmp_path / "graph.json")
    with pytest.raises(ConfigError, match="--out"):
        live.hold(tmp_path / "graph.json")
    held.close()
    live.hold(tmp_path / "graph.json").close()


def test_a_damaged_memory_does_not_stop_the_start(tmp_path, follow):
    follow().turn()
    for path in (tmp_path / "state").rglob("*.json"):
        path.write_text("")
    platform = follow()
    platform.turn()
    assert platform.trouble is None and (tmp_path / "out/shop.json").exists()


def test_a_run_deleted_while_it_ran_is_gone(monkeypatch):
    going = {"dag_id": "sales", "dag_run_id": "r1", "state": "running", "start_date": "2026-12-22T09:00:00Z"}
    task = {"dag_id": "sales", "dag_run_id": "r1", "task_id": "load", "map_index": -1, "state": "running"}
    known = {"asked_at": NOW.isoformat(), "dag_runs": [going], "task_instances": [task], "tasks": {}}
    there, asked = True, []

    def get(api, path, **query):
        asked.append(query.get("updated_at_gte"))
        if path == "dags/sales/dagRuns/r1" and not there:
            raise urllib.error.HTTPError(path, 404, "gone", None, None)
        return {k: [] for k in ("dag_runs", "task_instances", "dags", "assets", "event_logs")}

    monkeypatch.setattr(airflow.Api, "get", get)
    monkeypatch.setattr(airflow.Api, "now", lambda api: NOW + timedelta(minutes=1))
    assert airflow.fetch(airflow.Api("http://x"), "2026-12-01", known)["dag_runs"] == [going]
    there = False
    found = airflow.fetch(airflow.Api("http://x"), "2026-12-01", known)
    assert found["dag_runs"] == found["task_instances"] == []
    # Its clock was ahead and is right again: what changed since then has an earlier time than was asked for.
    ahead = known | {"asked_at": (NOW + timedelta(hours=5)).isoformat()}
    asked.clear()
    airflow.fetch(airflow.Api("http://x"), "2026-12-01", ahead)
    assert asked[0] == "2026-12-01"


def test_a_failed_run_that_someone_deletes_is_not_failed_for_ever(monkeypatch, tmp_path):
    """Airflow's own clean-up leaves the last run of a pipeline, unless it was started by hand."""
    gone, notes = set(), []

    def get(api, path, **query):
        if path.rpartition("/")[2] in gone:
            raise urllib.error.HTTPError(path, 404, "gone", None, None)
        empty = {k: [] for k in ("dag_runs", "task_instances", "dags", "assets", "event_logs")}
        return empty | ({"event_logs": notes} if path == "eventLogs" and not query["offset"] else {})

    monkeypatch.setattr(airflow.Api, "get", get)
    monkeypatch.setattr(airflow.Api, "now", lambda api: NOW + timedelta(minutes=1))

    def look(kind):
        """The state of its runs and of what the last one delivers."""
        about = {"dag_id": "sales", "run_type": kind, "state": "failed"}
        runs = [
            about | {"dag_run_id": f"r{n}", "start_date": f"2026-12-22T0{n}:00:00Z",
                     "end_date": f"2026-12-22T0{n}:30:00Z"}
            for n in (1, 2)
        ]  # fmt: skip
        task = runs[1] | {"task_id": "load", "map_index": -1, "try_number": 1, "delivered": "s3://b/f"}
        known = {"asked_at": NOW.isoformat(), "dag_runs": runs, "task_instances": [task], "tasks": {}}
        saved = tmp_path / "airflow.json"
        saved.write_text(json.dumps(airflow.fetch(airflow.Api("http://x"), "2026-12-01", known)))
        jobs = airflow.collect([saved])
        graph = make_graph({"s3://b/f": {"stage": "output"}}, [])
        status.apply(graph, jobs, Config(), NOW)
        return [j.state for j in jobs if j.name == "sales"], graph.nodes["s3://b/f"]["status"]

    assert look("scheduled") == (["FAIL", "FAIL"], "failed")
    gone.add("r2")
    assert look("scheduled") == (["FAIL", "UNKNOWN"], "unknown")
    assert look("manual") == (["FAIL", "FAIL"], "failed")
    notes.append({"event": "delete_dag_run", "dag_id": "sales", "run_id": "r2", "when": NOW.isoformat()})
    assert look("manual") == (["FAIL", "UNKNOWN"], "unknown")
