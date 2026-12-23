"""Put right what a tool with a clock that is ahead says about time.

A result dated tomorrow would be the last word on its table until tomorrow, and hide every failure till then.
`live` sees a run within seconds, so it knows how far that clock is ahead, and remembers it. One `collect`
can't tell what came first. There a failure told by a right clock stays the last word. Airflow answers with
the time on its clock, so its records are put right as they are fetched.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .files import load
from .graph import parse_time, spell
from .openlineage import Job
from .output import replace

LEAST = timedelta(minutes=1)  # Less does no harm, and reading takes a moment too.
# Runs that are ahead by about as much went by one clock, so they keep their order.
ALIKE, ALIKE_WATCHED = timedelta(days=1), timedelta(minutes=5)
WATCHED = timedelta(minutes=2)  # What is new since the last look has just happened.
SAID_FOR = timedelta(days=1)
MOST = 5000
TIMES = {
    "generated_at", "invocation_started_at", "started_at", "completed_at", "start", "end", "queued_at",
    "scheduled_when", "queued_when", "start_date", "end_date", "timestamp",
    "run_after", "next_dagrun_run_after",
}  # fmt: skip
WENT = {"success": True, "pass": True, "error": False, "fail": False, "COMPLETE": True, "FAIL": False}


@dataclass
class Told:
    """All that a tool says about one run."""

    tool: str
    key: str
    last: datetime
    went: dict[str, bool]  # By table or test.
    move: Callable[[timedelta], None]


@dataclass
class Clocks:
    path: Path | None = None  # Where to remember.
    known: dict[str, float] = field(default_factory=dict)  # Seconds by run.
    looked: datetime | None = None
    ahead: dict[str, timedelta] = field(default_factory=dict)  # By tool, for what it said lately.

    used: list[timedelta] = field(default_factory=list)  # In this look.

    def __post_init__(self) -> None:
        kept = load(self.path) if self.path else {}
        self.known = kept.get("ahead", {})

    def right(self, told: Iterable[Told], now: datetime) -> None:
        runs: dict[str, list[Told]] = {}
        for one in told:
            runs.setdefault(f"{one.tool} {one.key}", []).append(one)
        ends = {key: max(t.last for t in some) for key, some in runs.items()}
        by = {key: timedelta(seconds=self.known.get(key, 0)) for key in runs}
        new = {key: end - by[key] - now for key, end in ends.items() if end - by[key] - now > LEAST}
        watched = self.looked and now - self.looked < WATCHED
        failed = {} if watched else _failures(t for k, some in runs.items() if k not in new for t in some)
        for key in new:
            hides = [failed[at] for t in runs[key] for at, well in t.went.items() if well and at in failed]
            by[key] += max([new[key], *(ends[key] - by[key] - at + LEAST for at in hides)])
        self.used += [b for b in by.values() if b]
        for key in new:
            alike = ALIKE_WATCHED if watched else ALIKE
            by[key] = max(b for b in self.used if abs(b - by[key]) < alike)
            self.known.pop(key, None)
            self.known[key] = by[key].total_seconds()
        for key, some in runs.items():
            if by[key]:
                for one in some:
                    one.move(by[key])
                    if now - one.last + by[key] < SAID_FOR:
                        self.ahead[one.tool] = max(by[key], self.ahead.get(one.tool, by[key]))

    def look(self) -> None:
        self.ahead, self.used = {}, []

    def done(self, now: datetime) -> None:
        self.looked = now
        self.known = dict(list(self.known.items())[-MOST:])
        if self.path and self.known != load(self.path).get("ahead", {}):
            replace(self.path, json.dumps({"ahead": self.known}))

    def problem(self, tool: str) -> str | None:
        return off(self.ahead[tool]) if tool in self.ahead else None


def off(by: timedelta) -> str | None:
    if abs(by) <= LEAST:
        return None
    return f"Its clock is {spell(abs(by).total_seconds())} {'ahead' if by > timedelta() else 'behind'}"


def _failures(told: Iterable[Told]) -> dict[str, datetime]:
    """What failed the last time, and when."""
    last: dict[str, tuple[datetime, bool]] = {}
    for one in told:
        for at, well in one.went.items():
            last[at] = max(last.get(at, (one.last, well)), (one.last, well))
    return {at: when for at, (when, well) in last.items() if not well}


def of_dbt(docs: list[dict[str, Any]]) -> list[Told]:
    def told(doc: dict[str, Any]) -> Told:
        def move(by: timedelta) -> None:
            doc.update(moved(doc, by))

        about = doc["metadata"]
        went = {r["unique_id"]: WENT[r["status"]] for r in doc["results"] if r["status"] in WENT}
        last = parse_time(about["generated_at"])
        return Told("dbt", doc.get("within") or f"dbt:{about['invocation_id']}", last, went, move)

    return [told(doc) for doc in docs]


def of_jobs(jobs: list[Job], key_of: Callable[[Job], str | None]) -> list[Told]:
    keys = {job.run_id: key_of(job) or job.run_id for job in jobs}

    def told(job: Job) -> Told:
        def move(by: timedelta) -> None:
            job.start, job.end = _earlier(job.start, by), _earlier(job.end, by)
            job.facets = moved(job.facets, by)

        parent = job.facets.get("parent") or {}
        above = ((parent.get("root") or parent).get("run") or {}).get("runId")
        key = keys.get(above, above) if above else keys[job.run_id]
        went = dict.fromkeys(job.outputs, WENT[job.state]) if job.state in WENT else {}
        return Told(job.source, _run(key), parse_time(job.end or job.start), went, move)

    return [told(job) for job in jobs if job.start or job.end]


def of_spans(spans: dict[str, dict[str, Any]]) -> list[Told]:
    def told(span: dict[str, Any]) -> Told:
        def move(by: timedelta) -> None:
            span.update({k: _earlier(span.get(k), by) for k in ("start", "end", "queued_at") if span.get(k)})

        top, seen = span, set()
        while (above := top.get("parent")) in spans and above not in seen:
            seen.add(above)
            top = spans[above]
        last = parse_time(span.get("end") or span["start"])
        return Told(span["seen_by"][0], _run(top.get("parent") or top["key"]), last, {}, move)

    return [told(span) for span in spans.values() if span.get("start") or span.get("end")]


def _run(key: str) -> str:
    """A task of Airflow by its run."""
    return "/".join(key.split("/")[:2]) if key.startswith("airflow:") else key


def _earlier(time: str | None, by: timedelta) -> str | None:
    if not time:
        return time
    return (parse_time(time) - by).astimezone(UTC).isoformat().replace("+00:00", "Z")


def moved(told: Any, by: timedelta) -> Any:
    if not by:
        return told
    if isinstance(told, dict):
        return {
            k: _earlier(v, by) if k in TIMES and isinstance(v, str) else moved(v, by) for k, v in told.items()
        }
    return [moved(v, by) for v in told] if isinstance(told, list) else told
