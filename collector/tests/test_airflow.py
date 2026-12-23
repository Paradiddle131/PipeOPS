"""Asking Airflow again only for what changed."""

import json
from datetime import UTC, datetime

from conftest import make_graph

from pipeops import airflow, status
from pipeops.config import Config

NOW = datetime(2026, 12, 21, 3, 0, tzinfo=UTC)
RUN = {"dag_id": "sales", "dag_run_id": "r1", "run_type": "scheduled", "start_date": "2026-12-21T02:00:00Z"}
TASK = {"dag_id": "sales", "dag_run_id": "r1", "map_index": -1, "try_number": 1, "state": "success"}


class Airflow:
    """Answers as Airflow does, and notes what it was asked."""

    def __init__(self, monkeypatch):
        self.runs, self.tasks, self.earlier, self.asked = [], [], [], []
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
