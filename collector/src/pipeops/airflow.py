"""Read Airflow's own records of runs and tasks: what waited, what ran, every try, every state.

`pipeops airflow <url>` saves them from the REST API to a file, and `collect --airflow` reads that file. It
needs no OpenLineage or OpenTelemetry in Airflow. Records become the same jobs the OpenLineage reader returns.
"""

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Set
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from . import dbt, dbttext, keys, logs, traces
from .files import documents
from .graph import parse_time, uri_address
from .openlineage import Job

STATES = {
    "success": "COMPLETE", "failed": "FAIL", "upstream_failed": "BLOCKED", "skipped": "SKIPPED",
    "removed": "SKIPPED", "running": None, "up_for_retry": "FAIL",
}  # fmt: skip
WAITS = ("queued", "scheduled", "restarting", "deferred", "up_for_reschedule")
NOT_BEGUN = (None, "scheduled", "queued")  # What dates it has are from before it was cleared.
ENOUGH = 3  # Runs that agree about a name.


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
        _label(saved["task_instances"])
        jobs += [
            _task_job(record, needs, _run(runs.get((record["dag_id"], record["dag_run_id"]), record)))
            for record in saved["task_instances"]
        ]
    return sorted(jobs, key=lambda j: j.start)


def _label(records: list[dict[str, Any]]) -> None:
    """Airflow names a copy of a mapped task only once it is done. Until then it has its usual name."""
    known: dict[tuple[str, str, int], list[str]] = defaultdict(list)
    for record in sorted(records, key=lambda r: r.get("start_date") or ""):
        if label := record.get("rendered_map_index"):
            known[record["dag_id"], record["task_id"], record["map_index"]].append(label)
    for record in records:
        if record.get("map_index", -1) >= 0 and not record.get("rendered_map_index"):
            usual = known[record["dag_id"], record["task_id"], record["map_index"]][-ENOUGH:]
            if len(usual) == ENOUGH and len(set(usual)) == 1:
                record["rendered_map_index"] = usual[0]


def add_results(jobs: list[Job], target: Path) -> list[dict[str, Any]]:
    """What dbt printed in the tasks that ran it, as its results files would say it. Each task also learns
    which tables it builds, and one that did not get to it has those of another run.
    """
    ran = [(job, job.facets["airflow"]["taskInstance"].get("dbt")) for job in jobs if "airflow" in job.facets]
    if not any(docs for _, docs in ran):
        return []
    manifest = json.loads((target / "manifest.json").read_text())
    find = dbttext.finder(manifest["nodes"], manifest["sources"])
    results, usual = [], {}
    for job, docs in ran:
        found = list(dbttext.placed(docs or [], find, traces.airflow_key(job)))
        built = {dbt.address(manifest["nodes"][key]) for doc in found for key in doc["built"]}
        results += [doc for doc in found if doc["results"]]
        job.outputs |= built
        if built:
            usual[job.name] = built
    for job, _ in ran:
        if job.state != "COMPLETE" and not job.outputs:
            job.outputs |= usual.get(job.name, set())
    return results


def _run(record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "run_id": record["dag_run_id"]}


def _state(record: dict[str, Any]) -> str | None:
    """A word that nobody knows says nothing about how it ended."""
    waits = record.get("state") in (None, *WAITS) or not record.get("end_date")
    return STATES.get(record.get("state"), "QUEUED" if waits else "UNKNOWN")


def _dag_job(run: dict[str, Any]) -> Job:
    return Job(
        run_id=f"airflow:{run['dag_id']}/{run['dag_run_id']}",
        name=run["dag_id"], root=run["dag_id"], integration="AIRFLOW",
        start=run.get("start_date", ""), end=run.get("end_date"), state=_state(run),
        facets={"jobType": {"jobType": "DAG"}, "airflowDagRun": {"dagRun": _run(run)}},
        source="airflow",
    )  # fmt: skip


def _task_job(record: dict[str, Any], needs: dict[tuple[str, str], list[str]], run: dict[str, Any]) -> Job:
    dag, task = record["dag_id"], record["task_id"]
    number = record.get("try_number") or 0
    begun = record if record.get("state") not in NOT_BEGUN else {}
    return Job(
        run_id=f"airflow:{dag}/{record['dag_run_id']}/{task}/{record['map_index']}#{number}",
        name=f"{dag}.{task}", root=dag, integration="AIRFLOW", label=record.get("rendered_map_index"),
        start=begun.get("start_date", ""), end=begun.get("end_date"),
        state=_state(record), error=record.get("error"),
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
    "end_date", "data_interval_start", "data_interval_end", "asset_events", "airflow",
)  # fmt: skip
TASK_FIELDS = (
    "dag_id", "dag_run_id", "task_id", "map_index", "rendered_map_index", "try_number", "state",
    "operator_name", "scheduled_when", "queued_when", "start_date", "end_date", "pool", "log_url",
    "log_tail", "log_of", "error", "pod", "delivered", "runs_dbt", "dbt",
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
    if COSMOS.match(record.get("operator_name") or ""):
        return True
    about = record.get("rendered_fields") or {}
    said = [about.get(k) for k in ("bash_command", "command", "cmds", "arguments")]
    return keys.calls_dbt(json.dumps(said)) or None


AT_ONCE = 8
LAST = 10  # Runs of a pipeline that stay, however long ago.
SELDOM = 3
LATE_WRITES = timedelta(seconds=30)  # Airflow dates a change before it is there to read.

# Cosmos makes a task of each model and test, with an operator for each.
COSMOS = re.compile(r"Dbt(Run|Test|Build|Seed|Snapshot|Source|Producer)(?!Operation)")
ITS_POD = re.compile(r"Building pod (\S+)")


def _lines(log: list[dict[str, Any]]) -> list[tuple[str, str]]:
    out = []
    for at, text in ((e.get("timestamp"), str(e.get("event"))) for e in log):
        lines = [logs.FROM_POD.sub("", line) for line in text.splitlines()]
        # An error that holds all that dbt printed before is no second run of it.
        if at and not any(dbttext.STARTS.match(dbttext.plain(line)) for line in lines[1:]):
            out += [(at, line) for line in lines]
    return out


def last_words(log: list[dict[str, Any]], good: Callable[[], list[dict[str, Any]]] = list) -> dict[str, Any]:
    """What a failed task said about itself: its error, and the lines of its log that say why."""
    problems = [p for line in log for p in line.get("error_detail") or []]
    error = next((f"{p['exc_type']}: {p['exc_value']}".split("\n")[0][:300] for p in problems[::-1]), None)
    pod = next((m[1] for line in log if (m := ITS_POD.match(str(line.get("event"))))), None)
    found = logs.pick(log, good)
    return {"error": error, "log_tail": found["lines"], "log_of": found["of"], "pod": pod}


def connect(url: str) -> "Api":
    """Airflow 2 does not know the address of the newer API."""
    from .airflow2 import Api2

    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/{Api.root}/version", timeout=30):
            pass
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return Api2(url)
    return Api(url)


class Api:
    root = "api/v2"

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
        at = f"{self.url}/{self.root}/{path}?{urlencode(query)}"
        request = urllib.request.Request(at, headers=self._headers())
        with urllib.request.urlopen(request, timeout=30) as answer:
            self.said = answer.headers["Date"]
            return json.load(answer)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {"Accept": "application/json"}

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

    def earlier(self, path: str) -> list[dict[str, Any]]:
        return self.get(f"{path}/tries")["task_instances"]

    def page(self, record: dict[str, Any], attempt: int) -> str:
        """Where a person reads the log of that try."""
        run, copy = quote(record["dag_run_id"], safe=""), record["map_index"]
        task = quote(record["task_id"]) + (f"/mapped/{copy}" if copy >= 0 else "")
        return f"{self.url}/dags/{quote(record['dag_id'])}/runs/{run}/tasks/{task}?try_number={attempt}"

    def every(self, path: str, key: str, **query: Any) -> Iterator[dict[str, Any]]:
        seen = 0
        while page := self.get(path, limit=100, offset=seen, **query)[key]:
            yield from page
            seen += len(page)


Records = dict[tuple[str, ...], dict[int, list[dict[str, Any]]]]  # The tries of each copy of a task.


def fetch(api: Api, since: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every run that changed since then, with its tasks and all their tries.

    `known` is what an earlier call returned. Then only what changed after it is asked for. The rest stays,
    also when Airflow has cleaned it up in the meantime. The first time, pipelines that ran seldom or not at
    all since then come with their last runs.
    """
    known = known or {"dag_runs": [], "task_instances": [], "tasks": {}}
    now = api.now()
    asked_at, before = (now - LATE_WRITES).isoformat(), known.get("asked_at")
    if before and parse_time(before) > now:  # Its clock was ahead, so what changed since looks older.
        before = None
    changed = {"updated_at_gte": before or since, "order_by": "id"}
    runs = {(r["dag_id"], r["dag_run_id"]): r for r in known["dag_runs"]}
    records: Records = defaultdict(lambda: defaultdict(list))
    for record in known["task_instances"]:
        records[_task(record)][record["map_index"]].append(record)
    tasks, asked = dict(known["tasks"]), set[str]()
    new_runs = list(api.every("dags/~/dagRuns", "dag_runs", **changed))
    new_tasks = list(api.every("dags/~/dagRuns/~/taskInstances", "task_instances", **changed))
    _forget_deleted(api, runs, {(r["dag_id"], r["dag_run_id"]) for r in new_runs})
    dags = list(api.every("dags", "dags", exclude_stale="false", order_by="dag_id"))
    if "asked_at" not in known:
        older = _last_runs(api, dags, new_runs)
        new_runs += older
        with ThreadPoolExecutor(AT_ONCE) as pool:
            for some in pool.map(
                lambda r: list(api.every(f"{_place(r)}/taskInstances", "task_instances")), older
            ):
                new_tasks += some
    for found in new_runs:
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
    for record in new_tasks:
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
        "task_instances": [
            r for at, copies in records.items() if at[:2] in runs for tries in copies.values() for r in tries
        ],
        "tasks": tasks,
        "assets": list(_assets(api)),
        "pipelines": [_only(PLAN_FIELDS, dag) for dag in dags],
    }


def _forget_deleted(api: Api, runs: dict[tuple[str, str], dict[str, Any]], changed: Set) -> None:
    """A run that someone deletes while it runs would run forever: Airflow does not say that it is gone."""
    for at in [at for at, run in runs.items() if not run.get("end_date") and at not in changed]:
        try:
            api.get(_place(runs[at]))
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            del runs[at]


def _assets(api: Api) -> Iterator[dict[str, Any]]:
    """The tables and files that tasks say they fill."""
    try:
        for asset in api.every("assets", "assets"):
            if producers := [[t["dag_id"], t["task_id"]] for t in asset["producing_tasks"]]:
                yield {"uri": asset["uri"], "producers": producers}
    except urllib.error.HTTPError:  # An account may not be allowed to see them.
        return


def _last_runs(api: Api, dags: list[dict[str, Any]], known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Of the pipelines with too few known runs to tell what is usual."""
    often = Counter(r["dag_id"] for r in known)
    seldom = [quote(d["dag_id"]) for d in dags if often[d["dag_id"]] < SELDOM]
    asked = {"order_by": "-start_date", "limit": LAST, "offset": 0}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        found = pool.map(lambda dag: api.get(f"dags/{dag}/dagRuns", **asked)["dag_runs"], seldom)
        ids = {(r["dag_id"], r["dag_run_id"]) for r in known}
        return [r for some in found for r in some if (r["dag_id"], r["dag_run_id"]) not in ids]


def recent(saved: dict[str, Any], since: datetime) -> dict[str, Any]:
    """Without the runs that ended before then, except the last ones of each pipeline."""
    last = defaultdict(list)
    for r in saved["dag_runs"]:
        last[r["dag_id"]].append(r["dag_run_id"])
    runs = [
        r for r in saved["dag_runs"]
        if not r.get("end_date") or parse_time(r["end_date"]) >= since
        or r["dag_run_id"] in last[r["dag_id"]][-LAST:]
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
    here = _place(record)
    task = quote(record["task_id"]) + (f"/{record['map_index']}" if record["map_index"] >= 0 else "")
    number = record.get("try_number") or 0
    tries = [record]
    if number > 1:
        tries += [t for t in api.earlier(f"{here}/taskInstances/{task}") if t["try_number"] != number]
    for attempt in tries:
        if attempt.get("try_number"):
            attempt["log_url"] = api.page(record, attempt["try_number"])
        attempt["runs_dbt"] = _runs_dbt(record)  # Airflow tells the command of the last try only.
        failed = attempt.get("state") in ("failed", "up_for_retry")
        if failed or (attempt["runs_dbt"] and attempt.get("state") == "success"):
            where = f"{here}/taskInstances/{quote(record['task_id'])}/logs/{attempt['try_number']}"
            log = api.log(where, record["map_index"])
            its = hashlib.sha256(f"{where}/{record['map_index']}".encode()).hexdigest()[:16]
            attempt["dbt"] = dbttext.told(_lines(log), its) or None
            if failed:
                attempt |= last_words(log, lambda: _good_log(api, record, records))
        if not failed and attempt is record and "Pod" in (record.get("operator_name") or ""):
            attempt["pod"] = api.pod(f"{here}/taskInstances/{quote(record['task_id'])}", record)
        attempt["delivered"] = _delivered(attempt)
        yield _only(TASK_FIELDS, attempt)
