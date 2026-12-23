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
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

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

RUN_FIELDS = ("id", "event", "status", "conclusion", "created_at", "updated_at", "run_attempt")
JOB_FIELDS = ("id", "name", "run_attempt", "status", "conclusion", "created_at", "started_at", "completed_at")
STEP_FIELDS = ("name", "status", "conclusion", "started_at", "completed_at")


def collect(files: list[Path], target: Path) -> tuple[list[Job], list[Record], list[str]]:
    """Runs and jobs, dbt's results in them, and the workflows left out because they fill other tables."""
    if not files:
        return [], [], []
    find = _finder(target)
    jobs: list[Job] = []
    results: list[Record] = []
    kept: Counter[str] = Counter()
    for saved in documents(files):
        by_hand = {w["name"]: w["by_hand"] for w in saved["workflows"]}
        for run in saved["runs"]:
            found = [doc for job in run["jobs"] for doc in _results(job, find)]
            asked, built = (any(doc[k] for doc in found) for k in ("tables", "built"))
            kept[run["workflow"]] += 0
            if asked and not built:
                continue
            kept[run["workflow"]] += 1
            results += [doc for doc in found if doc["results"]]
            home = {"github.repository": saved["repository"], "github.branch": saved["branch"]}
            jobs += _jobs(run, found, {**home, "github.by_hand": by_hand.get(run["workflow"], False)})
    return sorted(jobs, key=lambda j: j.start), results, sorted(name for name, n in kept.items() if not n)


def _finder(target: Path) -> Callable[[Record], str | None]:
    """The dbt id of what a result is about. A table of the same name in another schema is not it: someone
    tried something out there.
    """
    nodes = json.loads((target / "manifest.json").read_text())["nodes"]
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
        built = any(r["unique_id"].split(".")[0] in dbt.TABLES for r in found)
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
    bad = {j["job"] for j in records if j["last"] and STATES.get(j["conclusion"]) in ("FAIL", "ABORT")}
    needs = {j["job"]: j["needs"] for j in records if j["conclusion"] in ("skipped", "cancelled")}
    while more := {at for at, above in needs.items() if (bad | lost) & set(above)} - lost:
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
    home = f"/repos/{repository}"
    branch = branch or github.get(home)["default_branch"]
    before = {run["id"]: run for run in (known or {}).get("runs", [])}
    found = github.every(f"{home}/actions/workflows", {}, "workflows")
    workflows, left_out, runs = [], [], []
    names = Counter(w["name"] for w in found)
    for workflow in found:
        text = _text(home, workflow["path"], branch)
        name = workflow["name"] if names[workflow["name"]] == 1 else Path(workflow["path"]).stem
        if name == workflow["path"]:  # It has no name of its own.
            name = Path(workflow["path"]).stem
        if not matters(name, text, config):
            left_out.append(name)
            continue
        plan = _plan(text)
        asked = {"branch": branch, "created": f">={since}"}
        workflows.append({"name": name, "path": workflow["path"], "state": workflow["state"], **plan["on"]})
        for run in github.every(f"{home}/actions/workflows/{workflow['id']}/runs", asked, "workflow_runs"):
            if run["event"] in NOT_REAL:
                continue
            old = before.get(run["id"])
            same = old and all(old.get(k) == run.get(k) for k in ("status", "updated_at", "run_attempt"))
            runs.append(old if same else _run(home, name, run, plan["jobs"], old))
    return {
        "repository": repository, "branch": branch, "workflows": workflows, "left_out": sorted(left_out),
        "runs": sorted(runs, key=lambda r: r["created_at"]),
    }  # fmt: skip


def matters(name: str, text: str, config: Config) -> bool:
    code = re.sub(r"^\s*#.*", "", text, flags=re.MULTILINE)
    rules = (rule["task"].rpartition(".")[0] for rule in config.jobs)
    return bool(BUILDS.search(code)) or any(shaped(rule).fullmatch(name) for rule in rules if rule)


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
    return {"on": {"schedule": clocks, "by_hand": by_hand}, "jobs": jobs}


def _run(home: str, name: str, run: Record, plan: Record, old: Record | None) -> Record:
    done = {j["id"]: j for j in (old or {}).get("jobs", []) if j["status"] == "completed"}
    found = github.every(f"{home}/actions/runs/{run['id']}/jobs", {"filter": "all"}, "jobs")
    key = f"github:{_plain(name)}/{run['id']}"
    records = [done.get(j["id"]) or _job(home, j, plan) for j in _once(found)]
    copies: dict[str, list[str]] = defaultdict(list)
    for job in records:
        if job.get("copy") and job["copy"] not in copies[job["task"]]:
            copies[job["task"]].append(job["copy"])
    last = max((j["run_attempt"] for j in records), default=1)
    tries: Counter[str] = Counter()
    for job in sorted(records, key=lambda j: j["run_attempt"]):
        at = f"[{sorted(copies[job['task']]).index(job['copy'])}]" if job.get("copy") else ""
        within = f"{key}/{_plain(job['task'])}{at}"
        tries[within] += 1
        job |= {"key": f"{within}#{tries[within]}"}
    newest = {j["key"].partition("#")[0]: j["key"] for j in sorted(records, key=lambda j: j["run_attempt"])}
    for job in records:
        job["last"] = newest[job["key"].partition("#")[0]] == job["key"] or job["run_attempt"] == last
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
