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
from pathlib import Path
from typing import Any

from . import dbt
from .graph import parse_time
from .openlineage import Job

Span = dict[str, Any]
Spans = dict[str, Span]  # by key

STATUS = {
    "COMPLETE": "ok", "success": "ok", "pass": "ok", "warn": "ok",
    "FAIL": "failed", "ABORT": "failed", "error": "failed", "fail": "failed", "failed": "failed",
    "BLOCKED": "blocked", "SKIPPED": "skipped", "QUEUED": "queued", None: "running",
}  # fmt: skip
STARTED_BY = {"scheduled": "schedule", "asset_triggered": "data", "backfill": "backfill"}
DBT_NODES = ("model.", "seed.", "snapshot.", "test.")
TESTS = "+tests"
START_UP = "dbt starts up"
ATTEMPT = "#"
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
    spans = _gather_attempts(merge(*reported, observed, built))
    _adopt(spans)
    for span in spans.values():
        for side in ("reads", "writes", "checks"):
            span[side] = [at for at in span.get(side, []) if at in known]
    traces = _trees(spans)
    _link(spans)
    return [_trace(root, members) for root, members in traces]


def from_jobs(jobs: list[Job]) -> Spans:
    """What OpenLineage and Airflow's own records say. Both know a task by its run, its name and its try."""
    keys = {job.run_id: _airflow_key(job) or _dbt_key(job) or job.run_id for job in jobs}
    by_source: dict[str, Spans] = defaultdict(dict)
    for job in jobs:
        key = keys[job.run_id]
        span = _job_span(job, key, keys)
        if span["kind"] == "query" and span["status"] == "ok" and not (job.inputs or job.outputs):
            continue  # Airflow reports a query it could not read as an empty one.
        by_source[job.source][key] = span
    return merge(*by_source.values())


def _job_span(job: Job, key: str, keys: dict[str, str]) -> Span:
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
        "parent": keys.get(parent, parent),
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
        "log": {"url": instance["log_url"]} if instance.get("log_url") else None,
        "attributes": {"airflow.pool": instance["pool"]} if instance.get("pool") else None,
        "seen_by": [job.source],
    }
    if key.endswith(TESTS):
        span |= {"name": f"tests on {name}", "checks": span["reads"]}
    if "Sensor" in (task.get("operator_class") or ""):
        span["kind"] = "wait"
    if kind == "dag":
        started_by = STARTED_BY.get(run.get("run_type"), run.get("run_type") or "unknown")
        span |= {
            "queued_at": run.get("queued_at") or run.get("run_after"),
            "data_from": run.get("data_interval_start"),
            "data_to": run.get("data_interval_end"),
            "trigger": {"kind": started_by},
            "started_by": [
                f"airflow:{e['source_dag_id']}/{e['source_run_id']}/{e['source_task_id']}"
                for e in run.get("asset_events", [])
                if e.get("source_dag_id")
            ],
        }
    elif task:
        within = key[: key.index("/", key.index("/") + 1)]
        for field in ("upstream", "downstream"):
            if (names := task.get(f"{field}_task_ids")) is not None:
                span[field] = [f"{within}/{t}" for t in _names(names)]
    return span


def _airflow_facet(job: Job) -> dict[str, Any]:
    """The start of a pipeline also has a facet called airflow, which describes its tasks and not the run."""
    found = (job.facets.get(name) or {} for name in ("airflowDagRun", "airflow"))
    return next((f for f in found if "dagRun" in f), {})


def _airflow_key(job: Job) -> str | None:
    about = _airflow_facet(job)
    if not about:
        return None
    run = about["dagRun"]
    key = f"airflow:{run['dag_id']}/{run['run_id'].replace('/', '%2F')}"
    if "task" not in about:
        return key
    instance = about.get("taskInstance") or {}
    index = instance.get("map_index")
    mapped = f"[{index}]" if index is not None and index >= 0 else ""
    attempt = f"{ATTEMPT}{instance['try_number']}" if instance.get("try_number") else ""
    return f"{key}/{about['task']['task_id']}{mapped}{attempt}"


def _dbt_key(job: Job) -> str | None:
    invocation = (job.facets.get("dbt_run") or {}).get("invocation_id")
    if not invocation:
        return None
    node = (job.facets.get("dbt_node") or {}).get("unique_id")
    if _bundles_tests(job):
        node += TESTS
    return f"dbt:{invocation}/{node}" if node else f"dbt:{invocation}"


def _bundles_tests(job: Job) -> bool:
    """dbt-ol reports all tests on a table as one run, which carries the table's own id."""
    node = (job.facets.get("dbt_node") or {}).get("unique_id") or ""
    return (job.facets.get("jobType") or {}).get("jobType") == "TEST" and not node.startswith("test.")


def _names(written: str | list[str] | None) -> list[str]:
    """Airflow sends its lists as text: "['extract', 'load']"."""
    return ast.literal_eval(written) if isinstance(written, str) else written or []


def _short_id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _gather_attempts(spans: Spans) -> Spans:
    """A task tried once is one span. One tried more often gets a span of its own, with its tries inside."""
    tries = defaultdict(list)
    for key, span in spans.items():
        task, _, number = key.partition(ATTEMPT)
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
            **{k: v for k, v in last.items() if k not in ("log", "reads", "writes", "rows", "trace")},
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
    for file in run_files:
        doc = json.loads(file.read_text())
        about = doc["metadata"]
        command = f"dbt:{about['invocation_id']}"
        ran = {r["unique_id"] for r in doc["results"]}
        gates = _test_gates(ran, needs) if (doc.get("args") or {}).get("which") == "build" else {}
        for result in doc["results"]:
            unique = result["unique_id"]
            if result["status"] == "no-op":  # dbt lists dashboards too, though it does nothing for them.
                continue
            item = items.get(unique) or {}
            spans[f"{command}/{unique}"] = _dbt_span(command, result, item, items, needs.get(unique, []))
            spans[f"{command}/{unique}"]["after"] = [
                {"key": f"{command}/{test}", "why": "order"} for test in gates.get(unique, [])
            ]
        inside = [s for s in spans.values() if s["parent"] == command]
        start = about.get("invocation_started_at")
        first = min((s["start"] for s in inside if s["start"]), default=None)
        spans[command] = {
            "key": command,
            "id": _short_id(command),
            "trace": about["invocation_id"].replace("-", ""),
            "parent": None,
            "name": f"dbt {(doc.get('args') or {}).get('which', 'run')}",
            "kind": "command",
            "tool": "dbt",
            "status": "failed" if any(s["status"] == "failed" for s in inside) else "ok",
            "start": start or first,
            "end": about["generated_at"],
            "seen_by": ["dbt"],
        }
        if start and first:  # Reading the project can take longer than building the tables.
            key = f"{command}/{START_UP}"
            spans[key] = {
                "key": key, "id": _short_id(key), "parent": command, "name": START_UP, "kind": "wait",
                "tool": "dbt", "status": "ok", "start": start, "end": first, "seen_by": ["dbt"],
            }  # fmt: skip
    return spans


def _dbt_span(command: str, result: dict, item: dict, items: dict, parents: list[str]) -> Span:
    unique = result["unique_id"]
    kind, test = unique.split(".")[0], unique.startswith("test.")
    timing = [t for t in result["timing"] if t.get("started_at")]
    rows = (result.get("adapter_response") or {}).get("rows_affected")
    status = "blocked" if result["status"] == "skipped" else STATUS.get(result["status"], "unknown")
    about = items.get(dbt.tested(item)) if test and item else None
    code = result.get("compiled_code")
    return {
        "key": f"{command}/{unique}",
        "id": _short_id(f"{command}/{unique}"),
        "parent": command,
        "name": item.get("name") or unique.split(".")[2],
        "kind": kind,
        "tool": "dbt",
        "worker": (result.get("thread_id") or "").split(" ")[0] or None,
        "status": status,
        "status_reason": result.get("message") if status == "failed" or result["status"] == "warn" else None,
        "warned": True if result["status"] == "warn" else None,
        "start": timing[0]["started_at"] if timing else None,
        "end": next((t["completed_at"] for t in reversed(timing) if t.get("completed_at")), None),
        "reads": [dbt.address(items[p]) for p in parents],
        "writes": [dbt.address(item)] if item and not test else [],
        "checks": [dbt.address(about)] if about else [],
        "rows": rows if not test and isinstance(rows, int) and rows > 0 else None,
        "failures": result.get("failures") if test else None,
        "attributes": {"dbt.code": hashlib.sha256(code.encode()).hexdigest()[:12]} if code else None,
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
            if span["status"] in ("running", "unknown") and known["status"] != span["status"]:
                span = {**span, "status": known["status"]}  # Reported before the other saw it end.
            kept = {k: known[k] for k in ("id", "trace", "parent") if known.get(k)}
            seen = known["seen_by"] + [s for s in span["seen_by"] if s not in known["seen_by"]]
            out[key] = (
                known | {k: v for k, v in span.items() if v not in (None, [])} | kept | {"seen_by": seen}
            )
    return out


def _adopt(spans: Spans) -> None:
    """Put a dbt command nobody claims under the task that ran at that time and fills the same tables."""
    built = defaultdict(set)
    for span in spans.values():
        if span["tool"] == "dbt" and span.get("parent"):
            built[span["parent"]].update(span.get("writes", []))
    tasks = [s for s in spans.values() if s["tool"] == "airflow" and s.get("writes") and s.get("start")]
    for key, tables in built.items():
        command = spans.get(key)
        if not command or command["kind"] != "command" or command.get("parent") in spans:
            continue
        start, end = _seconds(command["start"]), _seconds(command["end"])
        around = [
            t for t in tasks
            if tables & set(t["writes"]) and _seconds(t["start"]) <= start and end <= _seconds(t.get("end"))
        ]  # fmt: skip
        if len(around) == 1:  # With two runs of a pipeline at once, a guess could be wrong.
            command |= {"parent": around[0]["key"], "derived": True}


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
            if root.get("end") and span["status"] == "running":
                span["status"] = "unknown"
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

    for span in spans.values():
        links, seen = [], set()
        for link in sorted(span["after"], key=lambda x: x["why"] != "data"):
            other = spans.get(link.pop("key"))
            if other and other["key"] not in seen:
                seen.add(other["key"])
                elsewhere = {"trace": other["trace"]} if other["trace"] != span["trace"] else {}
                links.append({**elsewhere, "span": other["id"], **link})
        span["after"] = links


def _source(span: Span, writers: list[Span], ends: list[float]) -> Span | None:
    if not span.get("start"):  # It never started, so only its own run can say what it waited for.
        return next((w for w in writers if w["trace"] == span["trace"] and w["status"] != "ok"), None)
    done = writers[: bisect_right(ends, _seconds(span["start"]))]
    return next((w for w in reversed(done) if w["status"] == "ok"), None)


def _seconds(time: str | None) -> float:
    return parse_time(time).timestamp() if time else float("inf")


SPAN_FIELDS = (
    "id", "parent", "name", "step", "kind", "tool", "worker", "status", "status_reason", "warned",
    "queued_at", "start", "end", "reads", "writes", "checks", "rows", "bytes", "failures", "after",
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
    for span in spans:
        for at in span.get("checks", []):
            if at in tables and span["status"] == "failed":
                tables[at]["status"] = "failed"
    summary = {
        **about,
        **{k: root[k] for k in ("name", "status", "status_reason", "queued_at", "start", "end") if k in root},
        "spans": len(spans),
        "failed": sum(s["status"] == "failed" for s in spans),
        "tables": list(tables.values()),
    }
    return {"summary": summary, "spans": spans}
