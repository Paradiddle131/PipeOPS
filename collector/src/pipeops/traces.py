"""Join what every source reported about runs into one tree per run, and connect the trees.

A reader returns spans under a `key` that names the same piece of work in every tool, with the key of its
parent. Spans with the same key become one. `traces.schema.json` describes the result.
"""

import ast
import hashlib
import json
import re
from bisect import bisect_right
from collections import defaultdict
from functools import reduce
from graphlib import CycleError, TopologicalSorter
from operator import or_
from pathlib import Path
from typing import Any

from . import dbt, keys, waits
from .graph import Graph, day_in, parse_time
from .openlineage import Job
from .text import without_values

Span = dict[str, Any]
Spans = dict[str, Span]  # by key

STATUS = {
    "COMPLETE": "ok", "success": "ok", "pass": "ok", "warn": "ok",
    "FAIL": "failed", "ABORT": "failed", "error": "failed", "fail": "failed", "failed": "failed",
    "BLOCKED": "blocked", "SKIPPED": "skipped", "reused": "skipped", "QUEUED": "queued", None: "running",
}  # fmt: skip
STARTED_BY = {"scheduled": "schedule", "asset_triggered": "data", "backfill": "backfill"}
DBT_NODES = ("model.", "seed.", "snapshot.", "test.")
TESTS = "+tests"
SMALL, QUICK = {"query": "queries", "operation": "operations"}, 1.0  # What _fold puts together.
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def collect(
    jobs: list[Job], target: Path, run_files: list[Path], known: set[str], *reported: Spans
) -> list[dict[str, Any]]:
    """Every run in the files given, newest first. `known` are the nodes of the graph.

    `reported` holds what other readers found. They come first, so OpenTelemetry's ids are kept.
    """
    observed, built = from_jobs(jobs), from_dbt(target, run_files)
    for key in [k for k in observed if k.endswith(TESTS) and k.split("/")[0] in built]:
        del observed[key]  # dbt's own file lists every test.
    spans = merge(*reported, observed, built)
    _drop_echoes(spans)
    _move_into_pods(spans)
    spans = _gather_attempts(spans)
    _adopt(spans)
    for key, span in spans.items():
        span["id"] = span.get("id") or _short_id(key)
        span["status_reason"] = _short(span.get("status_reason"))
        if tail := (span.get("log") or {}).get("tail"):
            span["log"] = span["log"] | {"tail": [without_values(line) for line in tail]}
        for side in ("reads", "writes", "checks"):
            span[side] = [at for at in span.get(side, []) if at in known]
    traces = _trees(spans)
    _link(spans)
    return [_trace(root, members) for root, members in traces if len(members) > 1 or not _did_nothing(root)]


def _did_nothing(root: Span) -> bool:
    """dbt had nothing to build, and nobody says which run that was in."""
    return root["kind"] == "command" and root["tool"] == "dbt" and root["status"] == "ok"


def from_jobs(jobs: list[Job]) -> Spans:
    """What GitHub, OpenLineage and Airflow's own records say. The others name a task alike."""
    names = {job.run_id: airflow_key(job) or _dbt_key(job) or job.run_id for job in jobs}
    by_source: dict[str, Spans] = defaultdict(dict)
    for job in jobs:
        key = names[job.run_id]
        span = _job_span(job, key, names)
        if span["kind"] == "query" and span["status"] == "ok" and not (job.inputs or job.outputs):
            continue  # Airflow reports a query it could not read as an empty one.
        by_source[job.source][key] = span
    # Airflow's records come last, whichever job began first: only they have the lines of the log.
    return merge(*(by_source[source] for source in sorted(by_source, key="airflow".__eq__)))


def _job_span(job: Job, key: str, names: dict[str, str]) -> Span:
    facets = job.facets
    about = _airflow_facet(job)
    task, run, instance = (about.get(k) or {} for k in ("task", "dagRun", "taskInstance"))
    kind = (facets.get("jobType") or {}).get("jobType", "job").lower()
    parent = ((facets.get("parent") or {}).get("run") or {}).get("runId")
    name = (facets.get("dbt_node") or {}).get("unique_id") or job.name
    name = name.split(".")[2] if name.startswith(DBT_NODES) else name
    label = f"[{job.label}]" if job.label else ""
    reported = UUID.fullmatch(job.run_id)
    span = {
        "key": key,
        "id": job.run_id.replace("-", "")[-16:] if reported else _short_id(key),
        "trace": job.run_id.replace("-", "") if reported else None,
        "parent": names.get(parent, parent),
        "name": f"{task['task_id']}{label}" if task else name,
        "kind": {"dag": "pipeline", "job": "command"}.get(kind, kind),
        "tool": (job.integration or "").lower() or None,
        "status": STATUS.get(job.state, "unknown"),
        "status_reason": job.error,
        "queued_at": instance.get("scheduled_when") or instance.get("queued_when"),
        "start": job.start or None,
        "end": job.end,
        "reads": sorted(job.inputs),
        "writes": sorted(job.outputs),
        "rows": job.rows,
        "pod": instance.get("pod"),
        "runs_dbt": instance.get("runs_dbt")
        or keys.calls_dbt((facets.get("sourceCode") or {}).get("sourceCode") or ""),
        "log": {k: instance[f"log_{k}"] for k in ("url", "tail", "of") if instance.get(f"log_{k}")},
        "attributes": {"airflow.pool": instance["pool"]} if instance.get("pool") else None,
        "seen_by": [job.source],
        "by_hand": job.by_hand,
        **facets.get("github", {}),
    }
    if key.endswith(TESTS):
        span |= {"name": f"tests on {name}", "checks": span["reads"]}
    if "Sensor" in (task.get("operator_class") or ""):
        span["kind"] = "wait"
    if kind == "dag" and run:
        started_by = STARTED_BY.get(run.get("run_type"), run.get("run_type") or "unknown")
        span |= {
            "queued_at": run.get("queued_at") or run.get("run_after"),
            "data_from": run.get("data_interval_start") or day_in(run["run_id"]),
            "data_to": run.get("data_interval_end"),
            "logical_date": run.get("logical_date") or run.get("execution_date"),
            "trigger": {"kind": started_by},
            "attributes": {"airflow.dag_run.run_id": run["run_id"]}
            | ({"airflow.version": run["airflow"]} if run.get("airflow") else {}),
            "started_by": [
                keys.airflow_task(
                    keys.airflow_run(e["source_dag_id"], e["source_run_id"]), e["source_task_id"], None, None
                )
                for e in run.get("asset_events", [])
                if e.get("source_dag_id")
            ],
        }
    elif task:
        within = key[: key.index("/", key.index("/") + 1)]
        for field in ("upstream", "downstream"):
            if (needed := task.get(f"{field}_task_ids")) is not None:
                span[field] = [f"{within}/{t}" for t in task_names(needed)]
    return span


def _airflow_facet(job: Job) -> dict[str, Any]:
    """The start of a pipeline also has a facet called airflow, which describes its tasks and not the run."""
    found = (job.facets.get(name) or {} for name in ("airflowDagRun", "airflow"))
    return next((f for f in found if "dagRun" in f), {})


def airflow_key(job: Job) -> str | None:
    about = _airflow_facet(job)
    if not about:
        return None
    key = keys.airflow_run(about["dagRun"]["dag_id"], about["dagRun"]["run_id"])
    if "task" not in about:
        return key
    instance = about.get("taskInstance") or {}
    return keys.airflow_task(
        key, about["task"]["task_id"], instance.get("map_index"), instance.get("try_number")
    )


def _dbt_key(job: Job) -> str | None:
    invocation = (job.facets.get("dbt_run") or {}).get("invocation_id")
    if not invocation:
        return None
    node = (job.facets.get("dbt_node") or {}).get("unique_id")
    if _bundles_tests(job):
        node += TESTS
    return keys.dbt(invocation, node)


def _bundles_tests(job: Job) -> bool:
    """dbt-ol reports all tests on a table as one run, which carries the table's own id."""
    node = (job.facets.get("dbt_node") or {}).get("unique_id") or ""
    return (job.facets.get("jobType") or {}).get("jobType") == "TEST" and not node.startswith("test.")


def task_names(written: str | list[str] | None) -> list[str]:
    """Airflow sends its lists as text: "['extract', 'load']"."""
    return ast.literal_eval(written) if isinstance(written, str) else written or []


def _short_id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _gather_attempts(spans: Spans) -> Spans:
    """A task tried once is one span. One tried more often gets a span of its own, with its tries inside."""
    tries = defaultdict(list)
    for key, span in spans.items():
        task, _, number = key.partition(keys.ATTEMPT)
        if number:
            tries[task].append((int(number), span))
    moved = {}
    for task, attempts in tries.items():
        attempts.sort(key=lambda a: a[0])
        first, last = attempts[0][1], attempts[-1][1]
        if len(attempts) == 1:
            moved[last["key"]] = task
            spans[task] = {**last, "key": task}
            del spans[last["key"]]
            continue
        spans[task] = {
            **{k: v for k, v in last.items() if k not in ("log", "pod", "reads", "writes", "rows", "trace")},
            "key": task, "id": _short_id(task),
            "start": first.get("start"), "queued_at": first.get("queued_at"),
        }  # fmt: skip
        before = None
        for number, attempt in attempts:
            attempt |= {
                "parent": task, "name": f"try {number}", "kind": "attempt",
                "after": [{"key": before, "why": "retry"}] if before else [],
            }  # fmt: skip
            attempt.pop("upstream", None)
            attempt.pop("downstream", None)
            before = attempt["key"]
    for span in spans.values():
        span["parent"] = moved.get(span.get("parent"), span.get("parent"))
    return spans


def from_dbt(target: Path, run_files: list[Path]) -> Spans:
    manifest = json.loads((target / "manifest.json").read_text())
    items = {**manifest["nodes"], **manifest["sources"], **manifest.get("exposures", {})}
    needs = {
        key: [p for p in (i.get("depends_on") or {}).get("nodes", []) if p in items]
        for key, i in items.items()
    }
    spans: Spans = {}
    for doc in dbt.told(run_files, manifest["nodes"]):
        about = doc["metadata"]
        command = keys.dbt(about["invocation_id"])
        ran = {r["unique_id"] for r in doc["results"]}
        gates = _test_gates(ran, needs) if (doc.get("args") or {}).get("which") == "build" else {}
        for result in doc["results"]:
            unique = result["unique_id"]
            if result["status"] == "no-op":  # dbt lists dashboards too, though it does nothing for them.
                continue
            item = items.get(unique) or {}
            if (item.get("config") or {}).get("materialized") == "ephemeral":  # Never a table.
                continue
            spans[f"{command}/{unique}"] = _dbt_span(command, result, item, items, needs.get(unique, []))
            spans[f"{command}/{unique}"]["after"] = [
                {"key": f"{command}/{test}", "why": "order"} for test in gates.get(unique, [])
            ]
        inside = [s for s in spans.values() if s["parent"] == command]
        start = about.get("invocation_started_at")
        first = min((s["start"] for s in inside if s["start"]), default=None)
        states = {s["status"] for s in inside}
        ended = "failed" if "failed" in states else "unknown" if "unknown" in states else "ok"
        going, error = doc.get("running"), doc.get("error")
        spans[command] = {
            "key": command,
            "id": _short_id(command),
            "trace": about["invocation_id"].replace("-", ""),
            "parent": doc.get("within"),
            "name": f"dbt {(doc.get('args') or {}).get('which', 'run')}",
            "kind": "command",
            "tool": "dbt",
            "status": "running" if going else "failed" if error else ended,
            "status_reason": error,
            "start": start or first or about["generated_at"],
            "end": None if going else about["generated_at"],
            "seen_by": ["dbt"],
            "pod": doc["pod"],
            "called": (doc.get("args") or {}).get("invocation_command"),
        }
        if start and first:  # Reading the project can take longer than building the tables.
            key = keys.dbt_start(about["invocation_id"])
            spans[key] = {
                "key": key, "id": _short_id(key), "parent": command, "name": keys.START_UP, "kind": "wait",
                "tool": "dbt", "status": "ok", "start": start, "end": first, "seen_by": ["dbt"],
            }  # fmt: skip
    return spans


def _dbt_span(command: str, result: dict, item: dict, items: dict, parents: list[str]) -> Span:
    unique = result["unique_id"]
    kind, test = unique.split(".")[0], unique.startswith("test.")
    timing = [t for t in result["timing"] if t.get("started_at")]
    status = "blocked" if result["status"] == "skipped" else STATUS.get(result["status"], "unknown")
    about = items.get(dbt.tested(item)) if test and item else None
    code = result.get("compiled_code")
    about_it = {"dbt.code": code and keys.code_name(code)}
    about_it |= {"dbt.full_refresh": result["anew"] and kind == "model"}
    telling = status in ("failed", "unknown") or result["status"] == "warn"
    return {
        "key": f"{command}/{unique}",
        "id": _short_id(f"{command}/{unique}"),
        "parent": command,
        "name": item.get("name") or [unique, *unique.split(".")[2:3]][-1],
        "kind": kind,
        "tool": "dbt",
        "worker": (result.get("thread_id") or "").split(" ")[0] or None,
        "status": status,
        "status_reason": result.get("message") if telling else None,
        "warned": True if result["status"] == "warn" else None,
        "cut": result["cut"],
        "start": timing[0]["started_at"] if timing else None,
        "end": next((t["completed_at"] for t in reversed(timing) if t.get("completed_at")), None),
        "reads": [dbt.address(items[p]) for p in parents],
        "writes": [dbt.address(item)] if item and not test else [],
        "checks": [dbt.address(about)] if about else [],
        "rows": None if test else dbt.rows_written(result),
        "failures": result.get("failures") if test else None,
        "attributes": {k: v for k, v in about_it.items() if v} or None,
        "seen_by": ["dbt"],
    }


def _test_gates(ran: set[str], needs: dict[str, list[str]]) -> dict[str, list[str]]:
    """`dbt build` starts a model only after the tests of what it reads, if it is built from all they read."""
    above: dict[str, set[str]] = {}

    def ancestors(key: str) -> set[str]:
        if key not in above:
            above[key] = set()  # Ends a loop, which dbt itself refuses.
            above[key] = {a for p in needs.get(key, []) for a in (p, *ancestors(p))}
        return above[key]

    tests = defaultdict(set)
    for key in ran:
        if key.startswith("test."):
            for parent in needs.get(key, []):
                tests[parent].add(key)
    return {
        key: sorted(
            {t for p in needs.get(key, []) for t in tests[p] if set(needs[t]) <= ancestors(key)}
        )
        for key in ran
        if not key.startswith("test.")
    }  # fmt: skip


def merge(*reported: Spans) -> Spans:
    """Later readers know better, except about where a span belongs, which the first to see it says."""
    out: Spans = {}
    for spans in reported:
        for key, span in spans.items():
            known = out.get(key)
            if known is None:
                out[key] = span
                continue
            again = known.get("end") and _seconds(span.get("start")) > _seconds(known["end"])
            unsure = span["status"] in ("running", "unknown") and not span.get("by_hand")
            if unsure and known["status"] != "unknown" and not again:
                span = {**span, "status": known["status"]}  # Reported before the other saw it end.
            if span.get("queued_at") and known.get("queued_at"):
                # Airflow forgets when a task was queued if it waits twice. A run is queued after it was due.
                pick = max if span["kind"] == "pipeline" else min
                span = {**span, "queued_at": pick(span["queued_at"], known["queued_at"], key=_seconds)}
            if span["tool"] == "dbt" and known.get("start") and span["kind"] in ("command", "wait"):
                # dbt's own files start the clock seconds later, when dbt has loaded.
                span = {**span, "start": min(span["start"] or known["start"], known["start"], key=_seconds)}
            if again and span["status"] == "running":
                known = {**known, "end": None}  # A run that was cleared goes on after it had ended.
            kept = {k: known[k] for k in ("id", "trace", "parent") if known.get(k)}
            seen = known["seen_by"] + [s for s in span["seen_by"] if s not in known["seen_by"]]
            out[key] = (
                known | {k: v for k, v in span.items() if v not in (None, [])} | kept | {"seen_by": seen}
            )
    return out


def _drop_echoes(spans: Spans) -> None:
    """Leave out what one source tells again, and worse: a task's queries, and a mapped task as a whole."""
    timed = {s.get("parent") for s in spans.values() if s["kind"] == "query" and "otel" in s["seen_by"]}
    copied = {found[0] for key in spans if (found := re.match(r"airflow:.+(?=\[\d+\]#\d+$)", key))}
    for key, span in list(spans.items()):
        echo = span["kind"] == "query" and span["seen_by"] == ["openlineage"] and span.get("parent") in timed
        if echo or (key in copied and span["status"] == "blocked"):
            del spans[key]


def _short(reason: str | None) -> str | None:
    return (
        reason and without_values(reason.split("\nremote_pod:")[0])[:500]
    )  # Airflow adds the whole description of a pod.


def _move_into_pods(spans: Spans) -> None:
    """What ran in a pod belongs in it, also when it was killed before it could say who started it."""
    for span in spans.values():
        pod, above = None if span["kind"] == "pod" else span.get("pod"), spans.get(span.get("parent"), {})
        inside = above.get("pod") == pod and above.get("tool") != "airflow"  # Tasks carry the name too.
        if span["tool"] != "airflow" and pod and not inside and keys.pod(pod) in spans:
            span["parent"] = keys.pod(pod)


def explain_deliveries(graph: Graph, spans: Spans) -> None:
    """Link a delivery nobody declared to what the task that wrote it read, as its own queries tell."""
    fed = {target for _, target in graph.edges}
    lost = {at for at, n in graph.nodes.items() if n.get("layer") == "undeclared" and at not in fed}
    for span in spans.values():
        above = span
        while above and not above.get("writes"):
            above = spans.get(above.get("parent"))
        for target in lost.intersection(above["writes"] if above else ()):
            for source in graph.nodes.keys() & set(span.get("reads", [])):
                graph.link(source, target, ["otel"])


def _adopt(spans: Spans) -> None:
    """Put a dbt command nobody claims under the task that started its pod, else under the one that fits.

    A task fits when it ran at that time, and fills the same tables or says itself that it calls dbt. Before
    dbt has filled any, it fits when it gave the same command in another run. A script that only reports what
    it wrote fits the task that writes the same.
    """
    built = defaultdict(set)
    for span in spans.values():
        if span["tool"] == "dbt" and span.get("parent"):
            built[span["parent"]].update(span.get("writes", []))
    airflow = {k: s for k, s in spans.items() if s["tool"] == "airflow" and s.get("start")}
    pods = {s["pod"]: s["key"] for s in spans.values() if s["tool"] == "airflow" and s.get("pod")}
    gave, left = defaultdict(set), []
    for key, command in spans.items():
        if command["kind"] != "command" or command["tool"] not in ("dbt", None):
            continue
        filled = built[key] or set(command.get("writes") or [])
        if command.get("parent") not in spans:
            if command.get("pod") in pods:
                command["parent"] = pods[command["pod"]]
            elif filled:
                _claim(command, [t for t in airflow.values() if filled & set(t.get("writes") or [])])
                if command["tool"] is None and command["start"] == command["end"] and command.get("parent"):
                    task = airflow[
                        command["parent"]
                    ]  # It only said when it was done, so the task took the time.
                    task["writes"], command["writes"] = sorted({*task["writes"], *command["writes"]}), []
            if command["tool"] == "dbt" and not command.get("parent"):
                left.append(command)
        if command["tool"] == "dbt" and command.get("parent") in airflow:
            gave[_command(command)].add(_task(command["parent"]))
    tried = {t.get("parent") for t in airflow.values() if t["kind"] == "attempt"}
    for command in left:
        called = _command(command)
        _claim(
            command,
            [
                t
                for k, t in airflow.items()
                if k not in tried and (t.get("runs_dbt") or (called and _task(k) in gave[called]))
            ],
        )
        if not command.get("parent"):  # Python code can call dbt too, and nothing in its record says so.
            took = _seconds(command["end"]) - _seconds(command["start"])
            _claim(
                command,
                [
                    t
                    for k, t in airflow.items()
                    if k not in tried
                    and t["kind"] not in ("pipeline", "wait")
                    and (
                        "dbt" in _task(k)[1].lower()
                        or _seconds(t.get("end")) - _seconds(t["start"]) < 2 * took
                    )
                ],
            )


def _claim(command: Span, tasks: list[Span]) -> None:
    start, end = _seconds(command["start"]), _seconds(command["end"])
    around = [t for t in tasks if _seconds(t["start"]) <= start and end <= _seconds(t.get("end"))]
    if len(around) == 1:  # With two runs of a pipeline at once, a guess could be wrong.
        command |= {"parent": around[0]["key"], "derived": True}


def _task(key: str) -> tuple[str, str]:
    dag, _, task = key.partition(keys.ATTEMPT)[0].split("/", 2) if key.count("/") > 1 else (key, "", "")
    return dag, task


def _command(span: Span) -> str:
    """How dbt was called, without what differs from run to run: dates and folders."""
    return " ".join(word for word in (span.get("called") or "").split() if not re.search(r"[\d/]", word))


def _trees(spans: Spans) -> list[tuple[Span, list[Span]]]:
    children = defaultdict(list)
    for span in spans.values():
        if span.get("parent") not in spans:
            span["parent"] = None
        children[span["parent"]].append(span)
    traces = []
    for root in children[None]:
        members = [root]
        root["step"], trace = root["name"], root.get("trace") or _short_id(root["key"]) * 2
        for span in members:  # The list grows while it is read.
            span["trace"] = trace
            below = sorted(children[span["key"]], key=lambda s: (s.get("start") or "~", s["name"]))
            step = span["step"].rpartition("/")[0] if span["kind"] == "attempt" else span["step"]
            for child in below:  # However often a task was tried, its parts keep their name.
                child["step"] = f"{step}/{child['name']}"
            members += below
            if not span.get("start") and span["status"] not in ("blocked", "skipped", "queued"):
                span["start"] = min((s["start"] for s in below if s.get("start")), default=None)
            if span["status"] in ("blocked", "skipped"):
                span["start"] = span["end"] = None  # dbt-ol gives a skipped test the time of its report.
            if span["status"] == "running" and (root.get("end") or spans.get(span["parent"], {}).get("end")):
                span["status"] = "unknown"  # Whatever ran it was stopped.
        began = [s for s in members[1:] if s["parent"] == root["key"] and s.get("start")]
        if first := min(began, key=lambda s: _seconds(s["start"]), default=None):
            if _seconds(first["start"]) < _seconds(root.get("start")):  # The run was cleared and ran again.
                root |= {"start": first["start"], "queued_at": first.get("queued_at")}
        below = defaultdict(set)
        for span in reversed(members):  # A table is written by the innermost step that names it.
            span["writes"] = [at for at in span["writes"] if at not in below[span["key"]]]
            if span["parent"]:
                below[span["parent"]] |= below[span["key"]] | set(span["writes"])
        traces.append((root, members))
    return sorted(traces, key=lambda t: t[0].get("start") or "", reverse=True)


def _link(spans: Spans) -> None:
    """Point each span at what it waited for: what its tool says, then whoever last wrote what it reads."""
    copies = defaultdict(list)  # A mapped task is one name to Airflow and many spans here.
    for key in spans:
        copies[re.sub(r"\[\d+\]$", "", key)].append(key)
    for span in spans.values():
        links = span.setdefault("after", [])
        links += [{"key": k, "why": "order"} for task in span.get("upstream", []) for k in copies[task]]
        links += [{"key": k, "why": "trigger"} for task in span.get("started_by", []) for k in copies[task]]
        for key in (k for task in span.get("downstream", []) for k in copies[task]):
            if "upstream" not in spans[key]:  # A task that never ran cannot say it itself.
                spans[key].setdefault("after", []).append({"key": span["key"], "why": "order"})

    wrote = defaultdict(list)
    for span in spans.values():
        for at in span.get("writes", []):
            wrote[at].append(span)
    for writers in wrote.values():
        writers.sort(key=lambda s: _seconds(s.get("end")))
    ends = {at: [_seconds(s.get("end")) for s in writers] for at, writers in wrote.items()}

    for span in spans.values():
        for at in span.get("reads", []):
            source = _source(span, wrote.get(at, []), ends.get(at, []))
            if source and source is not span:
                span["after"].append({"key": source["key"], "why": "data", "node": at, "derived": True})
    waits.learn(spans)

    runs = defaultdict(list)
    for span in spans.values():
        runs[span["trace"]].append(span)
    for members in runs.values():
        _drop_implied(members)
    for span in spans.values():
        links, seen = [], set()
        for link in sorted(span["after"], key=lambda x: x["why"] != "data"):
            other = spans.get(link.pop("key"))
            if other and other["key"] not in seen:
                seen.add(other["key"])
                elsewhere = {"trace": other["trace"]} if other["trace"] != span["trace"] else {}
                links.append({**elsewhere, "span": other["id"], **link})
        span["after"] = links


def _drop_implied(spans: list[Span]) -> None:
    """Airflow links a task to every task it takes a value from, also to those another link already covers."""
    inside = {s["key"]: s for s in spans}
    needs = {key: [x["key"] for x in s["after"] if x["key"] in inside] for key, s in inside.items()}
    try:
        in_order = list(TopologicalSorter(needs).static_order())
    except CycleError:
        return
    bit = {key: 1 << n for n, key in enumerate(in_order)}
    behind: dict[str, int] = {}
    for key in in_order:
        implied = reduce(or_, (behind[k] for k in needs[key]), 0)
        behind[key] = reduce(or_, (bit[k] for k in needs[key]), implied)
        links = inside[key]["after"]
        inside[key]["after"] = [x for x in links if x["why"] != "order" or not implied & bit.get(x["key"], 0)]


def _source(span: Span, writers: list[Span], ends: list[float]) -> Span | None:
    if not span.get("start"):  # It never started, so only its own run can say what it waited for.
        return next((w for w in writers if w["trace"] == span["trace"] and w["status"] != "ok"), None)
    done = writers[: bisect_right(ends, _seconds(span["start"]))]
    return next((w for w in reversed(done) if w["status"] == "ok"), None)


def _seconds(time: str | None) -> float:
    return parse_time(time).timestamp() if time else float("inf")


SPAN_FIELDS = (
    "id", "parent", "name", "step", "kind", "tool", "worker", "status", "status_reason", "warned", "cut",
    "by_hand", "queued_at", "start", "end", "reads", "writes", "checks", "rows", "bytes", "failures", "after",
    "log", "attributes", "seen_by", "derived", "folded",
)  # fmt: skip


def _fold(members: list[Span]) -> list[Span]:
    """Show a step's many quick queries as one. A service can send a hundred of them before its real work."""
    parents = {s["parent"] for s in members}
    alike = defaultdict(list)
    for span in members:
        tells = any(span.get(k) for k in ("reads", "writes", "checks", "rows", "after", "warned"))
        if span["kind"] not in SMALL or span["status"] != "ok" or span["key"] in parents or tells:
            continue
        if span.get("start") and _seconds(span.get("end")) - _seconds(span["start"]) < QUICK:
            alike[span["parent"], span["kind"], span["tool"]].append(span)
    gone = set()
    for (_, kind, _), group in alike.items():
        if len(group) < 2:
            continue
        gone |= {s["key"] for s in group[1:]}
        group[0] |= {
            "name": f"{len(group)} quick {SMALL[kind]}",
            "step": f"{group[0]['step'].rpartition('/')[0]}/{SMALL[kind]}",
            "start": min(s["start"] for s in group),
            "end": max(s["end"] for s in group),
            "folded": len(group),
            "attributes": None,
        }
    return [s for s in members if s["key"] not in gone]


def _trace(root: Span, members: list[Span]) -> dict[str, Any]:
    members = _fold(members)
    ids = {s["key"]: s["id"] for s in members}
    spans = [
        {k: v for k in SPAN_FIELDS if (v := s.get(k)) not in (None, [], {})}
        | ({"parent": ids[s["parent"]]} if s["parent"] else {})
        for s in members
    ]
    summary = {k: root[k] for k in ("data_from", "data_to", "trigger") if root.get(k)}
    if started_by := next(
        (x["trace"] for x in root["after"] if x["why"] == "trigger" and "trace" in x), None
    ):
        summary["trigger"] = {**summary["trigger"], "trace": started_by}
    return summarise({"id": root["trace"], **summary}, spans)


def summarise(about: dict[str, Any], spans: list[Span]) -> dict[str, Any]:
    """The short form of a trace, from the spans its reader may see."""
    root, tables = spans[0], {}
    for span in spans:
        for at in span.get("writes", []):
            times = {k: span[k] for k in ("start", "end", "rows") if k in span}
            tables[at] = {"node": at, "span": span["id"], "status": span["status"], **times}
    tested = {
        (span["name"], at): span
        for span in spans
        for at in span.get("checks", [])
        if at in tables and span["status"] in ("ok", "failed")
    }
    for (_, at), span in tested.items():  # A later try may have passed the test, or built the table again.
        if span["status"] == "failed" and _seconds(span.get("end")) >= _seconds(tables[at].get("start")):
            tables[at]["status"] = "failed"
    tasks = {s["id"]: s for s in spans if s.get("parent") == root["id"] and s["kind"] in ("task", "wait")}
    tries = [
        s | {"name": tasks[at]["name"]}
        for s in spans
        if s["kind"] == "attempt" and (at := s.get("parent")) in tasks
    ]
    retried = {s["parent"] for s in tries}
    steps = [s for at, s in tasks.items() if at not in retried] + tries
    summary = {
        **about,
        **{k: root[k] for k in ("name", "status", "status_reason", "queued_at", "start", "end") if k in root},
        "spans": len(spans),
        "failed": sum(s["status"] == "failed" for s in spans),
        "steps": [{k: s[k] for k in ("name", "kind", "status", "start", "end") if k in s} for s in steps],
        "tables": list(tables.values()),
    }
    if own := root.get("attributes", {}).get("airflow.dag_run.run_id"):
        summary["run_id"] = own
    return {"summary": summary, "spans": spans}
