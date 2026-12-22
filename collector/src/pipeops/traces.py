"""Join what every source reported about runs into one tree per run, and connect the trees.

A reader returns spans under a `key` that names the same piece of work in every tool, with the key of its
parent. Spans with the same key become one. `traces.schema.json` describes the result.
"""

import ast
import hashlib
import json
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
    "upstream_failed": "blocked", "skipped": "skipped", None: "running",
}  # fmt: skip
STARTED_BY = {"scheduled": "schedule", "asset_triggered": "data", "backfill": "backfill"}
DBT_NODES = ("model.", "seed.", "snapshot.", "test.")
TESTS = "+tests"


def collect(jobs: list[Job], target: Path, run_files: list[Path], known: set[str]) -> list[dict[str, Any]]:
    """Every run in the files given, newest first. `known` are the nodes of the graph."""
    observed, built = from_openlineage(jobs), from_dbt(target, run_files)
    for key in [k for k in observed if k.endswith(TESTS) and k.split("/")[0] in built]:
        del observed[key]  # dbt's own file lists every test.
    spans = merge(observed, built)
    for span in spans.values():
        for side in ("reads", "writes", "checks"):
            span[side] = [at for at in span.get(side, []) if at in known]
    traces = _trees(spans)
    _link_by_data(spans)
    return [_trace(root, members) for root, members in traces]


def from_openlineage(jobs: list[Job]) -> Spans:
    keys = {job.run_id: _airflow_key(job) or _dbt_key(job) or job.run_id for job in jobs}
    spans: Spans = {}
    for job in jobs:
        facets = job.facets
        about = facets.get("airflow") or facets.get("airflowDagRun") or {}
        task, run = about.get("task") or {}, about.get("dagRun") or {}
        kind = (facets.get("jobType") or {}).get("jobType", "job").lower()
        parent = ((facets.get("parent") or {}).get("run") or {}).get("runId")
        key = keys[job.run_id]
        name = (facets.get("dbt_node") or {}).get("unique_id") or job.name
        name = name.split(".")[2] if name.startswith(DBT_NODES) else name
        span = spans[key] = {
            "key": key,
            "id": job.run_id.replace("-", "")[-16:],
            "trace": job.run_id.replace("-", ""),
            "parent": keys.get(parent, parent),
            "name": task.get("task_id") or name,
            "kind": {"dag": "pipeline", "job": "command"}.get(kind, kind),
            "tool": (job.integration or "").lower() or None,
            "status": STATUS.get(job.state, "unknown"),
            "status_reason": job.error,
            "start": job.start or None,
            "end": job.end,
            "reads": sorted(job.inputs),
            "writes": sorted(job.outputs),
            "rows": job.rows,
            "seen_by": ["openlineage"],
        }  # fmt: skip
        if key.endswith(TESTS):
            span |= {"name": f"tests on {name}", "checks": span["reads"]}
        if "Sensor" in (task.get("operator_class") or ""):
            span["kind"] = "wait"
        if url := (about.get("taskInstance") or {}).get("log_url"):
            span["log"] = {"url": url}
        if kind == "dag":
            span |= {
                "queued_at": run.get("run_after"),
                "data_from": run.get("data_interval_start"),
                "data_to": run.get("data_interval_end"),
                "trigger": {"kind": STARTED_BY.get(run.get("run_type"), run.get("run_type") or "unknown")},
            }
            # Airflow says nothing about a task that never ran, except here.
            for other, state in (facets.get("airflowState") or {}).get("tasksState", {}).items():
                if state in ("upstream_failed", "skipped"):
                    at = f"airflow:{run['dag_id']}/{run['run_id']}/{other}"
                    spans[at] = {
                        "key": at, "id": _short_id(at), "parent": key, "name": other, "kind": "task",
                        "tool": "airflow", "status": STATUS[state], "seen_by": ["openlineage"],
                    }  # fmt: skip
        elif task:
            within = key.rsplit("/", 1)[0]
            span["waits_for"] = [f"{within}/{t}" for t in _names(task.get("upstream_task_ids"))]
            span["releases"] = [f"{within}/{t}" for t in _names(task.get("downstream_task_ids"))]
    return _gather_attempts(spans, jobs, keys)


def _airflow_key(job: Job) -> str | None:
    about = job.facets.get("airflow") or job.facets.get("airflowDagRun")
    if not about:
        return None
    key = f"airflow:{about['dagRun']['dag_id']}/{about['dagRun']['run_id']}"
    if "task" not in about:
        return key
    index = about["taskInstance"].get("map_index")
    mapped = f"[{index}]" if index not in (None, -1) else ""
    return f"{key}/{about['task']['task_id']}{mapped}"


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


def _gather_attempts(spans: Spans, jobs: list[Job], keys: dict[str, str]) -> Spans:
    """A task tried more than once gets a span of its own, with one span per attempt inside it."""
    tries = defaultdict(list)
    for job in jobs:
        number = ((job.facets.get("airflow") or {}).get("taskInstance") or {}).get("try_number")
        if number:
            tries[keys[job.run_id]].append((number, job))
    for key, attempts in tries.items():
        if len({number for number, _ in attempts}) < 2:
            continue
        attempts.sort(key=lambda a: a[0])
        last = spans[key]
        before = None
        for number, job in attempts:
            at = f"{key}#{number}"
            spans[at] = {
                **last,
                "key": at,
                "id": job.run_id.replace("-", "")[-16:],
                "parent": key,
                "name": f"try {number}",
                "kind": "attempt",
                "status": STATUS.get(job.state, "unknown"),
                "status_reason": job.error,
                "start": job.start or None,
                "end": job.end,
                "waits_for": [],
                "releases": [],
                "after": [{"key": before, "why": "retry"}] if before else [],
            }
            if url := job.facets["airflow"]["taskInstance"].get("log_url"):
                spans[at]["log"] = {"url": url}
            before = at
            for child in jobs:
                if ((child.facets.get("parent") or {}).get("run") or {}).get("runId") == job.run_id:
                    spans[keys[child.run_id]]["parent"] = at
        last |= {
            "id": _short_id(key),
            "status": spans[before]["status"],
            "status_reason": spans[before]["status_reason"],
            "start": spans[f"{key}#{attempts[0][0]}"]["start"],
            "end": spans[before]["end"],
            "reads": [], "writes": [], "rows": None,
        }  # fmt: skip
        last.pop("log", None)
    return spans


def from_dbt(target: Path, run_files: list[Path]) -> Spans:
    manifest = json.loads((target / "manifest.json").read_text())
    items = {**manifest["nodes"], **manifest["sources"]}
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
            item = items.get(unique) or {}
            spans[f"{command}/{unique}"] = _dbt_span(command, result, item, items, needs.get(unique, []))
            spans[f"{command}/{unique}"]["after"] = [
                {"key": f"{command}/{test}", "why": "order"} for test in gates.get(unique, [])
            ]
        starts = [s["start"] for k, s in spans.items() if k.startswith(command + "/") and s["start"]]
        states = {s["status"] for k, s in spans.items() if k.startswith(command + "/")}
        spans[command] = {
            "key": command,
            "id": _short_id(command),
            "trace": about["invocation_id"].replace("-", ""),
            "parent": None,
            "name": f"dbt {(doc.get('args') or {}).get('which', 'run')}",
            "kind": "command",
            "tool": "dbt",
            "status": "failed" if "failed" in states else "ok",
            "start": about.get("invocation_started_at") or min(starts, default=None),
            "end": about["generated_at"],
            "seen_by": ["dbt"],
        }
    return spans


def _dbt_span(command: str, result: dict, item: dict, items: dict, parents: list[str]) -> Span:
    unique = result["unique_id"]
    kind, test = unique.split(".")[0], unique.startswith("test.")
    timing = [t for t in result["timing"] if t.get("started_at")]
    rows = (result.get("adapter_response") or {}).get("rows_affected")
    status = "blocked" if result["status"] == "skipped" else STATUS.get(result["status"], "unknown")
    about = items.get(dbt.tested(item)) if test and item else None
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
            kept = {k: known[k] for k in ("id", "trace", "parent") if known.get(k)}
            seen = known["seen_by"] + [s for s in span["seen_by"] if s not in known["seen_by"]]
            out[key] = (
                known | {k: v for k, v in span.items() if v not in (None, [])} | kept | {"seen_by": seen}
            )
    return out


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
            for child in below:
                child["step"] = f"{span['step']}/{child['name']}"
            members += below
            if not span.get("start") and span["status"] not in ("blocked", "skipped"):
                span["start"] = min((s["start"] for s in below if s.get("start")), default=None)
            if span["status"] in (
                "blocked",
                "skipped",
            ):  # dbt-ol gives a skipped test the time of its report.
                span["start"] = span["end"] = None
            if root.get("end") and span["status"] == "running":
                span["status"] = "unknown"
        traces.append((root, members))
    return sorted(traces, key=lambda t: t[0].get("start") or "", reverse=True)


def _link_by_data(spans: Spans) -> None:
    """Point each span at what it waited for: what its tool says, then whoever last wrote what it reads."""
    for span in spans.values():
        links = span.setdefault("after", [])
        links += [{"key": k, "why": "order"} for k in span.get("waits_for", [])]
        for key in span.get("releases", []):
            if key in spans and "waits_for" not in spans[key]:  # A task that never ran cannot say it itself.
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
    "log", "attributes", "seen_by",
)  # fmt: skip


def _trace(root: Span, members: list[Span]) -> dict[str, Any]:
    ids = {s["key"]: s["id"] for s in members}
    spans = [
        {k: v for k in SPAN_FIELDS if (v := s.get(k)) not in (None, [], {})}
        | ({"parent": ids[s["parent"]]} if s["parent"] else {})
        for s in members
    ]
    summary = {k: root[k] for k in ("data_from", "data_to", "trigger") if root.get(k)}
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
