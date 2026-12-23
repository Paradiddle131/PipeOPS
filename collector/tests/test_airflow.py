"""Asking Airflow again only for what changed."""

import json
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from conftest import EXAMPLE, make_graph
from test_actions import BUILD

from pipeops import airflow, status
from pipeops.answers import add_answers
from pipeops.cli import build
from pipeops.config import Config
from pipeops.graph import parse_time

NOW = datetime(2026, 12, 21, 3, 0, tzinfo=UTC)
RUN = {"dag_id": "sales", "dag_run_id": "r1", "run_type": "scheduled", "start_date": "2026-12-21T02:00:00Z"}
TASK = {"dag_id": "sales", "dag_run_id": "r1", "map_index": -1, "try_number": 1, "state": "success"}


class Airflow:
    """Answers as Airflow does, and notes what it was asked."""

    def __init__(self, monkeypatch):
        self.runs, self.tasks, self.earlier, self.asked, self.assets, self.events = ([] for _ in range(6))
        monkeypatch.setattr(airflow.Api, "_sign_in", lambda api: None)
        monkeypatch.setattr(airflow.Api, "now", lambda api: NOW)
        monkeypatch.setattr(airflow.Api, "get", self.get)

    def get(self, path, **query):
        self.asked.append((path, query))
        if path.endswith("/tries"):
            return {"task_instances": self.earlier}
        if path.endswith("/taskInstances"):
            return {"task_instances": [] if query["offset"] else self.tasks}
        if path.endswith("/dagRuns"):
            return {"dag_runs": [] if query["offset"] else self.runs}
        if path.endswith("/tasks"):
            return {"tasks": [{"task_id": "load", "downstream_task_ids": []}]}
        if path == "eventLogs":
            return {"event_logs": [] if query["offset"] else self.events}
        if path == "assets":
            return {"assets": [] if query["offset"] else self.assets}
        if path == "dags":
            return {"dags": [] if query["offset"] else [{"dag_id": "shop", "is_paused": False, "tags": []}]}
        return {"content": []}


def test_only_changes_are_asked_for_and_the_rest_stays(monkeypatch):
    there = Airflow(monkeypatch)
    there.runs = [RUN | {"state": "running"}]
    there.tasks = [TASK | {"task_id": "load", "try_number": 0, "state": None}, TASK | {"task_id": "plan"}]
    first = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14")
    assert there.asked[0][1]["updated_at_gte"] == "2026-12-14"

    there.runs = [RUN | {"state": "success"}]
    there.tasks = [TASK | {"task_id": "load", "map_index": n} for n in (0, 1)]
    there.asked.clear()
    second = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14", first)
    assert there.asked[0][1]["updated_at_gte"] == "2026-12-21T02:59:30+00:00"
    assert [r["state"] for r in second["dag_runs"]] == ["success"]
    assert second["pipelines"] == [{"dag_id": "shop", "is_paused": False}]
    # the one record that stood for all copies of a task is gone once Airflow knows the copies
    assert [(t["task_id"], t["map_index"]) for t in second["task_instances"]] == [
        ("load", 0), ("load", 1), ("plan", -1),
    ]  # fmt: skip


def test_a_new_try_joins_the_ones_before(monkeypatch):
    there = Airflow(monkeypatch)
    there.runs, there.tasks = [RUN], [TASK | {"task_id": "load", "state": "up_for_retry"}]
    first = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14")
    there.runs, there.earlier = [], [TASK | {"task_id": "load", "state": "failed"}]
    says = {"rendered_fields": {"bash_command": "dbt build"}}  # Airflow has it for the last try only.
    there.tasks = [TASK | {"task_id": "load", "try_number": 2, "state": "running"} | says]
    second = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14", first)
    assert sorted((t["try_number"], t["state"], t["runs_dbt"]) for t in second["task_instances"]) == [
        (1, "failed", True), (2, "running", True),
    ]  # fmt: skip


def test_a_failed_try_counts_only_when_airflow_gives_up(tmp_path):
    ends = {"start_date": "2026-12-21T02:00:00Z", "end_date": "2026-12-21T02:01:00Z", "delivered": "s3://b/f"}
    done = TASK | ends | {"task_id": "load", "dag_run_id": "r0"}
    first = done | {"dag_run_id": "r1", "start_date": "2026-12-21T02:30:00Z", "error": "no answer"}

    def told(*tasks):
        saved = {"dag_runs": [], "task_instances": [done, *tasks], "tasks": {}}
        (tmp_path / "a.json").write_text(json.dumps(saved))
        graph = make_graph({"s3://b/f": {"stage": "output"}}, [])
        status.apply(graph, airflow.collect([tmp_path / "a.json"]), Config(), NOW)
        return graph.nodes["s3://b/f"]["status"]

    assert told(first | {"state": "up_for_retry"}) == "ok"
    again = first | {
        "try_number": 2,
        "state": "running",
        "start_date": "2026-12-21T02:40:00Z",
        "end_date": None,
    }
    assert told(first | {"state": "failed"}, again) == "ok"
    assert (
        told(first | {"state": "failed"}, again | {"state": "failed", "end_date": ends["end_date"]})
        == "failed"
    )


def test_a_task_of_cosmos_says_what_its_dbt_did(monkeypatch, tmp_path):
    """Cosmos runs dbt in a folder that is gone afterwards, so its log is all there is."""
    there = Airflow(monkeypatch)
    said = [line.split(" ", 1) for line in BUILD.lstrip("\ufeff").splitlines()]
    log = [
        {"timestamp": at, "event": text, "level": "info"} for at, text in said if "[" in text or "=" in text
    ]
    log += [{"timestamp": said[-1][0], "event": "\n".join(["It failed.", *(text for _, text in said)])}]
    monkeypatch.setattr(airflow.Api, "log", lambda *_: log)
    there.runs = [
        RUN | {"dag_run_id": run, "state": state, "start_date": f"2026-12-2{day}T04:19:00Z"}
        for run, state, day in (("r1", "success", 2), ("r2", "failed", 3))
    ]
    done = {"start_date": "2026-12-22T04:20:00Z", "end_date": "2026-12-22T04:20:18Z"}
    there.tasks = [
        TASK | done | {"task_id": "dbt.all.run", "operator_name": "DbtRunLocalOperator"},
        TASK | {"task_id": "dbt.all.run", "dag_run_id": "r2", "state": "upstream_failed", "try_number": 0},
        TASK | done | {"task_id": "tidy", "operator_name": "DbtRunOperationLocalOperator"},
    ]
    saved = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14")
    assert [len(t.get("dbt") or []) for t in saved["task_instances"]] == [1, 0, 0]
    records = tmp_path / "airflow.json"
    records.write_text(json.dumps(saved))
    graph, ran = build(EXAMPLE / "dbt", [], [], Config(), NOW, [records])
    nodes = {n["name"]: n for n in graph.nodes.values()}
    assert nodes["int_paid_orders"]["rows"] == 512
    spans = {s["step"]: s for s in next(t for t in ran if len(t["spans"]) > 3)["spans"]}
    assert spans["sales/dbt.all.run/dbt build/int_paid_orders"]["status"] == "ok"
    # The day that did not get to it still says which tables it holds up.
    assert nodes["stg_orders"]["status"] == "blocked"

    # A results file that was kept knows more than the log of the same run.
    kept = json.loads((EXAMPLE / "dbt" / "run_results.json").read_text())
    kept["metadata"] |= {
        "invocation_started_at": "2026-12-22T04:20:09Z", "generated_at": "2026-12-22T04:20:18Z",
    }  # fmt: skip
    (tmp_path / "run_results.json").write_text(json.dumps(kept))
    _, ran = build(EXAMPLE / "dbt", [tmp_path / "run_results.json"], [], Config(), NOW, [records])
    assert sum(s["name"] == "dbt build" for t in ran for s in t["spans"]) == 1


def test_a_copy_of_a_task_has_its_usual_name_while_it_runs(tmp_path):
    def copies(day, *names):
        about = TASK | {"task_id": "load", "dag_run_id": f"r{day}", "start_date": f"2026-12-{day}T02:00:00Z"}
        return [
            about | {"map_index": n} | ({"rendered_map_index": x} if x else {}) for n, x in enumerate(names)
        ]

    before = [t for day, other in ((11, "a"), (12, "b"), (13, "c")) for t in copies(day, "orders", other)]
    saved = {"dag_runs": [], "task_instances": [*before, *copies(14, None, None)], "tasks": {}}
    (tmp_path / "a.json").write_text(json.dumps(saved))
    last = [j.label for j in airflow.collect([tmp_path / "a.json"]) if j.start.startswith("2026-12-14")]
    assert last == ["orders", None]


def test_the_tables_that_tasks_declare_are_kept(monkeypatch):
    platform = Airflow(monkeypatch)
    fills = [{"dag_id": "shop", "task_id": "load", "created_at": "2026-12-01T00:00:00Z"}]
    platform.assets = [{"uri": "raw.orders", "producing_tasks": fills}, {"uri": "x", "producing_tasks": []}]
    saved = airflow.fetch(airflow.Api("http://airflow"), "2026-12-01T00:00:00Z")
    assert saved["assets"] == [{"uri": "raw.orders", "producers": [["shop", "load"]]}]


def test_an_account_that_may_not_see_assets_gets_everything_else(monkeypatch):
    platform = Airflow(monkeypatch)

    def get(api, path, **query):
        if path == "assets":
            raise urllib.error.HTTPError("http://airflow", 403, "Forbidden", None, None)
        return platform.get(path, **query)

    monkeypatch.setattr(airflow.Api, "get", get)
    assert airflow.fetch(airflow.Api("http://airflow"), "2026-12-01T00:00:00Z")["assets"] == []


def test_the_first_time_a_pipeline_that_runs_seldom_comes_with_its_last_runs(monkeypatch):
    Airflow(monkeypatch)
    monthly = [
        RUN | {"dag_id": "shop", "dag_run_id": f"m{n}", "end_date": f"2026-{n:02}-01T00:00:00Z"}
        for n in range(1, 13)
    ]
    others = airflow.Api.get

    def get(path, **query):
        if path == "dags/shop/dagRuns":
            return {"dag_runs": monthly[::-1][: query["limit"]]}
        if path.startswith("dags/shop/dagRuns/") and not query.get("offset"):
            return {
                "task_instances": [
                    TASK | {"dag_id": "shop", "dag_run_id": path.split("/")[3], "task_id": "load"}
                ]
            }
        return others(path, **query)

    monkeypatch.setattr(airflow.Api, "get", lambda api, path, **query: get(path, **query))
    first = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14")
    assert len(first["dag_runs"]) == len(first["task_instances"]) == airflow.LAST
    kept = airflow.recent(airflow.fetch(airflow.Api("http://airflow"), "2026-12-14", first), NOW)
    assert len(kept["dag_runs"]) == airflow.LAST


def test_a_task_that_was_cleared_has_not_begun_yet(tmp_path):
    """Airflow keeps the dates of the time before until it starts again."""
    before = {"start_date": "2026-12-21T02:00:00Z", "end_date": "2026-12-21T02:00:00Z"}
    states = {"record": None, "send": "queued", "wait": "deferred"}
    tasks = [TASK | before | {"task_id": task, "state": state} for task, state in states.items()]
    (tmp_path / "a.json").write_text(json.dumps({"dag_runs": [], "task_instances": tasks, "tasks": {}}))
    starts = {j.name: j.start for j in airflow.collect([tmp_path / "a.json"])}
    assert starts == {"sales.record": "", "sales.send": "", "sales.wait": before["start_date"]}


def test_a_state_that_airflow_never_had_before_is_not_known_once_the_task_is_over():
    task = TASK | {"state": "a new word", "start_date": "2026-12-21T02:00:00Z"}
    assert airflow._state(task) == "QUEUED"
    assert airflow._state(task | {"end_date": "2026-12-21T02:01:00Z"}) == "UNKNOWN"


DAY = {"start_date": "2026-12-21T02:01:00Z", "end_date": "2026-12-21T02:02:00Z", "operator_name": "@task"}


def noted(what, at, task="load", **about):
    return {"event": what, "when": at, "dag_id": "sales", "run_id": "r1", "task_id": task, **about}


def looked(there, known=None):
    found = airflow.fetch(airflow.Api("http://airflow"), "2026-12-14", known)
    return found, {(t["task_id"], t["try_number"]): t.get("marked") for t in found["task_instances"]}


@pytest.mark.parametrize("ahead", [0, 5, -5])  # Hours that its clock is ahead.
def test_success_that_someone_gave_by_hand_is_told_from_the_real_one(monkeypatch, ahead):
    """As Airflow 3.3 writes it down. Of tasks marked in bulk it keeps nothing but that they had failed."""
    there = Airflow(monkeypatch)
    monkeypatch.setattr(airflow.Api, "ahead", timedelta(hours=ahead))
    own = {"map_index": -1, "try_number": 1}
    asks = {"extra": '{"new_state": "success", "method": "PATCH"}'}
    there.runs = [RUN | {"state": "success"}]
    there.tasks = [
        TASK | DAY | {"task_id": "begin", "try_number": 0, "operator_name": "EmptyOperator"},
        *(TASK | DAY | {"task_id": at} for at in ("fine", "refused", "load", "slow")),
        TASK | DAY | {"task_id": "again", "try_number": 2},
        TASK | DAY | {"task_id": "after", "try_number": 0},
    ]
    there.events = [
        noted("failed", "2026-12-21T02:02:00Z", **own),
        noted("failed", "2026-12-21T01:30:00Z", "again", **own),
        noted("patch_task_instance", "2026-12-21T02:01:30Z", "slow", **asks),
        noted("patch_task_instance", "2026-12-21T02:40:00Z", "refused", **asks),  # It was done already.
        noted("patch_task_instance", "2026-12-21T02:01:30Z", "fine", extra='{"note": "slow today"}'),
    ]
    found, marked = looked(there)
    assert {at: how for (at, _), how in marked.items() if how} == {
        "load": "failed", "slow": "stopped", "after": "never ran",
    }  # fmt: skip
    there.events = []
    assert looked(there, found)[1] == marked  # Something else about them changed.


def test_a_failure_marked_later_is_known_without_the_log_of_events(monkeypatch):
    there = Airflow(monkeypatch)
    there.runs, there.tasks = (
        [RUN | {"state": "failed"}],
        [TASK | DAY | {"task_id": "load", "state": "failed"}],
    )
    first, _ = looked(there)
    there.runs, there.tasks = [RUN | {"state": "success"}], [TASK | DAY | {"task_id": "load"}]
    second, marked = looked(there, first)
    assert marked == {("load", 1): "failed"} and second["dag_runs"][0]["marked"]
    # Deleted, and made again under the same name.
    there.tasks = [TASK | DAY | {"task_id": "load", "start_date": "2026-12-21T02:01:30Z"}]
    assert looked(there, first)[1] == {("load", 1): None}


def test_what_is_marked_by_hand_and_what_was_built_on_it_is_not_known(tmp_path):
    def task(run, name, hour, **about):
        times = {"start_date": f"2026-12-21T0{hour}:00:00Z", "end_date": f"2026-12-21T0{hour}:10:00Z"}
        return TASK | times | {"dag_run_id": run, "task_id": name, "delivered": f"s3://b/{name}"} | about

    def told(*tasks, run=None):
        runs = [RUN | {"state": "success", "end_date": "2026-12-21T02:20:00Z"} | (run or {})]
        (tmp_path / "a.json").write_text(json.dumps({"dag_runs": runs, "task_instances": tasks, "tasks": {}}))
        graph = make_graph(
            {"s3://b/raw": {"stage": "raw"}, "s3://b/built": {"stage": "model"}},
            [("s3://b/raw", "s3://b/built")],
        )
        jobs = airflow.collect([tmp_path / "a.json"])
        status.apply(graph, jobs, Config(), NOW)
        return [n["status"] for n in graph.nodes.values()], jobs

    marked = task("r1", "raw", 1, marked="failed", error="no answer")
    states, jobs = told(marked, task("r1", "built", 2))
    assert states == ["unknown", "unknown"]
    assert {j.state for j in jobs if j.name == "sales"} == {"UNKNOWN"}
    # Loaded again, but what was built in between is still the same.
    good = task("r2", "raw", 2, start_date="2026-12-21T02:30:00Z", end_date="2026-12-21T02:35:00Z")
    assert told(marked, task("r1", "built", 2), good)[0] == ["ok", "unknown"]
    later = task("r2", "built", 2, start_date="2026-12-21T02:40:00Z", end_date="2026-12-21T02:45:00Z")
    assert told(marked, task("r1", "built", 2), good, later)[0] == ["ok", "ok"]
    # Airflow 3.3 leaves the tasks of a run that is marked as they were.
    jobs = told(task("r1", "raw", 1, state="failed"), run={"marked": True})[1]
    assert {j.state for j in jobs} == {"FAIL"}


def test_what_other_tools_saw_fail_does_not_undo_a_mark(tmp_path):
    run = RUN | {"end_date": "2026-12-21T02:20:00Z"}
    task = TASK | DAY | {"task_id": "load", "error": "host='crm' Connection refused"}
    about = {
        "dagRun": {"dag_id": "sales", "run_id": "r1"}, "task": {"task_id": "load"},
        "taskInstance": {"try_number": 1, "map_index": -1},
    }  # fmt: skip
    event = {
        "eventType": "FAIL", "eventTime": "2026-12-21T02:02:00Z", "outputs": [],
        "job": {"namespace": "x", "name": "sales.load"}, "run": {"runId": "a", "facets": {"airflow": about}},
    }  # fmt: skip
    (tmp_path / "events.ndjson").write_text(json.dumps(event))

    def told(run, task):
        saved = {"dag_runs": [run], "task_instances": [task], "tasks": {}}
        (tmp_path / "a.json").write_text(json.dumps(saved))
        files = [tmp_path / "events.ndjson"], Config(), NOW, [tmp_path / "a.json"]
        graph, ran = build(EXAMPLE / "dbt", [], *files)
        states = {s["name"]: s["status"] for t in ran for s in t["spans"]}
        return states, len(add_answers(ran, graph, NOW)["problems"])

    failed = {"state": "failed"}
    assert told(run | failed, task | failed) == ({"sales": "failed", "load": "failed"}, 1)
    marked = run | {"state": "success"}, task | {"marked": "failed"}
    assert told(*marked) == ({"sales": "unknown", "load": "unknown"}, 0)


def test_a_clock_that_is_wrong_is_put_right_as_the_records_come_in(monkeypatch):
    there, five = Airflow(monkeypatch), timedelta(hours=5)
    there.runs = [RUN | {"state": "success", "end_date": "2026-12-21T02:30:00Z"}]
    there.tasks = [TASK | {"task_id": "load", "start_date": "2026-12-21T02:10:00Z"}]
    api = airflow.Api("http://airflow")
    api.ahead = five
    first = airflow.fetch(api, "2026-12-14")
    assert parse_time(first["dag_runs"][0]["end_date"]) == datetime(2026, 12, 20, 21, 30, tzinfo=UTC)
    assert parse_time(first["task_instances"][0]["start_date"]) == datetime(2026, 12, 20, 21, 10, tzinfo=UTC)
    assert parse_time(first["asked_at"]) == NOW - five - airflow.LATE_WRITES

    there.runs, there.tasks = [], []
    there.asked.clear()
    api.ahead = five + timedelta(seconds=1)  # The answer took a moment longer.
    second = airflow.fetch(api, "2026-12-14", first)
    assert there.asked[0][1]["updated_at_gte"] == first["its_clock"]  # It is asked by its own clock.
    assert second == first

    api.ahead = timedelta()  # Someone put the clock right.
    monkeypatch.setattr(airflow.Api, "now", lambda api: NOW - five)
    there.asked.clear()
    assert airflow.fetch(api, "2026-12-14", first)["dag_runs"] == first["dag_runs"]
    assert there.asked[0][1]["updated_at_gte"] == first["asked_at"]
