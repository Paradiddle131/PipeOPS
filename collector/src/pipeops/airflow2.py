"""Ask Airflow 2, whose API has other names for the same things. What comes back looks like Airflow 3's."""

import ast
import base64
import os
import re
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

from .airflow import Api
from .logs import RAISED

Record = dict[str, Any]
LINE = re.compile(r"\[(\d{4}-\d\d-\d\dT[\d:.]+[+-]\d\d):?(\d\d)\] \{(\S+?):\d+\} (\w+) - (.*)")
OWN = (  # Files of Airflow that only talk about the task. Its errors come out of taskinstance.py too.
    "taskinstance.py", "local_task_job_runner.py", "standard_task_runner.py", "task_command.py", "python.py",
)  # fmt: skip


class Api2(Api):
    root = "api/v1"

    def _sign_in(self) -> str | None:
        return None

    def _headers(self) -> dict[str, str]:
        user = os.environ.get("AIRFLOW_USERNAME")
        if self.token or not user:
            return super()._headers()
        both = f"{user}:{os.environ.get('AIRFLOW_PASSWORD', '')}"
        return {"Authorization": f"Basic {base64.b64encode(both.encode()).decode()}"}

    def get(self, path: str, **query: Any) -> dict[str, Any]:
        if path == "monitor/health":
            return super().get("health")
        if path == "dags":
            query = {k: v for k, v in query.items() if k != "exclude_stale"} | {"only_active": "false"}
            found = super().get(path, **query)
            return {"dags": [_plan(dag) for dag in found["dags"]]}
        if path == "assets":
            return {"assets": super().get("datasets", **query)["datasets"]}
        if path == "eventLogs":
            query["included_events"] = ",".join(query["included_events"])
        if path.endswith("/upstreamAssetEvents"):
            found = super().get(path.replace("Asset", "Dataset"))
            return {"asset_events": found["dataset_events"]}
        if path.endswith("/taskInstances"):
            query.pop("order_by", None)
        found = super().get(path, **query)
        if "dag_runs" in found:
            return {"dag_runs": [_run(run) for run in found["dag_runs"]]}
        if "task_instances" in found:
            return {"task_instances": [_task(task) for task in found["task_instances"]]}
        return found

    def log(self, path: str, map_index: int) -> list[Record]:
        try:
            said = self.get(path, full_content="true", map_index=map_index)["content"]
        except urllib.error.HTTPError:
            return []
        return list(events(said))

    def earlier(self, path: str) -> list[Record]:
        try:
            return super().earlier(path)
        except urllib.error.HTTPError:  # Before 2.10 only the last try is known.
            return []

    def page(self, record: Record, attempt: int) -> str:
        about = {"dag_run_id": record["dag_run_id"], "task_id": record["task_id"], "tab": "logs"}
        if record["map_index"] >= 0:
            about["map_index"] = record["map_index"]
        asked = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in about.items())
        return f"{self.url}/dags/{quote(record['dag_id'])}/grid?{asked}"


def _plan(dag: Record) -> Record:
    return {**dag, "is_stale": not dag["is_active"], "next_dagrun_run_after": dag["next_dagrun_create_after"]}


def _run(run: Record) -> Record:
    kind = "asset_triggered" if run["run_type"] == "dataset_triggered" else run["run_type"]
    return {**run, "run_type": kind, "airflow": "2"}


def _task(task: Record) -> Record:
    return {**task, "operator_name": task.get("operator")}


def events(content: str) -> Iterator[Record]:
    """The lines of a log, which Airflow 2 gives as text, or as a list of pairs written out as text."""
    if content.startswith("[("):
        content = "\n".join(text for _, text in ast.literal_eval(content))
    when, file, level, inside, last = None, "", "", False, None
    for line in content.splitlines():
        if start := LINE.match(line):
            when, file, level = f"{start[1]}:{start[2]}", start[3], start[4].lower()
            line, inside = start[5], False
        if not when:
            continue
        inside = inside or line.startswith("Traceback ")
        if inside and RAISED.match(line):
            last = line
        if inside or file not in OWN or line.startswith("::"):
            yield {"timestamp": when, "event": line, "level": level if start else "info"}
    if last:
        kind, _, what = last.partition(": ")
        yield {"timestamp": when, "event": "", "error_detail": [{"exc_type": kind, "exc_value": what}]}
