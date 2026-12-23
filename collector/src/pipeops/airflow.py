"""Read Airflow's own records of runs and tasks: what waited, what ran, every try, every state.

`pipeops airflow <url>` saves them from the REST API to a file, and `collect --airflow` reads that file. It
needs no OpenLineage or OpenTelemetry in Airflow. Records become the same jobs the OpenLineage reader returns.
"""

import json
import os
import re
import urllib.error
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from . import keys, logs
from .files import documents
from .graph import parse_time, uri_address
from .openlineage import Job

STATES = {
    "success": "COMPLETE", "failed": "FAIL", "upstream_failed": "BLOCKED", "skipped": "SKIPPED",
    "removed": "SKIPPED", "running": None, "up_for_retry": "FAIL",
}  # fmt: skip


def collect(files: list[Path]) -> list[Job]:
    jobs = []
    for saved in documents(files):
        needs: dict[tuple[str, str], list[str]] = {}
        for dag, tasks in saved["tasks"].items():
            for task in tasks:
                for below in task["downstream_task_ids"]:
                    needs.setdefault((dag, below), []).append(task["task_id"])
        runs = {(r["dag_id"], r["dag_run_id"]): r for r in saved["dag_runs"]}
        jobs += [_dag_job(run) for run in runs.values()]
        jobs += [
            _task_job(record, needs, _run(runs.get((record["dag_id"], record["dag_run_id"]), record)))
            for record in saved["task_instances"]
        ]
    return sorted(jobs, key=lambda j: j.start)


def _run(record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "run_id": record["dag_run_id"]}


def _dag_job(run: dict[str, Any]) -> Job:
    return Job(
        run_id=f"airflow:{run['dag_id']}/{run['dag_run_id']}",
        name=run["dag_id"], root=run["dag_id"], integration="AIRFLOW",
        start=run.get("start_date", ""), end=run.get("end_date"), state=STATES.get(run["state"], "QUEUED"),
        facets={"jobType": {"jobType": "DAG"}, "airflowDagRun": {"dagRun": _run(run)}},
        source="airflow",
    )  # fmt: skip


def _task_job(record: dict[str, Any], needs: dict[tuple[str, str], list[str]], run: dict[str, Any]) -> Job:
    dag, task = record["dag_id"], record["task_id"]
    number = record.get("try_number") or 0
    return Job(
        run_id=f"airflow:{dag}/{record['dag_run_id']}/{task}/{record['map_index']}#{number}",
        name=f"{dag}.{task}", root=dag, integration="AIRFLOW", label=record.get("rendered_map_index"),
        start=record.get("start_date", ""), end=record.get("end_date"),
        state=STATES.get(record.get("state"), "QUEUED"), error=record.get("error"),
        outputs={uri_address(record["delivered"])} if record.get("delivered") else set(),
        facets={
            "jobType": {"jobType": "TASK"},
            "airflow": {
                "dagRun": run,
                "task": {
                    "task_id": task,
                    "operator_class": record.get("operator_name"),
                    "upstream_task_ids": sorted(needs.get((dag, task), [])),
                },
                "taskInstance": record,
            },
            "parent": {"run": {"runId": f"airflow:{dag}/{record['dag_run_id']}"}},
        },
        source="airflow",
    )  # fmt: skip


RUN_FIELDS = (
    "dag_id", "dag_run_id", "run_type", "state", "logical_date", "queued_at", "run_after", "start_date",
    "end_date", "data_interval_start", "data_interval_end", "asset_events",
)  # fmt: skip
TASK_FIELDS = (
    "dag_id", "dag_run_id", "task_id", "map_index", "rendered_map_index", "try_number", "state",
    "operator_name", "scheduled_when", "queued_when", "start_date", "end_date", "pool", "log_url",
    "log_tail", "log_of", "error", "pod", "delivered", "runs_dbt",
)  # fmt: skip
PLAN_FIELDS = ("dag_id", "is_paused", "is_stale", "has_import_errors", "next_dagrun_run_after")
EVENT_FIELDS = ("source_dag_id", "source_run_id", "source_task_id", "source_map_index", "timestamp")


def _only(fields: tuple[str, ...], record: dict[str, Any]) -> dict[str, Any]:
    """Leave out the rest: a run's settings and a task's arguments may hold credentials."""
    return {k: record[k] for k in fields if record.get(k) is not None}


def _delivered(record: dict[str, Any]) -> str | None:
    """The file an export wrote. Its name is among the task's arguments, and only the name is kept."""
    about = record.get("rendered_fields") or {}
    if record.get("state") == "success" and (record.get("operator_name") or "").endswith("ToGCSOperator"):
        return f"gs://{about['bucket']}/{about['filename']}" if about.get("filename") else None
    return None


def _runs_dbt(record: dict[str, Any]) -> bool | None:
    """Whether its command calls dbt. The command itself is not kept."""
    about = record.get("rendered_fields") or {}
    said = [about.get(k) for k in ("bash_command", "command", "cmds", "arguments")]
    return keys.calls_dbt(json.dumps(said)) or None


AT_ONCE = 8
LATE_WRITES = timedelta(seconds=30)  # Airflow dates a change before it is there to read.

ITS_POD = re.compile(r"Building pod (\S+)")


def last_words(log: list[dict[str, Any]], good: Callable[[], list[dict[str, Any]]] = list) -> dict[str, Any]:
    """What a failed task said about itself: its error, and the lines of its log that say why."""
    problems = [p for line in log for p in line.get("error_detail") or []]
    error = next((f"{p['exc_type']}: {p['exc_value']}".split("\n")[0][:300] for p in problems[::-1]), None)
    pod = next((m[1] for line in log if (m := ITS_POD.match(str(line.get("event"))))), None)
    found = logs.pick(log, good)
    return {"error": error, "log_tail": found["lines"], "log_of": found["of"], "pod": pod}


class Api:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.said: str | None = None
        self.token = os.environ.get("AIRFLOW_TOKEN") or self._sign_in()

    def _sign_in(self) -> str | None:
        user, password = os.environ.get("AIRFLOW_USERNAME"), os.environ.get("AIRFLOW_PASSWORD")
        if not user:
            return None
        body = json.dumps({"username": user, "password": password}).encode()
        request = urllib.request.Request(
            f"{self.url}/auth/token", body, {"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)["access_token"]

    def get(self, path: str, **query: Any) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        request = urllib.request.Request(f"{self.url}/api/v2/{path}?{urlencode(query)}", headers=headers)
        with urllib.request.urlopen(request, timeout=30) as answer:
            self.said = answer.headers["Date"]
            return json.load(answer)

    def now(self) -> datetime:
        """By Airflow's own clock, which can differ from this one."""
        self.get("version")
        return parsedate_to_datetime(self.said) if self.said else datetime.now(UTC)

    def log(self, path: str, map_index: int) -> list[dict[str, Any]]:
        try:
            return self.get(path, full_content="true", map_index=map_index)["content"]
        except urllib.error.HTTPError:  # Logs are often cleaned up long before the records.
            return []

    def pod(self, path: str, record: dict[str, Any]) -> str | None:
        try:
            return self.get(f"{path}/xcomEntries/pod_name", map_index=record["map_index"])["value"]
        except urllib.error.HTTPError:  # It has not started one.
            return None

    def every(self, path: str, key: str, **query: Any) -> Iterator[dict[str, Any]]:
        seen = 0
        while page := self.get(path, limit=100, offset=seen, **query)[key]:
            yield from page
            seen += len(page)


Records = dict[tuple[str, ...], dict[int, list[dict[str, Any]]]]  # The tries of each copy of a task.


def fetch(api: Api, since: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every run that changed since then, with its tasks and all their tries.

    `known` is what an earlier call returned. Then only what changed after it is asked for. The rest stays,
    also when Airflow has cleaned it up in the meantime.
    """
    known = known or {"dag_runs": [], "task_instances": [], "tasks": {}}
    changed = {"updated_at_gte": known.get("asked_at") or since, "order_by": "id"}
    asked_at = (api.now() - LATE_WRITES).isoformat()
    runs = {(r["dag_id"], r["dag_run_id"]): r for r in known["dag_runs"]}
    records: Records = defaultdict(lambda: defaultdict(list))
    for record in known["task_instances"]:
        records[_task(record)][record["map_index"]].append(record)
    tasks, asked = dict(known["tasks"]), set[str]()
    for found in api.every("dags/~/dagRuns", "dag_runs", **changed):
        run = _only(RUN_FIELDS, found)
        at = run["dag_id"], run["dag_run_id"]
        if run.get("run_type") == "asset_triggered":
            events = api.get(f"{_place(run)}/upstreamAssetEvents")["asset_events"]
            run["asset_events"] = [_only(EVENT_FIELDS, e) for e in events]
        if at not in runs and run["dag_id"] not in asked:  # Its tasks may be other ones by now.
            asked.add(run["dag_id"])
            found = api.get(f"dags/{quote(run['dag_id'])}/tasks")["tasks"]
            tasks[run["dag_id"]] = [_only(("task_id", "downstream_task_ids"), t) for t in found]
        runs[at] = run
    news = []
    for record in api.every("dags/~/dagRuns/~/taskInstances", "task_instances", **changed):
        if (record["dag_id"], record["dag_run_id"]) not in runs:
            continue
        copies = records[_task(record)]
        if record["map_index"] >= 0:  # Until Airflow knew the copies of this task, one record stood for all.
            copies.pop(-1, None)
        copies[record["map_index"]] = [record]
        news.append(record)
    with ThreadPoolExecutor(AT_ONCE) as pool:  # A first look asks hundreds of small questions.
        for record, tries in zip(news, pool.map(lambda r: list(_tries(api, r, records)), news), strict=True):
            records[_task(record)][record["map_index"]] = tries
    return {
        "asked_at": asked_at,
        "dag_runs": sorted(runs.values(), key=lambda r: r.get("start_date") or "~"),
        "task_instances": [r for copies in records.values() for tries in copies.values() for r in tries],
        "tasks": tasks,
        "pipelines": [
            _only(PLAN_FIELDS, dag)
            for dag in api.every("dags", "dags", exclude_stale="false", order_by="dag_id")
        ],
    }


def recent(saved: dict[str, Any], since: datetime) -> dict[str, Any]:
    """Without the runs that ended before then, except the last one of each pipeline."""
    last = {r["dag_id"]: r["dag_run_id"] for r in saved["dag_runs"] if r.get("end_date")}
    runs = [
        r for r in saved["dag_runs"]
        if not r.get("end_date") or parse_time(r["end_date"]) >= since or last[r["dag_id"]] == r["dag_run_id"]
    ]  # fmt: skip
    ids = {(r["dag_id"], r["dag_run_id"]) for r in runs}
    tasks = [t for t in saved["task_instances"] if (t["dag_id"], t["dag_run_id"]) in ids]
    return {**saved, "dag_runs": runs, "task_instances": tasks}


def _task(record: dict[str, Any]) -> tuple[str, ...]:
    return record["dag_id"], record["dag_run_id"], record["task_id"]


def _place(record: dict[str, Any]) -> str:
    return f"dags/{quote(record['dag_id'])}/dagRuns/{quote(record['dag_run_id'], safe='')}"


def _good_log(api: Api, record: dict[str, Any], records: Records) -> list[dict[str, Any]]:
    """Of the last time that this task went well."""
    dag, _, task = _task(record)
    found = [
        tries[0]
        for (other, _, name), copies in records.items() if (other, name) == (dag, task)
        for tries in copies.values() if tries[0].get("state") == "success"
    ]  # fmt: skip
    if not found:
        return []
    last = max(found, key=lambda r: r.get("start_date") or "")
    return api.log(f"{_place(last)}/taskInstances/{quote(task)}/logs/{last['try_number']}", last["map_index"])


def _tries(api: Api, record: dict[str, Any], records: Records) -> Iterator[dict[str, Any]]:
    """A task as it is now, and what went wrong in its earlier tries."""
    here, dag, name = _place(record), quote(record["dag_id"]), quote(record["dag_run_id"], safe="")
    task = quote(record["task_id"]) + (f"/{record['map_index']}" if record["map_index"] >= 0 else "")
    number, page = record.get("try_number") or 0, f"{api.url}/dags/{dag}/runs/{name}/tasks"
    tries = [record]
    if number > 1:
        earlier = api.get(f"{here}/taskInstances/{task}/tries")["task_instances"]
        tries += [t for t in earlier if t["try_number"] != number]
    for attempt in tries:
        if attempt.get("try_number"):
            mapped = task.replace("/", "/mapped/")
            attempt["log_url"] = f"{page}/{mapped}?try_number={attempt['try_number']}"
        if attempt.get("state") in ("failed", "up_for_retry"):
            where = f"{here}/taskInstances/{quote(record['task_id'])}/logs/{attempt['try_number']}"
            attempt |= last_words(
                api.log(where, record["map_index"]), lambda: _good_log(api, record, records)
            )
        elif attempt is record and "Pod" in (record.get("operator_name") or ""):
            attempt["pod"] = api.pod(f"{here}/taskInstances/{quote(record['task_id'])}", record)
        attempt["delivered"] = _delivered(attempt)
        attempt["runs_dbt"] = _runs_dbt(record)  # Airflow tells the command of the last try only.
        yield _only(TASK_FIELDS, attempt)
