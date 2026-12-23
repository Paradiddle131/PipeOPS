"""Decide what state everything is in, following the direction the data flows."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from croniter import croniter

from .config import Config
from .deliveries import verdict
from .graph import SENSITIVITY, Graph, parse_time
from .keys import ATTEMPT
from .openlineage import Job
from .text import without_values
from .timetable import Plan
from .traces import airflow_key

GOING = ("up_for_retry", "running", "queued", "scheduled", "restarting", "deferred", "up_for_reschedule")
UNHEARD = timedelta(minutes=10)  # A tool that is asked now and then is silent only after this long.
WHOLE = ("table", "seed")  # Made anew each time.
WORST = ("failed", "blocked", "stale")
END = datetime.max.replace(tzinfo=UTC)


def flow_order(graph: Graph) -> list[str]:
    """Parents before children. Tables that feed each other in a loop come last."""
    waiting = {at: len(parents) for at, parents in graph.parents().items()}
    children: dict[str, list[str]] = {at: [] for at in graph.nodes}
    for source, target in graph.edges:
        children[source].append(target)
    order = [at for at, count in waiting.items() if count == 0]
    for at in order:  # The list grows while it is read.
        for child in children[at]:
            waiting[child] -= 1
            if waiting[child] == 0:
                order.append(child)
    placed = set(order)
    return order + [at for at in graph.nodes if at not in placed]


def apply(
    graph: Graph,
    jobs: list[Job],
    config: Config,
    now: datetime,
    heard: datetime | None = None,
    timetable: dict[str, Plan] | None = None,
) -> None:
    """`heard` is when the orchestrator was last heard, if it has been silent since."""
    # dbt reports its own results better than its OpenLineage wrapper does, so only other jobs count here.
    wrote: dict[str, dict[str, Job]] = {}
    for job in jobs:
        if job.integration != "DBT":
            for at in job.outputs:
                same = wrote.setdefault(at, {})
                key = airflow_key(job) or job.run_id  # Airflow and OpenLineage may both report one task.
                if same.get(key) and same[key].by_hand:
                    continue
                if job.end or key not in same:
                    same[key] = job
    going = _going(jobs)
    parents, timetable = graph.parents(), timetable or {}
    unsure: dict[str, Unsure] = {}
    began: dict[str, datetime] = {}  # The last run of each pipeline that Airflow starts by the clock.
    for job in jobs:
        if job.name in timetable and job.start:
            began[job.name] = max(parse_time(job.start), began.get(job.name, parse_time(job.start)))
    for at in flow_order(graph):
        node = graph.nodes[at]
        above = [graph.nodes[p] for p in parents[at]]
        writers = sorted(wrote.get(at, {}).values(), key=_began)
        # What still runs or will be tried again says nothing yet, and the table is as it was.
        settled = [w for w in writers if w.state not in (None, "QUEUED") and _task(w) not in going]
        last = settled[-1] if settled else writers[-1] if writers else None
        plan = timetable.get(writers[-1].root) if writers else None
        since = began.get(plan.name) if plan else None
        tool, silent = "Airflow", heard
        if plan and plan.asked:
            tool, silent = plan.tool, plan.asked if now - plan.asked > UNHEARD else None
        _set_status(node, last, _states(above), config, silent or now, since)
        built = _good_at(node)
        if plan and plan.due(silent or now) and node["status"] == "ok" and built and built < plan.next:
            node["status"], node["status_reason"] = "stale", plan.why(silent or now)
        if silent and node["status"] == "ok" and _missed(node, config, now, plan, since):
            node["status"], node["status_reason"] = "unknown", f"due again since {tool} was last heard"
        if found := _unsure(node, settled, [unsure[p] for p in parents[at] if p in unsure]):
            unsure[at] = found
        node["history"] = node.get("history") or [_run(job) for job in _whole(writers)] or None
        named = (graph.edges[p, at].get("job") for p in parents[at])
        node["job"] = next(filter(None, named), writers[-1].root if writers else None)
        node["knowledge"] = node.get("knowledge") or ("full" if node.get("description") else "partial")
        node["little_known"] = node["knowledge"] == "unknown"
        states = {s for p in above for s in (p.get("status"), p.get("upstream_status"))}
        node["upstream_status"] = next((s for s in WORST if s in states), "ok" if above else None)
        _set_sensitivity(node, above, config)


@dataclass
class Unsure:
    """Someone marked what fills a table as success. What reads it since then may lack the same."""

    since: datetime
    until: datetime  # It was filled again.


def _unsure(node: dict[str, Any], settled: list[Job], above: list[Unsure]) -> Unsure | None:
    marked = next((n for n in range(len(settled) - 1, -1, -1) if settled[n].by_hand), None)
    # What dbt says it built is there, whatever its task did after that.
    if marked is not None and (node["status"] == "unknown" or not node.get("run")):
        good = (parse_time(w.end) for w in settled[marked + 1 :] if w.state == "COMPLETE" and w.end)
        return Unsure(_began(settled[marked]), next(good, END))
    ends = [parse_time(w.end) for w in settled if w.state == "COMPLETE" and w.end]
    built = max(filter(None, (_good_at(node), *ends)), default=None)  # Tasks can say it before dbt does.
    if node["status"] != "ok" or not built or not any(u.since <= built < u.until for u in above):
        return None
    node["status"] = "unknown"
    node["status_reason"] = "built on something that was marked or deleted by hand"
    return Unsure(built, END)


def _states(above: list[dict[str, Any]]) -> set[str | None]:
    """How everything it reads is doing. Nobody checks most sources, so those say nothing beside a table."""
    told = [p.get("status") for p in above if p["stage"] != "source" or p.get("status") != "unknown"]
    return set(told or ["unknown"] * bool(above))


def _began(job: Job) -> datetime:
    at = job.start or job.end
    return parse_time(at) if at else END


def _whole(writers: list[Job]) -> list[Job]:
    """Finished work, without what a task's own script says it wrote while that task ran."""
    done = [(_began(job), parse_time(job.end), job) for job in writers if job.end]
    return [
        job
        for start, end, job in done
        if airflow_key(job) or not any(airflow_key(t) and s <= start and end <= e for s, e, t in done)
    ]


def _task(job: Job) -> str:
    return (airflow_key(job) or job.run_id).split(ATTEMPT)[0]


def _going(jobs: list[Job]) -> set[str]:
    """Tasks that Airflow has not finished with, whatever became of their earlier tries."""
    last: dict[str, dict[str, Any]] = {}
    for job in jobs:
        if job.source == "airflow" and (record := job.facets.get("airflow", {}).get("taskInstance")):
            before = last.setdefault(_task(job), record)
            if (record.get("try_number") or 0) > (before.get("try_number") or 0):
                last[_task(job)] = record
    return {task for task, record in last.items() if record.get("state") in GOING}


def _set_status(
    node: dict[str, Any],
    job: Job | None,
    above: set[str | None],
    config: Config,
    now: datetime,
    since: datetime | None,
) -> None:
    run, freshness = node.get("run") or {}, node.get("freshness") or {}
    success = node.get("last_success")
    if not success and job and job.state == "COMPLETE":
        success = {"at": job.end}
    if kept := node.get("kept_at"):
        success = {**(success or {}), "at": max(kept, (success or {}).get("at") or kept, key=parse_time)}
    output = node["stage"] == "output"
    # A failed dbt task does not mean every table in it failed: dbt says which. Unless dbt never got there.
    unreported = job and not (run and job.start and parse_time(run["at"]) >= parse_time(job.start))

    status, reason = "unknown", None
    if run.get("state") in ("error", "fail"):
        status, reason = "failed", _short(run.get("message"))
    elif node.get("tests_failed"):
        status, reason = "failed", tests_failed(node)
    elif unreported and job.by_hand:
        reason = _short(job.error)
    elif unreported and job.state == "FAIL":
        status, reason = "failed", _short(job.error) or f"{job.name} failed"
    elif run.get("state") == "skipped" or (unreported and job.state == "BLOCKED"):
        status, reason = "blocked", "waiting on a failure upstream"
    elif run.get("state") == "unknown":
        reason = run["message"]
    elif said := verdict(node, success and success["at"]):
        status, reason = said
    elif freshness.get("state") in ("warn", "error"):
        told = f"last loaded {freshness['loaded_at'] or 'never'}" if "loaded_at" in freshness else None
        status, reason = "stale", told or "no new data for too long"
    elif success and parse_time(success["at"]) < _due(node, config, now, since):
        status, reason = "stale", f"last built {success['at']}"
    elif output and above & {"failed", "blocked"}:
        status, reason = "blocked", "reads something that failed"
    elif output and "stale" in above:
        status, reason = "stale", "reads something late"
    elif not success and freshness.get("state") == "pass" and _long_ago(node.get("checked_at"), config, now):
        reason = f"last checked {node['checked_at']}"
    elif success or freshness.get("state") == "pass" or (output and above == {"ok"}):
        status = "ok"

    node["status"], node["status_reason"] = status, reason
    node["last_run_at"] = run.get("at") or (job.end if job else None) or freshness.get("loaded_at")
    node["duration_s"] = run.get("duration_s") or (_run(job).get("duration_s") if job and not run else None)
    rows = (success or {}).get("rows")
    if rows or (rows == 0 and node.get("materialized") in WHOLE):  # Others may just have nothing new.
        node["rows"] = rows


def _long_ago(at: str | None, config: Config, now: datetime) -> bool:
    return bool(at) and parse_time(at) < now - timedelta(hours=config.late_after_hours)


def tests_failed(node: dict[str, Any]) -> str:
    if not node.get("tests_failed"):  # What failed is closed to this reader.
        return "tests failed"
    return f"{node['tests_failed']} of {node['tests_run']} tests failed"


def _run(job: Job) -> dict[str, Any]:
    states = {"COMPLETE": "success", "FAIL": "error", "BLOCKED": "skipped"}
    run: dict[str, Any] = {"at": job.end, "state": states.get(job.state or "", "unknown")}
    if job.start and job.end:
        run["duration_s"] = round((parse_time(job.end) - parse_time(job.start)).total_seconds(), 2)
    return run


def _good_at(node: dict[str, Any]) -> datetime | None:
    """When it was last built, or last found still good."""
    return max((parse_time(at) for at in (node["last_run_at"], node.get("kept_at")) if at), default=None)


def _missed(
    node: dict[str, Any], config: Config, now: datetime, plan: Plan | None, since: datetime | None
) -> bool:
    if not (built := _good_at(node)):
        return False
    overdue = plan and plan.next + plan.grace < now
    return built < _due(node, config, now, since) or bool(overdue and built < plan.next)


def _due(node: dict[str, Any], config: Config, now: datetime, since: datetime | None) -> datetime:
    """It is late when nothing came after this. `since` is when the last run of its pipeline began: what that
    one built is as new as it can be, however long ago that was.
    """
    if node.get("schedule"):
        return croniter(node["schedule"], now).get_prev(datetime)
    late = now - timedelta(hours=config.late_after_hours)
    return min(late, since) if since else late


def _short(message: str | None) -> str | None:
    return re.sub(r"\s+", " ", without_values(message or "")).strip()[:200] or None


def _set_sensitivity(node: dict[str, Any], above: list[dict[str, Any]], config: Config) -> None:
    """Keep the label someone gave, and note the strictest level among it and everything it is built from."""
    built_from = [p["sensitivity_inherited"] for p in above if "sensitivity_inherited" in p]
    own = node.get("sensitivity") if node.get("sensitivity") in SENSITIVITY else None
    node["sensitivity"] = own or "unclassified"
    node["sensitivity_inherited"] = max([own or config.unlabelled, *built_from], key=SENSITIVITY.__getitem__)
