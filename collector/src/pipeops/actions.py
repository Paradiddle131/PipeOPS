"""Read the GitHub Actions that load or build data: their runs, jobs and steps, and what dbt built in them.

`pipeops actions <owner>/<name>` saves them to a file, and `collect --actions` reads that file. A workflow
becomes a pipeline and its jobs become tasks, as with Airflow. Checks of a repository are no pipelines, so
only workflows count that run dbt or that a job in pipeops.yml names, and only their runs on the main branch.
"""

import base64
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from croniter import croniter

from . import dbt, dbtlog, dbttext, github, logs
from .config import Config
from .files import documents
from .graph import parse_time
from .jobs import shaped
from .openlineage import Job
from .text import without_values

Record = dict[str, Any]

STATES = {
    "success": "COMPLETE", "neutral": "COMPLETE", "failure": "FAIL", "timed_out": "FAIL",
    "startup_failure": "FAIL", "cancelled": "ABORT", "skipped": "SKIPPED", "stale": "SKIPPED",
}  # fmt: skip
STARTED_BY = {"schedule": "schedule", "workflow_run": "run", "workflow_dispatch": "manual"}  # Others: event.
NOT_REAL = ("pull_request", "pull_request_target", "merge_group")  # They try out what is not in use yet.
BUILDS = re.compile(r"(?<![\w./-])dbt\s(?:[^\n#|;&]*\s)?(?:build|run|seed|snapshot|retry)(?![\w-])")
OWN_STEPS = re.compile(r"Set up job$|Complete job$|Post |Initialize containers$|Stop containers$")
COPY = re.compile(r"(.+) \((.+)\)")  # One job of a matrix: `load (orders)`.
STAMP = re.compile(r"^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?)\d*Z ?")
EXIT = re.compile(r"^Process completed with exit code \d+")

PATIENCE = timedelta(hours=1)  # GitHub promises no time. Being an hour late is common.

RUN_FIELDS = ("id", "event", "status", "conclusion", "created_at", "updated_at", "run_attempt")
JOB_FIELDS = ("id", "name", "run_attempt", "status", "conclusion", "created_at", "started_at", "completed_at")
STEP_FIELDS = ("name", "status", "conclusion", "started_at", "completed_at")


def collect(files: list[Path], target: Path) -> tuple[list[Job], list[Record], list[str]]:
    """Runs and jobs, dbt's results in them, and the workflows left out because they fill other tables."""
    if not files:
        return [], [], []
    nodes = json.loads((target / "manifest.json").read_text())["nodes"]
    find = _finder(nodes)
    jobs: list[Job] = []
    results: list[Record] = []
    kept: Counter[str] = Counter()
    for saved in documents(files):
        by_hand = {w["dag_id"]: w["by_hand"] for w in saved["pipelines"]}
        for run in saved["runs"]:
            found = [doc for job in run["jobs"] for doc in _results(job, find)]
            asked, built = (any(doc[k] for doc in found) for k in ("tables", "built"))
            kept[run["workflow"]] += 0
            if asked and not built:
                continue
            kept[run["workflow"]] += 1
            results += [doc for doc in found if doc["results"]]
            home = {"github.repository": saved["repository"], "github.branch": saved["branch"]}
            home["github.by_hand"] = by_hand.get(run["workflow"], False)
            for job in _jobs(run, found, home):
                its = {key for doc in found if doc["within"] == job.run_id for key in doc["built"]}
                job.outputs = {dbt.address(nodes[key]) for key in its}
                jobs.append(job)
    return sorted(jobs, key=lambda j: j.start), results, sorted(name for name, n in kept.items() if not n)


def _finder(nodes: dict[str, Record]) -> Callable[[Record], str | None]:
    """The dbt id of what a result is about. A table of the same name in another schema is not it: someone
    tried something out there.
    """
    ids = {}
    for key, node in nodes.items():
        if node["resource_type"] in dbt.TABLES:
            ids[f"{node['schema']}.{node.get('alias') or node['name']}".lower()] = key
        elif node["resource_type"] == "test":
            ids[node["name"].lower()] = ids[(node.get("alias") or node["name"]).lower()] = key

    def find(result: Record) -> str | None:
        key = result.get("unique_id")
        return ids.get(result["called"].lower()) if "called" in result else key if key in nodes else None

    return find


def _results(job: Record, find: Callable[[Record], str | None]) -> Iterator[Record]:
    for doc in job.get("dbt", []):
        found = [{**r, "unique_id": key} for r in doc["results"] if (key := find(r))]
        tables = any("." in r.get("called", "") for r in doc["results"])
        built = {r["unique_id"] for r in found if r["unique_id"].split(".")[0] in dbt.TABLES}
        yield {**doc, "results": found, "tables": tables, "built": built, "pod": None, "within": job["key"]}


def _jobs(run: Record, results: list[Record], about: Record) -> Iterator[Job]:
    name, key, records = run["workflow"], run["key"], run["jobs"]
    began = [j["started_at"] for j in records if _began(j)]
    over = run["status"] == "completed"
    ends = [j["completed_at"] for j in records if _began(j) and j.get("completed_at")]
    state = STATES.get(run["conclusion"], "FAIL") if over else None if began else "QUEUED"
    yield Job(
        run_id=key, name=name, root=name, integration="GITHUB", source="github", state=state,
        start=min(began, default=""), end=max(ends, default=run["updated_at"]) if over else None,
        facets={
            "jobType": {"jobType": "DAG"},
            "github": {
                "queued_at": run["created_at"],
                "trigger": {"kind": STARTED_BY.get(run["event"], "event")},
                "log": {"url": run["url"]},
                "attributes": {**about, "github.run_id": str(run["id"]), "github.workflow": run["file"]},
            },
        },
    )  # fmt: skip
    lost = _blocked(records)
    for job in records:
        yield _task(run, job, lost)
        yield from _steps(run, job, [d for d in results if d["within"] == job["key"]])


def _began(job: Record) -> bool:
    return bool(job.get("started_at")) and job["status"] != "queued" and bool(job["steps"])


def _blocked(records: list[Record]) -> set[str]:
    """Jobs that did not run because one they need failed. GitHub just says skipped."""
    lost: set[str] = set()

    def failed(name: str, attempt: int) -> bool:
        """By then, because it may be tried again since."""
        tries = [j for j in records if j["job"] == name and j["run_attempt"] <= attempt]
        last = [j for j in tries if j["run_attempt"] == max(t["run_attempt"] for t in tries)]
        return name in lost or any(STATES.get(j["conclusion"]) in ("FAIL", "ABORT") for j in last)

    idle = [j for j in records if j["conclusion"] in ("skipped", "cancelled")]
    while (
        more := {j["job"] for j in idle if any(failed(above, j["run_attempt"]) for above in j["needs"])}
        - lost
    ):
        lost |= more
    return lost


def _task(run: Record, job: Record, lost: set[str]) -> Job:
    ran = _began(job)
    above = sorted({_without_copy(j["key"]) for j in run["jobs"] if j["job"] in job["needs"]})
    state = (
        STATES.get(job["conclusion"], "FAIL") if job["status"] == "completed" else None if ran else "QUEUED"
    )
    if state in ("SKIPPED", "ABORT") and not ran:
        state = "BLOCKED" if job["job"] in lost else "SKIPPED"
    return Job(
        run_id=job["key"], name=f"{run['workflow']}.{job['task']}", root=run["workflow"],
        label=job.get("copy"), integration="GITHUB", source="github", state=state, error=_reason(job, state),
        start=job["started_at"] if ran else "", end=job.get("completed_at") if ran else None,
        facets={
            "jobType": {"jobType": "TASK"},
            "parent": {"run": {"runId": run["key"]}},
            "github": {
                "name": job["task"] + (f"[{job['copy']}]" if job.get("copy") else ""),
                "queued_at": job.get("created_at") if ran else None,
                "log": {k: job[f"log_{k}"] for k in ("url", "tail", "of") if job.get(f"log_{k}")},
                "upstream": above,
            },
        },
    )  # fmt: skip


def _without_copy(key: str) -> str:
    return re.sub(r"(\[\d+\])?#\d+$", "", key)


def _reason(job: Record, state: str | None) -> str | None:
    if state == "ABORT":
        return "it was cancelled"
    if job["conclusion"] == "timed_out":
        return "it took longer than it may"
    step = next((s["name"] for s in job["steps"] if s.get("conclusion") == "failure"), None)
    return f"the step “{step}” failed" if state == "FAIL" and step else None


def _steps(run: Record, job: Record, results: list[Record]) -> Iterator[Job]:
    """What a job did besides dbt, which tells more about itself than the step it ran in."""
    calls = [parse_time(d["metadata"]["invocation_started_at"]) for d in results if d["results"]]
    for at, step in enumerate(job["steps"]):
        start, end = step.get("started_at"), step.get("completed_at")
        state = STATES.get(step.get("conclusion"), "FAIL") if end else None
        quick = end and state == "COMPLETE" and end <= start
        if not start or OWN_STEPS.match(step["name"]) or quick or state == "SKIPPED":
            continue
        if any(parse_time(start) <= call and (not end or call <= parse_time(end)) for call in calls):
            continue
        yield Job(
            run_id=f"github-step:{job['id']}/{at}", name=step["name"], root=run["workflow"],
            integration="GITHUB", source="github", start=start, end=end, state=state,
            facets={"jobType": {"jobType": "OPERATION"}, "parent": {"run": {"runId": job["key"]}}},
        )  # fmt: skip


def fetch(
    repository: str, since: str, config: Config, branch: str | None = None, known: Record | None = None
) -> Record:
    """Every run since then of the workflows that matter. `known` is what an earlier call returned: only runs
    that changed after it are asked for again.
    """
    home, now = f"/repos/{repository}", datetime.now(UTC)
    branch = branch or github.get(home)["default_branch"]
    commit = github.get(f"{home}/commits/{quote(branch, safe='')}")["sha"]
    known = known or {}
    before = {run["id"]: run for run in known.get("runs", [])}
    read = known["files"] if known.get("commit") == commit else {}  # Files change only with a commit.
    found = github.every(f"{home}/actions/workflows", {}, "workflows")
    files, workflows, left_out, runs = {}, [], [], []
    names = Counter(w["name"] for w in found)
    for workflow in found:
        at, name = workflow["path"], workflow["name"]
        plan = files[at] = read.get(at) or _plan(_text(home, at, branch))
        if name == at or names[name] > 1:  # It has no name, or not one of its own.
            name = Path(at).stem
        if not (plan["builds"] or _named(name, config)):
            left_out.append(name)
            continue
        asked, place = {"branch": branch}, f"{home}/actions/workflows/{workflow['id']}/runs"
        its = github.every(place, {**asked, "created": f">={since}"}, "workflow_runs")
        if plan["schedule"]:  # The last one by the clock can be older, and says when the next is due.
            last = github.get(place, {**asked, "event": "schedule", "per_page": 1})["workflow_runs"]
            its += [r for r in last if r["id"] not in {x["id"] for x in its}]
        starts = [parse_time(r["created_at"]) for r in its if r["event"] == "schedule"]
        workflows.append(
            {
                "dag_id": name, "by_hand": plan["by_hand"], "asked_at": now.isoformat(), "tool": "GitHub",
                "is_off": workflow["state"] == "disabled_manually",
                "is_idle": workflow["state"] == "disabled_inactivity", **_next(plan["schedule"], starts),
            }
        )  # fmt: skip
        for run in its:
            if run["event"] in NOT_REAL:
                continue
            old = before.get(run["id"])
            same = old and all(old.get(k) == run.get(k) for k in ("status", "updated_at", "run_attempt"))
            runs.append(old if same else _run(home, name, run, plan["jobs"], old))
    return {
        "repository": repository, "branch": branch, "commit": commit, "asked_at": now.isoformat(),
        "files": files, "pipelines": workflows, "left_out": sorted(left_out),
        "runs": sorted(runs, key=lambda r: r["created_at"]),
    }  # fmt: skip


def _next(clocks: list[Record], starts: list[datetime]) -> Record:
    """When it is due after its last start by the clock, and how long to wait for it. GitHub starts late when
    it is busy, sometimes by hours, and may leave a run out.
    """
    crons = [c for c in clocks if croniter.is_valid(c.get("cron", ""))]
    if not crons or not starts:
        return {}

    def due(at: datetime, way: str) -> list[datetime]:
        found = [croniter(c["cron"], at.astimezone(_zone(c))) for c in crons]
        return [getattr(cron, way)(datetime).astimezone(UTC) for cron in found]

    last = sorted(starts)[-10:]
    late = max((at - max(due(at, "get_prev")) for at in last), default=PATIENCE)
    return {
        "next_dagrun_run_after": min(due(last[-1], "get_next")).isoformat(),
        "grace_s": max(late, PATIENCE).total_seconds(),
    }


def _zone(clock: Record) -> ZoneInfo:
    try:
        return ZoneInfo(clock.get("timezone") or "UTC")
    except (ValueError, ZoneInfoNotFoundError):
        return ZoneInfo("UTC")


def runs_dbt(text: str) -> bool:
    return bool(BUILDS.search(re.sub(r"^\s*#.*", "", text, flags=re.MULTILINE)))


def _named(name: str, config: Config) -> bool:
    rules = (rule["task"].rpartition(".")[0] for rule in config.jobs)
    return any(shaped(rule).fullmatch(name) for rule in rules if rule)


def _text(home: str, path: str, branch: str) -> str:
    try:
        found = github.get(f"{home}/contents/{quote(path)}", {"ref": branch})
    except FileNotFoundError:  # Its file is gone, or it is one of GitHub's own.
        return ""
    return base64.b64decode(found["content"]).decode()


def _plan(text: str) -> Record:
    """When a workflow starts, and what each of its jobs is called and waits for."""
    try:
        said = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        said = {}
    starts = said.get("on", said.get(True)) or {}  # YAML takes `on` for a yes.
    clocks = (starts.get("schedule") or []) if isinstance(starts, dict) else []
    by_hand = "workflow_dispatch" in starts
    jobs = {
        at: {"name": job.get("name") or at, "needs": [needs] if isinstance(needs, str) else needs}
        for at, job in (said.get("jobs") or {}).items()
        if isinstance(needs := job.get("needs") or [], str | list)
    }
    return {"builds": runs_dbt(text), "schedule": clocks, "by_hand": by_hand, "jobs": jobs}


def _run(home: str, name: str, run: Record, plan: Record, old: Record | None) -> Record:
    done = {j["id"]: j for j in (old or {}).get("jobs", []) if j["status"] == "completed"}
    found = github.every(f"{home}/actions/runs/{run['id']}/jobs", {"filter": "all"}, "jobs")
    key = f"github:{_plain(name)}/{run['id']}"
    records = [done.get(j["id"]) or _job(home, j, plan) for j in _once(found)]
    copies: dict[str, list[str]] = defaultdict(list)
    for job in records:
        if job.get("copy") and job["copy"] not in copies[job["task"]]:
            copies[job["task"]].append(job["copy"])
    tries: Counter[str] = Counter()
    for job in sorted(records, key=lambda j: j["run_attempt"]):
        at = f"[{sorted(copies[job['task']]).index(job['copy'])}]" if job.get("copy") else ""
        within = f"{key}/{_plain(job['task'])}{at}"
        tries[within] += 1
        job |= {"key": f"{within}#{tries[within]}"}
    return {
        **{k: run.get(k) for k in RUN_FIELDS},
        "workflow": name, "file": Path(run["path"]).name, "key": key, "url": run["html_url"], "jobs": records,
    }  # fmt: skip


def _plain(name: str) -> str:
    return re.sub(r"[/#\[\]]", "-", name)


def _once(jobs: list[Record]) -> list[Record]:
    """Trying a run again lists the jobs that went well a second time, and skips the others a second time."""
    found: dict[tuple[str, str], Record] = {}
    for job in sorted(jobs, key=lambda j: (j["run_attempt"], j["id"])):
        ran = job["started_at"] if job.get("steps") or job["status"] != "completed" else ""
        if ran and (job["name"], ran) in found:
            continue
        found[job["name"], ran] = job
    tried = {name for name, ran in found if ran}
    return [job for (name, ran), job in found.items() if ran or name not in tried]


def _job(home: str, job: Record, plan: Record) -> Record:
    at = next((at for at, about in plan.items() if _fits(about["name"], at, job["name"])), None)
    copy = COPY.fullmatch(job["name"])
    kept = {k: job.get(k) for k in JOB_FIELDS} | {"log_url": job["html_url"]}
    kept |= {"task": copy[1] if copy else job["name"], "copy": copy[2] if copy else None}
    kept |= {"job": at or kept["task"], "needs": plan[at]["needs"] if at else []}
    kept["steps"] = [
        {**{k: s.get(k) for k in STEP_FIELDS}, "name": _title(s["name"])} for s in job.get("steps") or []
    ]
    if job["status"] == "completed" and kept["steps"]:
        kept |= _said(list(_lines(github.text(f"{home}/actions/jobs/{job['id']}/logs"))), kept)
    return kept


def _fits(name: str, at: str, job: str) -> bool:
    """A job can be named by an expression, and one of a matrix or of a shared workflow has more behind it."""
    parts = re.split(r"\$\{\{.*?\}\}", name)
    return bool(re.fullmatch(".*".join(map(re.escape, parts)) + r"( \(.*\))?( / .*)?", job))


def _title(name: str) -> str:
    """GitHub calls a step without a name after what it runs, such as `Run actions/checkout@<commit>`."""
    return without_values(re.sub(r"^Run (?:[\w./-]+/([\w.-]+)@\S+$)?", r"\1", name.split("\n")[0]))[:80]


def _lines(log: str) -> Iterator[tuple[str, str]]:
    """When each line was written, and the line."""
    for line in log.splitlines():
        if stamp := STAMP.match(line):
            yield f"{stamp[1]}Z", line[stamp.end() :]


def _said(lines: list[tuple[str, str]], job: Record) -> Record:
    """Of a job's log: what dbt built, and why the job failed. The rest is not kept."""
    results = dbtlog.documents(text for _, text in lines) or dbttext.documents(lines, f"github-{job['id']}")
    kept: Record = {"dbt": [_safe(d) for d in results]} if results else {}
    if job["conclusion"] in ("failure", "timed_out"):
        found = logs.pick(list(_events(_of_failed_step(lines, job["steps"]))))
        kept |= {"log_tail": found["lines"], "log_of": found["of"]}
    return kept


def _safe(doc: Record) -> Record:
    results = [{k: v for k, v in r.items() if k != "compiled_code"} for r in doc["results"]]
    for result in results:
        result["message"] = without_values(result.get("message") or "") or None
    return {**doc, "results": results}


def _of_failed_step(lines: list[tuple[str, str]], steps: list[Record]) -> Iterable[tuple[str, str]]:
    """GitHub gives a step's times in whole seconds, and marks its start in the log."""
    failed = next((s for s in steps if s.get("conclusion") in ("failure", "cancelled")), None)
    if not failed or not failed.get("started_at"):
        return lines
    starts = [at for at, (_, text) in enumerate(lines) if text.startswith("##[group]Run ")]
    errors = [at for at, (_, text) in enumerate(lines) if EXIT.match(text.removeprefix("##[error]"))]
    if not errors:
        return [x for x in lines if x[0][:19] >= failed["started_at"][:19]]
    return lines[max((at for at in starts if at < errors[0]), default=0) : errors[0]]


def _events(lines: Iterable[tuple[str, str]]) -> Iterator[Record]:
    """In the form in which Airflow gives a log. What a step was asked to do can hold values, so it goes."""
    asked = False
    for _, text in lines:
        if text.startswith("##[group]Run "):
            asked = True
        elif text.startswith("##[endgroup]"):
            asked = False
        elif not asked and not EXIT.match(text.removeprefix("##[error]")):
            plain = dbttext.plain(re.sub(r"^##\[\w+\]", "", text))
            yield {"event": plain, "level": "error" if text.startswith("##[error]") else "info"}
