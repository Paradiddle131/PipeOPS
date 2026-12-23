"""What to run again after a failure, a thin load, or for days that never ran: which steps, in which order,
as commands.

Nothing here runs anything. A plan is for the state of now: it leaves out what a later run already put right,
and what starts or goes on by itself.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from itertools import groupby
from shlex import quote
from statistics import mode
from typing import Any

from .analysis import STILL, Analysis, Cause, around, root
from .gaps import Rhythm, adds_up
from .graph import parse_time
from .problems import Failure, Problem
from .replay import NEARBY, NEVER, Step
from .text import WITHHELD

BY_OTHERS = ("data", "run")  # What starts such a pipeline is another one.
BY_THE_CLOCK = ("schedule", "backfill")
NOT_DONE = ("failed", "blocked", "skipped", "queued")
IN_THE_DATA = ("data", "schema")  # The table it began in has to be loaded again.
FIRST = {  # What has to be different before it can go well, by the kind of cause.
    **dict.fromkeys(("data", "schema", "permission", "code", "contract", "image"), "fix"),
    **dict.fromkeys(("unreachable", "missing"), "answer"),
}


@dataclass(eq=False)
class Redo:
    """One run of a pipeline, to be done again from some of its parts on, or for the first time."""

    pipeline: str
    period: datetime | None
    run: Step | None  # None when it never ran
    parts: set[str] = field(default_factory=set)  # to begin with. Without any, all of it
    changes: set[datetime | None] = field(default_factory=set)  # periods whose data will be other than now
    anew: bool = False  # some of its tables lack old rows, which only building them in full brings back
    refresh: bool = False  # only there because tables above it change, so any later run would do as well


class Pipelines:
    """What the parts of each pipeline write and wait for, learned from all of its runs."""

    def __init__(self, analysis: Analysis, traces: list[dict[str, Any]], problems: list[Problem]):
        self.analysis, self.nodes = analysis, analysis.graph.nodes
        self.failures: dict[Step, list[Failure]] = defaultdict(list)
        for failure in (f for p in problems for spell in p.spells for f in spell.failures):
            self.failures[failure.run].append(failure)
        self.runs: dict[str, list[Step]] = defaultdict(list)  # The latest period comes last.
        self.period: dict[Step, datetime | None] = {}
        self.writes: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self.parts: dict[str, set[str]] = defaultdict(set)
        self.next: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self.waits: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for summary in (t["summary"] for t in traces):
            run = analysis.night.roots[summary["id"]]
            self.period[run] = parse_time(summary["data_from"]) if "data_from" in summary else None
            self.runs[run.name].append(run)
        for runs in self.runs.values():
            runs.sort(key=lambda r: (self.period[r].timestamp() if self.period[r] else began(r), began(r)))
        for step in analysis.night.steps.values():
            if step.parent:
                self._learn(root(step).name, part_of(step), step)
        self._shift = cache(self._shift)  # Not on the class: it would keep every analysis for good.
        self.writers: dict[str, set[str]] = defaultdict(set)
        for pipeline, parts in self.writes.items():
            for at in (at for found in parts.values() for at in found):
                self.writers[at].add(pipeline)

    def _learn(self, pipeline: str, part: Step, step: Step) -> None:
        self.writes[pipeline][name(part)].update(at for at in step.span.get("writes", []) if at in self.nodes)
        if step is part:
            self.parts[pipeline].add(name(part))
            for other in step.before:
                self.next[pipeline][name(other)].add(name(part))
        if part.waits:
            released = {(root(o).name, name(part_of(o))) for o in step.elsewhere}
            self.waits[pipeline][name(part)] |= {(p, o) for p, o in released if p != pipeline}

    def on(self, pipeline: str, period: datetime | None) -> Step | None:
        """Its last run for a period."""
        return next((r for r in reversed(self.runs[pipeline]) if period and self.period[r] == period), None)

    def same(self, period: datetime | None, of: str, to: str) -> datetime | None:
        """What one pipeline calls the period another handles. Some date a day later."""
        if (shift := self._shift(to, of)) is None:
            shift = -(self._shift(of, to) or timedelta())
        return period and period + shift

    def _shift(self, reader: str, writer: str) -> timedelta | None:
        """From the period a run handles back to that of the run that wrote what it read."""
        found, everything = [], Redo(reader, None, None)
        read = {at for pipeline, at in self.read_by(everything) if pipeline == writer}
        wrote = [
            s for at in read for s in self.analysis.night.writers[at] if s.end and root(s).name == writer
        ]
        for run in self.runs[reader]:
            ready = max((p.end or 0 for p in run.children if p.waits), default=began(run)) + NEARBY
            last = max((s for s in wrote if s.end <= ready), key=lambda s: s.end, default=None)
            if last and self.period[run] and self.period[root(last)]:
                found.append(self.period[run] - self.period[root(last)])
        return mode(found) if found else None

    def after(self, pipeline: str, parts: Iterable[str]) -> set[str]:
        """These parts and all that follow."""
        found, stack = set(), list(parts or self.writes[pipeline])
        while stack:
            if (part := stack.pop()) not in found:
                found.add(part)
                stack += self.next[pipeline][part]
        return found

    def first(self, pipeline: str, parts: set[str]) -> set[str]:
        """Those that come after no other of them."""
        return (parts - {later for part in parts for later in self.after(pipeline, [part]) - {part}}) or parts

    def tables(self, redo: Redo) -> set[str]:
        return {at for p in self.after(redo.pipeline, redo.parts) for at in self.writes[redo.pipeline][p]}

    def needs(self, redo: Redo) -> dict[str, set[str]]:
        """The parts of other pipelines it waits for. When nobody saw what ends a wait, it is what writes the
        tables that are read after it.
        """
        found: dict[str, set[str]] = defaultdict(set)
        waits = self.after(redo.pipeline, redo.parts) & set(self.waits[redo.pipeline])
        for wait in waits:
            for pipeline, part in self.waits[redo.pipeline][wait]:
                found[pipeline].add(part)
        if any(not self.waits[redo.pipeline][wait] for wait in waits):
            for pipeline, at in self.read_by(redo):
                found[pipeline] |= self.loads(pipeline, at)
        return found

    def read_by(self, redo: Redo) -> Iterator[tuple[str, str]]:
        stack = list(mine := self.tables(redo))
        seen = set(stack)
        while stack:
            for at in self.analysis.parents.get(stack.pop(), []):
                if at not in seen and at not in mine:
                    seen.add(at)
                    if writers := self.writers[at] - {redo.pipeline}:
                        yield from ((pipeline, at) for pipeline in writers)
                    else:
                        stack.append(at)

    def loads(self, pipeline: str, at: str | None) -> set[str]:
        return {part for part, tables in self.writes[pipeline].items() if at in tables}

    def broken(self, run: Step | None) -> set[str]:
        """The parts to begin with: what failed, or the load of the data that broke it. None means all."""
        if not run or run.span["status"] == "ok":
            return set()
        for cause in (f.cause for f in self.failures[run]):
            if parts := self.loads(run.name, _to_load(cause)):
                return parts
        failed = self.first(run.name, _failed(run))
        return failed or {name(p) for p in run.children if p.span["status"] in NOT_DONE}

    def every(self, pipeline: str) -> str | None:
        rhythm = Rhythm.of({at for r in self.runs[pipeline] if (at := self.period[r])})
        return rhythm.unit if rhythm else None

    def done_later(self, run: Step) -> bool:
        """Whether a later run made up for all of it. It never does where each run adds its own part."""
        period, others = self.period[run], self.runs[run.name]
        if any(
            o.span["status"] == "ok" and self.period[o] == period and began(o) > began(run) for o in others
        ):
            return True
        undone = {name(p) for p in run.children if p.span["status"] in NOT_DONE}
        since = (o for o in others[others.index(run) + 1 :] if began(o) > began(run))
        again = {name(p) for o in since for p in o.children if p.span["status"] == "ok"}
        tables = {at for part in undone for at in self.writes[run.name][part]}
        return undone <= again and not any(adds_up(self.nodes[at]) for at in tables)


def began(run: Step) -> float:
    return next((t for t in (run.start, run.queued) if t is not None), 0.0)


def part_of(step: Step) -> Step:
    """The task of a run that a step belongs to, or the model, when dbt was started without tasks."""
    outer = around(step)
    return outer[-2] if len(outer) > 1 else step


def name(part: Step) -> str:
    """Copies of one task are cleared together."""
    return part.span["name"].split("[")[0]


def plans(
    analysis: Analysis,
    traces: list[dict[str, Any]],
    problems: list[Problem],
    gaps: list[dict[str, Any]],
    counts: list[dict[str, Any]],
    carried: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """One for each open problem, for each gap that left a table without data, and for each load that brought
    too few rows. Equal ones are one.
    """
    pipelines = Pipelines(analysis, traces, problems)
    going = [p for p in problems if p.spells[0].over == NEVER]
    asked = [([{"problem": p.about.id}], FIRST.get(p.about.kind), _of_problem(pipelines, p)) for p in going]
    asked += [([{"gap": g["pipeline"]}], None, _of_gap(pipelines, g)) for g in gaps]
    asked += [([{"rows": c["node"]}], "fix", _of_thin_load(pipelines, c)) for c in counts if "cut" not in c]
    cuts: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in (c for c in counts if "cut" in c):
        cuts[c["trace"]].append(c)
    asked += [
        ([{"rows": c["node"], "cut": c["cut"]} for c in some], *_of_cut(pipelines, some))
        for some in cuts.values()
    ]
    holding: dict[str, list[str]] = defaultdict(list)
    for held in carried:
        if "now" in held:
            holding[held["from"]].append(held["node"])
    asked += [([{"rows": at}], None, _of_repeated_load(pipelines, on)) for at, on in holding.items()]
    out: list[dict[str, Any]] = []
    for what, needs, first in asked:
        plan = ({"first": needs} if needs else {}) | {"steps": Plan(pipelines, first, gaps).steps()}
        same = next((p for p in out if {k: v for k, v in p.items() if k != "for"} == plan), None)
        if plan["steps"] and not same:
            out.append(same := {"for": [], **plan})
        if same:
            same["for"] += what
    return out


def _of_problem(pipelines: Pipelines, problem: Problem) -> list[Redo]:
    """The runs that failed, and those of others that brought the data they failed on."""
    found: dict[Step, Redo] = {}
    for run, cause in ((f.run, f.cause) for f in problem.spells[0].failures):
        loaded = _to_load(cause)
        others = pipelines.writers[loaded] - {run.name} if loaded else set()
        if others and pipelines.analysis.written(loaded, cause.step.end or began(run), NEVER):
            others = set()  # That has been done.
        stopped = run.span["status"] in ("failed", "blocked")
        # Another try will not do as long as what it reads stays as it is.
        if pipelines.done_later(run) or not (stopped or (others and run.span["status"] in STILL)):
            continue
        period = pipelines.period[run]
        trying = not stopped and root(cause.step) is run
        parts = {name(part_of(cause.step))} if trying else pipelines.broken(run)
        found[run] = Redo(run.name, period, run, parts, {period})
        for other in others:
            there = pipelines.same(period, run.name, other)
            brought = pipelines.on(other, there) or pipelines.runs[other][-1]
            loads = pipelines.loads(other, loaded)
            found[brought] = Redo(other, pipelines.period[brought], brought, loads, {there})
    return list(found.values())


def _to_load(cause: Cause) -> str | None:
    """The table to begin with. One whose code changed stays as that left it, also when undone."""
    if cause.changed:
        return cause.node
    return cause.brought or cause.node if cause.kind in IN_THE_DATA else None


def _failed(run: Step) -> set[str]:
    return {name(p) for p in run.children if p.span["status"] == "failed"}


def _of_gap(pipelines: Pipelines, gap: dict[str, Any]) -> list[Redo]:
    """For the tables that lack something. What a snapshot did not see is gone for good."""
    pipeline = gap["pipeline"]
    tables = [t for t in gap["tables"] if pipelines.nodes[t["node"]].get("materialized") != "snapshot"]
    out = []
    for at in sorted({parse_time(at) for t in tables for at in t["lacks"]}):
        run = pipelines.on(pipeline, at)
        out.append(Redo(pipeline, at, run, pipelines.broken(run), {at}))
    return out


def _of_thin_load(pipelines: Pipelines, count: dict[str, Any]) -> list[Redo]:
    """The run that brought too few rows from outside. What a model makes of its tables is up to its code."""
    at, above = count["node"], pipelines.analysis.parents.get(count["node"], [])
    run = pipelines.analysis.night.roots[count["trace"]]
    if count["rows"] >= count.get("usual", 0) or any(pipelines.writers[p] for p in above):
        return []
    period = pipelines.period[run]
    return [Redo(run.name, period, run, pipelines.loads(run.name, at), {period})]


def _of_cut(pipelines: Pipelines, cuts: list[dict[str, Any]]) -> tuple[str | None, list[Redo]]:
    """What dbt built without its rows. A pipeline that does so would do it again."""
    run = pipelines.analysis.night.roots[cuts[0]["trace"]]
    parts = {part for c in cuts for part in pipelines.loads(run.name, c["node"])}
    redo = Redo(run.name, pipelines.period[run], run, pipelines.first(run.name, parts), {None})
    redo.anew = any(pipelines.nodes[c["node"]].get("materialized") == "incremental" for c in cuts)
    return None if run.span.get("tool") == "dbt" else "fix", [redo]


def _of_repeated_load(pipelines: Pipelines, holding: list[str]) -> list[Redo]:
    """What was built before all rows were there. The run that loads them went well the second time."""
    last = [(pipelines.runs[name][-1], at) for at in holding for name in sorted(pipelines.writers[at])]
    return [
        Redo(run.name, pipelines.period[run], run, pipelines.loads(run.name, at), {pipelines.period[run]})
        for run, at in last
    ]


class Plan:
    """Everything that has to run again after some runs were done again, and nothing else."""

    def __init__(self, pipelines: Pipelines, first: list[Redo], gaps: list[dict[str, Any]]):
        self.of, self.nodes = pipelines, pipelines.nodes
        self.never = {(g["pipeline"], parse_time(at)) for g in gaps for at in g["none"]}
        self.since = min((began(r.run) for r in first if r.run), default=0.0)
        self.runs: dict[tuple[str, Any], Redo] = {}
        self.queue: list[Redo] = []
        for redo in first:
            self._add(redo)
        while self.queue:
            redo = self.queue.pop(0)
            self._what_it_waits_for(redo)
            if redo.changes:
                self._what_is_built_from(redo)
        for key, redo in list(self.runs.items()):
            others = [r for r in self.runs.values() if r.pipeline == redo.pipeline and not r.refresh]
            if redo.refresh and any(self.of.tables(redo) <= self.of.tables(r) for r in others):
                del self.runs[key]

    def _add(self, redo: Redo) -> None:
        known = self.runs.setdefault((redo.pipeline, redo.run or redo.period), redo)
        if known is redo:
            self.queue.append(redo)
            return
        known.refresh &= redo.refresh
        more = bool(known.parts) and not redo.parts <= self.of.after(known.pipeline, known.parts)
        if more or (known.parts and not redo.parts):
            known.parts = redo.parts and self.of.first(known.pipeline, known.parts | redo.parts)
        if more or redo.changes - known.changes:
            known.changes |= redo.changes
            self.queue.append(known)

    def _what_it_waits_for(self, redo: Redo) -> None:
        """A wait looks for one period, also when the tables themselves are whole."""
        for pipeline, parts in self.of.needs(redo).items():
            period = self.of.same(redo.period, redo.pipeline, pipeline)
            run = self.of.on(pipeline, period)
            done = {name(p) for p in run.children if p.span["status"] == "ok"} if run else set()
            if period and not parts <= done:
                new = not run or not self.of.done_later(run)
                self._add(Redo(pipeline, period, run, self.of.broken(run), {period} if new else set()))

    def _what_is_built_from(self, redo: Redo) -> None:
        """A view shows what is under it now, so only what comes after it has to be built again."""
        stack = list(mine := self.of.tables(redo))
        seen = set(stack)
        while stack:
            for child in self.of.analysis.children.get(stack.pop(), []):
                if child not in seen:
                    seen.add(child)
                    view = self.nodes[child].get("materialized") == "view"
                    writers = set() if view else self.of.writers[child] - {redo.pipeline}
                    if child not in mine and not writers:
                        stack.append(child)
                    for pipeline in writers:
                        self._build(pipeline, child, redo)

    def _build(self, pipeline: str, at: str, above: Redo) -> None:
        """Each period whose data changes, where a run adds only its own. Or else just the last run."""
        parts = self.of.loads(pipeline, at)
        periods = {self.of.same(p, above.pipeline, pipeline) for p in above.changes}
        found = False
        if any(adds_up(self.nodes[t]) for t in self.of.tables(Redo(pipeline, None, None, parts))):
            for period in periods - {None}:
                run = self.of.on(pipeline, period)
                if run or (pipeline, period) in self.never:
                    self._add(Redo(pipeline, period, run, parts if run else set(), {period}))
                    found = True
        run = self.of.runs[pipeline][-1]
        read = [p.start for p in run.children if name(p) in parts and p.start is not None]
        # One that read it before the failure sees the new data next time.
        if not found and max(read, default=run.end or began(run)) >= self.since:
            begin = self.of.first(pipeline, parts | self.of.broken(run))
            self._add(Redo(pipeline, self.of.period[run], run, begin, periods, refresh=True))

    # in words

    def steps(self) -> list[dict[str, Any]]:
        groups = defaultdict(list)
        for redo in self.runs.values():
            groups[redo.pipeline].append(redo)
        return [
            step for pipeline in self._in_order(groups) for step in self._told(pipeline, groups[pipeline])
        ]

    def _in_order(self, groups: dict[str, list[Redo]]) -> list[str]:
        """What brings data comes before what reads it. Those that need each other come as usual."""
        needs: dict[str, set[str]] = defaultdict(set)
        for pipeline, runs in groups.items():
            for redo in runs:
                needs[pipeline] |= set(self.of.needs(redo)) | {p for p, _ in self.of.read_by(redo)}
        left, out = sorted(groups, key=lambda p: began(self.of.runs[p][-1])), []
        while left:
            ready = next((p for p in left if not needs[p] & set(left) - {p}), left[0])
            left.remove(ready)
            out.append(ready)
        return out

    def _told(self, pipeline: str, runs: list[Redo]) -> Iterator[dict[str, Any]]:
        runs.sort(
            key=lambda r: (r.period.timestamp() if r.period else began(r.run), began(r.run) if r.run else 0)
        )
        for (how, parts), some in groupby(runs, key=lambda r: (self._how(r), tuple(sorted(r.parts)))):
            group = list(some)
            tables = {at for r in group for at in self.of.tables(r)}
            grown = [at for at in tables if self.nodes[at].get("materialized") == "incremental"]
            older = any(r.anew or r.changes - {self.of.period[self.of.runs[pipeline][-1]]} for r in group)
            sent = [
                at
                for at in tables
                if self.nodes[at]["stage"] == "output" and any(_wrote(r, at) for r in group)
            ]
            step = {
                "pipeline": pipeline, "how": how, "from": list(parts),
                "every": self.of.every(pipeline),
                "periods": [r.period.isoformat() for r in group if r.period],
                "runs": [r.run.trace for r in group if r.run],
                "tables": sorted(tables), "sent": sorted(sent),
                "incremental": sorted(grown) if older else [],
                "commands": list(self._commands(pipeline, how, parts, group)),
            }  # fmt: skip
            yield {k: v for k, v in step.items() if v}

    def _how(self, redo: Redo) -> str:
        started_by = self.of.analysis.night.started_by
        if redo.run and redo.run.span["status"] in ("running", "queued"):
            begin = [p.span["status"] for p in redo.run.children if name(p) in redo.parts]
            if not begin or set(begin) != {"ok"}:  # What is done already does not come again by itself.
                return "wait"
        kinds = {started_by.get(r.trace) for r in self.of.runs[redo.pipeline][-5:]}
        if kinds <= set(BY_OTHERS) and any(
            self._starts(r.pipeline, redo.pipeline) for r in self.runs.values()
        ):
            return "wait"
        if redo.run:
            return "again"
        return "fill" if kinds & set(BY_THE_CLOCK) else "send"

    def _starts(self, pipeline: str, other: str) -> bool:
        return any(root(s).name == pipeline for r in self.of.runs[other][-5:] for s in r.elsewhere)

    def _commands(self, pipeline: str, how: str, parts: tuple[str, ...], group: list[Redo]) -> Iterator[str]:
        tool = self.of.runs[pipeline][-1].span.get("tool")
        if any(WITHHELD in named for named in (pipeline, *parts)):
            return
        if tool == "airflow" and how == "fill":  # It skips the periods that ran.
            first, last = _date(group[0].period), _date(group[-1].period)
            if _is_two(self.of.runs[pipeline][-1]):
                yield f"airflow dags backfill --start-date {first} --end-date {last} {quote(pipeline)}"
                return
            yield f"airflow backfill create --dag-id {quote(pipeline)} --from-date {first} --to-date {last}"
        elif tool == "airflow" and how == "again":
            yield from self._clear(pipeline, parts, [r.run for r in group])
        elif tool == "github" and how != "wait":
            yield _on_github(group[-1].run or self.of.runs[pipeline][-1])
        elif tool == "dbt" and how == "again":
            yield f"dbt build --select {' '.join(quote(f'{part}+') for part in parts)}"

    def _clear(self, pipeline: str, parts: tuple[str, ...], runs: list[Step]) -> Iterator[str]:
        """With Airflow's command line where that can name the tasks. The rest goes to its API."""
        two = _is_two(runs[0])
        named = two or self._can_name(pipeline, parts)
        which = f"^({'|'.join(map(re.escape, parts))})$" if two else "".join(parts[:1])
        only = f" --task-regex {quote(which)} --downstream" if parts else ""
        dated = [(at, run) for run in self.of.runs[pipeline] if (at := self._logical_date(run))]
        for wanted, some in groupby(dated, key=lambda d: d[1] in runs):
            if wanted:
                dates = [at for at, _ in some]
                if named:
                    between = f"--start-date {_date(dates[0])} --end-date {_date(dates[-1])}"
                    yield f"airflow tasks clear {quote(pipeline)} {between}{only}"
                else:
                    between = {"start_date": dates[0].isoformat(), "end_date": dates[-1].isoformat()}
                    yield _ask_to_clear(pipeline, between, parts)
        for run in runs:
            if not self._logical_date(run):
                yield _ask_to_clear(pipeline, {"dag_run_id": _id(run)}, parts, two)

    def _can_name(self, pipeline: str, parts: tuple[str, ...]) -> bool:
        """Airflow 3 takes --task-regex for a piece of the name, and says nothing when no task has it. So it
        fits one task, and only when all others with that piece come after it anyway.
        """
        return not parts or (
            len(parts) == 1
            and {p for p in self.of.parts[pipeline] if parts[0] in p} <= self.of.after(pipeline, parts)
        )

    def _logical_date(self, run: Step) -> datetime | None:
        """The date Airflow's command line knows a run by. A run without one can only be named to its API.
        Since Airflow 3 a run started by hand can lack it, although its name still holds a time.
        """
        if self.of.analysis.night.started_by.get(run.trace) in BY_THE_CLOCK:
            return self.of.period[run]
        dated = _id(run).startswith("manual__") and run.span.get("logical_date")
        return parse_time(dated) if dated else None


def _on_github(run: Step) -> str:
    """Trying a run again uses the code of that time, so a new run is better where one can be asked for."""
    about = {k.partition(".")[2]: v for k, v in run.span["attributes"].items()}
    home = f"--repo {quote(about['repository'])}"
    if about["by_hand"]:
        return f"gh workflow run {quote(about['workflow'])} {home} --ref {quote(about['branch'])}"
    failed = " --failed" if run.span["status"] == "failed" else ""
    return f"gh run rerun {about['run_id']} {home}{failed}"


def _is_two(run: Step) -> bool:
    return run.span.get("attributes", {}).get("airflow.version") == "2"


def _ask_to_clear(pipeline: str, runs: dict[str, str], parts: tuple[str, ...], two: bool = False) -> str:
    about = {"dry_run": False, **runs, "only_failed": False}
    about |= {"task_ids": list(parts), "include_downstream": True} if parts else {}
    who = '-u "$AIRFLOW_USERNAME:$AIRFLOW_PASSWORD"' if two else '-H "Authorization: Bearer $AIRFLOW_TOKEN"'
    return (
        f"curl -X POST $AIRFLOW_URL/api/{'v1' if two else 'v2'}/dags/{quote(pipeline)}/clearTaskInstances"
        f' {who} -H "Content-Type: application/json"'
        f" -d {quote(json.dumps(about))}"
    )


def _id(run: Step) -> str:
    return run.span.get("attributes", {}).get("airflow.dag_run.run_id", "")


def _wrote(redo: Redo, at: str) -> bool:
    parts = redo.run.children if redo.run else []
    return any(
        at in s.span.get("writes", []) and s.span["status"] == "ok" for p in parts for s in (p, *p.children)
    )


def _date(at: datetime) -> str:
    return at.strftime("%Y-%m-%d") if at.time() == datetime.min.time() else at.isoformat()
