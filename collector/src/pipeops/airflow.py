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
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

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
    "dag_id", "dag_run_id", "run_type", "state", "queued_at", "run_after", "start_date", "end_date",
    "data_interval_start", "data_interval_end", "asset_events",
)  # fmt: skip
TASK_FIELDS = (
    "dag_id", "dag_run_id", "task_id", "map_index", "rendered_map_index", "try_number", "state",
    "operator_name", "scheduled_when", "queued_when", "start_date", "end_date", "pool", "log_url",
    "log_tail", "error", "pod", "delivered",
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


LATE_WRITES = timedelta(seconds=30)  # Airflow dates a change before it is there to read.

CHATTER = ("py.warnings", "openlineage", "airflow.providers.openlineage", "airflow.dag_processing")
COLOURS = re.compile(r"\x1b\[[\d;]*m")
FROM_POD = re.compile(r"^\[[\w-]+\] ")
ITS_POD = re.compile(r"Building pod (\S+)")


def last_words(log: list[dict[str, Any]]) -> dict[str, Any]:
    """What a failed task said about itself: its error, and its last lines without Airflow's own."""
    said, error, own = [], None, False
    for line in log:
        text = COLOURS.sub("", str(line.get("event") or "")).rstrip()
        if text.startswith(("::group::", "::endgroup::")):
            own = text.endswith(("Pre Execute", "Post Execute", "source details"))
        if text.startswith("::") or own or (line.get("logger") or "").startswith(CHATTER):
            continue
        for problem in line.get("error_detail") or []:
            text = error = f"{problem['exc_type']}: {problem['exc_value']}".split("\n")[0][:300]
        if re.search(r"\w", FROM_POD.sub("", text)):
            said.append((text[:300], line.get("level") in ("error", "critical")))
    if any(FROM_POD.match(text) for text, _ in said):  # The rest is Airflow talking about the pod.
        said = [(FROM_POD.sub("", text), bad) for text, bad in said if bad or FROM_POD.match(text)]
    lines = list(dict.fromkeys(text for text, _ in reversed(said)))  # A lost connection repeats them.
    pod = next((m[1] for line in log if (m := ITS_POD.match(str(line.get("event"))))), None)
    return {"error": error, "log_tail": lines[11::-1], "pod": pod}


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


def fetch(api: Api, since: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every run that changed since then, with its tasks and all their tries.

    `known` is what an earlier call returned. Then only what changed after it is asked for. The rest stays,
    also when Airflow has cleaned it up in the meantime.
    """
    known = known or {"dag_runs": [], "task_instances": [], "tasks": {}}
    changed = {"updated_at_gte": known.get("asked_at") or since, "order_by": "id"}
    asked_at = (api.now() - LATE_WRITES).isoformat()
    runs = {(r["dag_id"], r["dag_run_id"]): r for r in known["dag_runs"]}
    records: dict[tuple[str, ...], dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for record in known["task_instances"]:
        records[_task(record)][record["map_index"]].append(record)
    tasks = dict(known["tasks"])
    for found in api.every("dags/~/dagRuns", "dag_runs", **changed):
        run = _only(RUN_FIELDS, found)
        at = run["dag_id"], run["dag_run_id"]
        if run.get("run_type") == "asset_triggered":
            events = api.get(f"{_place(run)}/upstreamAssetEvents")["asset_events"]
            run["asset_events"] = [_only(EVENT_FIELDS, e) for e in events]
        if at not in runs or run["dag_id"] not in tasks:  # Its tasks may be other ones by now.
            found = api.get(f"dags/{quote(run['dag_id'])}/tasks")["tasks"]
            tasks[run["dag_id"]] = [_only(("task_id", "downstream_task_ids"), t) for t in found]
        runs[at] = run
    for record in api.every("dags/~/dagRuns/~/taskInstances", "task_instances", **changed):
        if (record["dag_id"], record["dag_run_id"]) not in runs:
            continue
        copies = records[_task(record)]
        if record["map_index"] >= 0:  # Until Airflow knew the copies of this task, one record stood for all.
            copies.pop(-1, None)
        copies[record["map_index"]] = list(_tries(api, record))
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


def _tries(api: Api, record: dict[str, Any]) -> Iterator[dict[str, Any]]:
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
            attempt |= last_words(api.log(where, record["map_index"]))
        elif attempt is record and "Pod" in (record.get("operator_name") or ""):
            attempt["pod"] = api.pod(f"{here}/taskInstances/{quote(record['task_id'])}", record)
        attempt["delivered"] = _delivered(attempt)
        yield _only(TASK_FIELDS, attempt)
