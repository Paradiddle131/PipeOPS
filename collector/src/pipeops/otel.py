"""Read OpenTelemetry spans, as the OpenTelemetry collector's file exporter writes them: OTLP as JSON lines.

Airflow (`[traces] otel_on`), dbt and any instrumented service report their own work. Only traces with a
pipeline or a dbt command in them are kept: a service that answers a health check has traces too.
"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import keys, sql
from .files import documents
from .graph import table_address

Span = dict[str, Any]
Spans = dict[str, Span]  # by key

INTERNAL = "airflow.sdk."  # How Airflow runs a task, step by step.
DBT_INTERNAL = ("hooks.", "metadata.", "on-run-")
STATES = {
    "success": "ok", "pass": "ok", "warn": "ok", "failed": "failed", "fail": "failed", "error": "failed",
    "up_for_retry": "failed", "running": "running", "deferred": "running", "upstream_failed": "blocked",
    "skipped": "skipped", "removed": "skipped", "queued": "queued", "scheduled": "queued",
    "restarting": "queued", "up_for_reschedule": "queued", "reused": "skipped",
}  # fmt: skip
STARTED_BY = {"scheduled": "schedule", "asset_triggered": "data", "backfill": "backfill"}
TABLES = ("model", "seed", "snapshot")
KEPT = ("http.status_code", "http.response.status_code", "source", "entity", "pages")
ROWS = ("rows_affected", "db.response.returned_rows", "rows")
SHORT_SQL = 300
# OTLP asks for numbers, and some exporters write the names.
SERVER, CLIENT, FAILED = (2, "SPAN_KIND_SERVER"), (3, "SPAN_KIND_CLIENT"), (2, "STATUS_CODE_ERROR")


@dataclass
class Raw:
    trace: str
    id: str | None
    above_id: str | None
    name: str
    side: int | str
    start: int
    end: int
    failed: bool
    reason: str | None
    scope: str
    about: dict[str, Any]
    resource: dict[str, Any]
    links: list[tuple[str, str]]
    key: str = ""
    left_out: bool = False
    above: "Raw | None" = None
    below: list["Raw"] = field(default_factory=list)

    @property
    def is_airflow(self) -> bool:
        return "airflow.dag_id" in self.about


def collect(files: list[Path]) -> Spans:
    told = {(span.trace, span.id, span.start): span for span in _read(files)}
    raw, traces = defaultdict(list), defaultdict(list)
    for span in sorted(told.values(), key=lambda s: (s.start, s.end, s.id)):
        span.key = _key(span)
        traces[span.trace].append(span)
        raw[span.trace, span.id].append(span)
    for same in raw.values():  # Airflow gives every try of a task the same id. Only the last one keeps it.
        for span in same[:-1]:
            span.id = None
    for span in (s for members in traces.values() for s in members):
        if span.above_id and (same := raw.get((span.trace, span.above_id))):
            above = next((s for s in reversed(same) if s.start <= span.start), same[0])
            span.above = above
            above.below.append(span)
    spans: Spans = {}
    for members in traces.values():
        commands = [s for s in members if s.name == "dbt.invocation"]
        run = next((_run(s) for s in members if s.is_airflow), None)
        if not commands and not run:
            continue
        for span in members:
            span.left_out = _is_detail(span)
        for command in commands:
            _name_dbt(command, spans)
        for span in members:
            if not span.left_out:
                about = _describe(span) | {"key": span.key, "parent": _parent(span, run)}
                spans[span.key] = _together(spans[span.key], about) if span.key in spans else about
        if run and run not in spans:  # Airflow sends a run's own span only when the run has ended.
            first = next(s for s in members if s.is_airflow)
            spans[run] = _never_sent(first, run, "airflow.dag_id", "pipeline")
        for span in members:
            if _is_deferral(span) and (task := spans[span.key]["parent"]) not in spans:
                spans[task] = _never_sent(span, task, "airflow.task_id", "task") | {"parent": run}
            if span.links and span.key in spans:
                before = [raw[at][-1].key for at in span.links if at in raw]
                spans[span.key]["after"] = [{"key": key, "why": "order"} for key in before]
            if span.left_out and span.failed and span.reason and (above := spans.get(_parent(span, run))):
                above["status_reason"] = above.get("status_reason") or _first_line(span.reason)
    _tidy(spans)
    return spans


def _read(files: list[Path]) -> Iterator[Raw]:
    for document in documents(files):
        for resource in document.get("resourceSpans", []):
            about = _attributes(resource.get("resource", {}))
            for scope in resource.get("scopeSpans", []):
                for s in scope.get("spans", []):
                    failure = next((e for e in s.get("events", []) if e["name"] == "exception"), {})
                    status = s.get("status", {})
                    yield Raw(
                        trace=s["traceId"], id=s["spanId"], above_id=s.get("parentSpanId") or None,
                        name=s["name"], side=s.get("kind", 0),
                        start=int(s["startTimeUnixNano"]), end=int(s["endTimeUnixNano"]),
                        failed=status.get("code") in FAILED,
                        reason=_attributes(failure).get("exception.message") or status.get("message"),
                        scope=scope.get("scope", {}).get("name", ""),
                        about=_attributes(s), resource=about,
                        links=[(link["traceId"], link["spanId"]) for link in s.get("links", [])],
                    )  # fmt: skip


def _attributes(holder: dict[str, Any]) -> dict[str, Any]:
    found = {}
    for item in holder.get("attributes", []):
        kind, value = next(iter(item.get("value", {}).items()), (None, None))
        found[item["key"]] = int(value) if kind == "intValue" else value
    return found


def _run(span: Raw) -> str:
    return keys.airflow_run(span.about["airflow.dag_id"], span.about["airflow.dag_run.run_id"])


def _task(span: Raw) -> str:
    copy, attempt = (int(span.about[f"airflow.task_instance.{k}"]) for k in ("map_index", "try_number"))
    return keys.airflow_task(_run(span), span.about["airflow.task_id"], copy, attempt)


def _is_deferral(span: Raw) -> bool:
    return span.is_airflow and span.name.startswith("trigger.")


def _key(span: Raw) -> str:
    """Its name in every tool, or its own when only OpenTelemetry knows it."""
    if span.is_airflow and not _is_deferral(span):
        return _run(span) if span.name.startswith("dag_run.") else _task(span)
    if span.name == "dbt.invocation":
        return keys.dbt(span.about["invocation_id"])
    return f"otel:{span.trace}/{span.id}"


def _is_detail(span: Raw) -> bool:
    if span.scope.startswith("dbt."):
        return span.name.startswith(DBT_INTERNAL)
    if span.scope.startswith(INTERNAL):
        return not span.is_airflow
    # Both ends of one call report it, and the far end knows more. Keep both when they disagree.
    far = span.below[0] if len(span.below) == 1 else None
    return span.side in CLIENT and far is not None and far.side in SERVER and far.failed == span.failed


def _name_dbt(command: Raw, spans: Spans) -> None:
    """Name the nodes a command built, and what came before the first of them."""
    invocation = command.about["invocation_id"]
    nodes = [s for s in _everything_below(command) if s.about.get("unique_id") == s.name]
    for node in nodes:
        node.key = keys.dbt(invocation, node.name)
    process = command.above
    if process and process.resource == command.resource and not process.is_airflow:
        process.left_out = True
        command.start, command.end = process.start, max(process.end, command.end)
    if nodes:
        key = keys.dbt_start(invocation)
        spans[key] = _span(command, keys.START_UP, "wait", "dbt", "ok") | {
            "key": key, "id": None, "parent": command.key, "end": _time(min(n.start for n in nodes)),
        }  # fmt: skip


def _everything_below(span: Raw) -> Iterator[Raw]:
    for child in span.below:
        yield child
        yield from _everything_below(child)


def _parent(span: Raw, run: str | None) -> str | None:
    above = span.above
    while above and (above.left_out or above.key == span.key):
        above = above.above
    if above:
        return above.key
    # Its parent was never sent: still running, killed, or somebody else's.
    if _is_deferral(span):
        return _task(span)
    return run if run != span.key and (span.above_id or span.above) else None


def _never_sent(span: Raw, key: str, name: str, kind: str) -> Span:
    """What a span tells of the run or task it belongs to."""
    return _span(span, span.about[name], kind, "airflow", "unknown") | {
        "key": key, "id": None, "parent": None, "end": None, "attributes": {}, "pod": None,
    }  # fmt: skip


def _describe(span: Raw) -> Span:
    if span.is_airflow:
        return _airflow(span)
    if span.name == "dbt.invocation":
        return _span(span, f"dbt {span.about.get('command', 'run')}", "command", "dbt")
    if span.about.get("unique_id") == span.name:
        return _dbt_node(span)
    if statement := span.about.get("db.query.text") or span.about.get("db.statement"):
        name, reads, writes = sql.describe(
            statement, span.about.get("db.namespace") or span.about.get("db.name")
        )
        text = " ".join(sql.COMMENTS.sub(" ", statement).split())
        shown = {"db.query.text": text} if name != sql.HOUSEKEEPING and len(text) <= SHORT_SQL else {}
        tool = span.about.get("db.system.name") or span.about.get("db.system")
        return _span(span, name, "query", tool) | {"reads": reads, "writes": writes, "attributes": shown}
    service, route = span.resource.get("service.name"), span.about.get("http.route")
    out = _span(span, f"{service} {route}" if route else span.name, "operation", service)
    if "process.command_args" in span.about:
        out["kind"] = "command"
    if url := span.about.get("url.full") or span.about.get("http.url"):
        out |= _call(span, urlsplit(url))
    out["rows"] = next((span.about[k] for k in ROWS if isinstance(span.about.get(k), int)), None)
    return out


def _span(span: Raw, name: str, kind: str, tool: str | None, status: str | None = None) -> Span:
    return {
        "id": span.id, "trace": span.trace, "name": name, "kind": kind, "tool": tool,
        "status": status or ("failed" if span.failed else "ok"),
        "status_reason": _first_line(span.reason) if span.failed else None,
        "start": _time(span.start), "end": _time(span.end),
        "attributes": {k: span.about[k] for k in KEPT if span.about.get(k) is not None},
        "pod": span.resource.get("k8s.pod.name"),
        "seen_by": ["otel"],
    }  # fmt: skip


def _airflow(span: Raw) -> Span:
    state = span.about.get("airflow.task_instance.state")
    status = STATES.get(state) or ("failed" if span.failed else "unknown")
    if span.name.startswith("dag_run."):
        out = _span(span, span.about["airflow.dag_id"], "pipeline", "airflow")
        started_by = span.about.get("airflow.dag_run.run_type")
        begun = span.about.get("airflow.dag_run.start_date")
        return out | {
            "queued_at": out["start"],
            "start": _iso(datetime.fromisoformat(begun)) if begun else out["start"],
            "trigger": {"kind": STARTED_BY.get(started_by, started_by or "unknown")},
        }  # fmt: skip
    if _is_deferral(span):  # The task gave its slot back and waits elsewhere.
        return _span(span, "deferred", "wait", "airflow")
    copy = span.about["airflow.task_instance.map_index"]
    name = span.about["airflow.task_id"] + (f"[{copy}]" if copy >= 0 else "")
    out = _span(span, name, "task", "airflow", status)
    if span.name.startswith("task_run."):  # From the queue to the end. The worker knows when it began.
        out |= {"queued_at": out["start"], "start": None}
    return out


def _dbt_node(span: Raw) -> Span:
    about, kind = span.about, span.name.split(".")[0]
    outcome = about.get("node_outcome") or about.get("hook_outcome")
    status = "blocked" if outcome == "skipped" else STATES.get(outcome, "unknown") if outcome else None
    out = _span(span, about.get("name") or span.name.split(".")[2], kind, "dbt", status)
    rows = about.get("rows_affected")
    if kind in TABLES and about.get("identifier"):
        out["writes"] = [table_address(about["database"], about["schema"], about["identifier"])]
        out["rows"] = rows if isinstance(rows, int) and rows > 0 else None
    return out


def _call(span: Raw, url: Any) -> Span:
    """A request to something that has no spans of its own, such as object storage."""
    method = span.about.get("http.request.method") or span.about.get("http.method") or "call"
    sent, got = (span.about.get(f"http.{way}.body.size") for way in ("request", "response"))
    parts = url.path.split("/")
    if "b" in parts and "storage" in parts:  # Google Cloud Storage's API.
        bucket = f"gs://{parts[parts.index('b') + 1]}"
        if method in ("POST", "PUT"):
            return {"name": f"upload to {bucket}", "tool": "gcs", "bytes": sent, "writes": [bucket]}
        return {"name": f"download from {bucket}", "tool": "gcs", "bytes": got, "reads": [bucket]}
    return {"name": f"ask {url.hostname}", "bytes": sent if method in ("POST", "PUT") else got}


def _together(known: Span, more: Span) -> Span:
    """Airflow reports a task from its queue and from its worker, once for each time it had a slot."""
    out = known | {k: v for k, v in more.items() if v not in (None, [], {})}
    starts = [s["start"] for s in (known, more) if s.get("start")]
    out |= {"start": min(starts, default=None), "end": max(known["end"], more["end"])}
    if more["status"] == "unknown" or (known["kind"] == "task" and known.get("queued_at")):
        out |= {k: known[k] for k in ("id", "status")}
    if known["kind"] == "pipeline":  # A run that was cleared is still the run that links point to.
        out |= {k: known[k] for k in ("id", "trace")}
    return out


def _tidy(spans: Spans) -> None:
    """Give a service's request what its queries moved, and a test its only query."""
    below = defaultdict(list)
    for span in spans.values():
        below[span["parent"]].append(span)
    for key, children in below.items():
        above, queries = spans.get(key), [s for s in children if s["kind"] == "query"]
        if above and above["kind"] == "operation":
            _sum_up(above, children, queries)
        if above and above["tool"] == "dbt":
            for query in queries:
                query["writes"] = []  # The model says it.
            if above["kind"] == "test" and len(children) == 1 and queries:
                above["attributes"] |= queries[0]["attributes"]
                del spans[queries[0]["key"]]


def _sum_up(request: Span, children: list[Span], queries: list[Span]) -> None:
    if written := sorted({at for q in queries for at in q["writes"]}):
        request |= {"kind": "load", "writes": written}
        for query in queries:
            query["writes"] = []
    for way in ("upload", "download"):
        moved = sum(s.get("bytes") or 0 for s in children if s["name"].startswith(way))
        if moved:
            request["bytes"] = moved
            break


def _first_line(text: str | None) -> str | None:
    lines = (text or "").strip().splitlines()
    return lines[0][:500] if lines else None


def _time(nanoseconds: int) -> str:
    return _iso(datetime.fromtimestamp(nanoseconds / 1e9, UTC))


def _iso(time: datetime) -> str:
    return time.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
