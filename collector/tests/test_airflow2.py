"""Airflow 2 has an API of its own. What it says ends up the same."""

import urllib.error

from pipeops import airflow, airflow2

RUN = {
    "dag_id": "sales", "dag_run_id": "scheduled__2026-12-21", "run_type": "scheduled", "state": "failed",
    "start_date": "2026-12-22T00:00:00+00:00", "end_date": "2026-12-22T00:01:00+00:00",
}  # fmt: skip
TASK = {
    "dag_id": "sales", "dag_run_id": "scheduled__2026-12-21", "task_id": "check", "map_index": -1,
    "try_number": 1, "state": "failed", "operator": "_PythonDecoratedOperator",
}  # fmt: skip
LOG = """[2026-12-22T00:00:02.561+0000] {local_task_job_runner.py:123} INFO - ::group::Pre task execution logs
[2026-12-22T00:00:02.602+0000] {taskinstance.py:2614} INFO - Dependencies all met
[2026-12-22T00:00:03.000+0000] {tasks.py:12} INFO - 3 files expected
[2026-12-22T00:00:03.157+0000] {taskinstance.py:3313} ERROR - Task failed with exception
Traceback (most recent call last):
  File "/home/airflow/.local/lib/python3.12/site-packages/airflow/models/taskinstance.py", line 763, in run
    result = call()
  File "/opt/shop/tasks.py", line 80, in check
    raise FileNotFoundError(f"missing: {path}")
FileNotFoundError: missing: orders.csv
[2026-12-22T00:00:03.192+0000] {taskinstance.py:1226} INFO - Marking task as FAILED. dag_id=sales"""


def answer(path, **query):
    if path == "dags":
        assert "exclude_stale" not in query
        plan = {"dag_id": "sales", "is_active": True, "is_paused": False, "next_dagrun_create_after": "later"}
        return {"dags": [] if query["offset"] else [plan]}
    if path.endswith("/dagRuns"):
        return {"dag_runs": [] if query["offset"] else [RUN]}
    if path.endswith("/taskInstances"):
        assert "order_by" not in query  # It refuses what it does not know.
        return {"task_instances": [] if query["offset"] else [TASK]}
    if path.endswith("/tasks"):
        return {"tasks": [{"task_id": "check", "downstream_task_ids": []}]}
    if "/logs/" in path:
        return {"content": repr([("worker", LOG)])}
    raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)


def test_it_looks_like_airflow_3(monkeypatch):
    monkeypatch.setattr(airflow.Api, "now", lambda api: airflow.datetime.now(airflow.UTC))
    monkeypatch.setattr(airflow.Api, "get", lambda api, path, **query: answer(path, **query))
    saved = airflow.fetch(airflow2.Api2("http://airflow"), "2026-12-14")
    assert saved["pipelines"][0] == {
        "dag_id": "sales", "is_paused": False, "is_stale": False, "next_dagrun_run_after": "later",
    }  # fmt: skip
    assert saved["dag_runs"][0]["airflow"] == "2"
    (task,) = saved["task_instances"]
    assert task["operator_name"] == "_PythonDecoratedOperator"
    assert task["error"] == "FileNotFoundError: missing: orders.csv"
    assert task["log_tail"][-2:] == [
        '  File "/opt/shop/tasks.py", line 80, in check', "FileNotFoundError: missing: orders.csv",
    ]  # fmt: skip
    assert "/dags/sales/grid?" in task["log_url"]


def test_its_own_talk_is_left_out():
    assert [e["event"] for e in airflow2.events(LOG)][:3] == [
        "::group::Pre task execution logs", "3 files expected", "Traceback (most recent call last):",
    ]  # fmt: skip
