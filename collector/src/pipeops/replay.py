"""Walk through runs again: what each step waited for, and how long the run takes when a step takes longer.

`Night` indexes every run at once, because a run may wait for another. `Replay` starts the steps again under
the same rules: after what they waited for, on the same number of threads.
"""

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from heapq import heapify, heappop, heappush
from typing import Any

from .graph import parse_time

SAME_MOMENT = 0.05  # Seconds. Tools round and send their times apart.
NEVER = float("inf")
NEARBY = 1.0  # A step that ended this shortly before another began may well have released it.
Stretch = tuple[float, float]  # From when to when.


@dataclass(eq=False)
class Step:
    """One span with its times in seconds, joined to the steps around it."""

    trace: str
    span: dict[str, Any]
    parent: "Step | None"
    start: float | None
    end: float | None
    queued: float | None
    children: list["Step"] = field(default_factory=list)
    before: list["Step"] = field(default_factory=list)  # in the same parent
    elsewhere: list["Step"] = field(default_factory=list)  # in another run
    same_worker: "Step | None" = None
    noticed: float = 0.0  # Seconds from the end of what it waited for elsewhere until it went on.

    @property
    def name(self) -> str:
        """The same in every run, however often a task had to be tried."""
        return re.sub(r"/try \d+", "", self.span["step"])

    @property
    def tried_again(self) -> bool:
        return any(c.span["kind"] == "attempt" for c in self.children)

    @cached_property
    def whole(self) -> bool:
        """Its parts are not worth telling apart, such as the queries of a model or the pod of a task."""
        return (
            not self.waits
            and self.span["kind"] != "pipeline"
            and all(
                c.whole and c.span["kind"] != "task" and not c.span.get("writes") and not c.span.get("checks")
                for c in self.children
            )
        )

    @cached_property
    def waits(self) -> bool:
        """For data, a file or another run. Starting a pod or a tool is work, though it looks like waiting."""
        beside = [self.parent, *self.parent.children] if self.parent else []
        tool = any(s.span["kind"] in ("pod", "command") for s in beside)
        return self.span["kind"] == "wait" and (bool(self.elsewhere) or not tool)

    @property
    def seconds(self) -> float | None:
        return None if self.start is None or self.end is None else self.end - self.start

    @property
    def released_by(self) -> "Step | None":
        known = [
            s
            for s in (*self.before, self.same_worker)
            if s and s.seconds is not None and s.start < self.start
        ]
        return max(known, key=lambda s: s.end, default=None)

    @property
    def lag(self) -> float:
        """Seconds from when it could have started until it did."""
        last = self.released_by
        return self.start - (last.end if last else self.parent.start if self.parent else self.start)

    @property
    def ran(self) -> list["Step"]:
        return [c for c in self.children if c.start is not None and c.end is not None]


@dataclass
class Part:
    """A stretch of a run's time and the step it went to. `why` is empty while the step worked."""

    step: Step
    start: float
    end: float
    why: str | None = None


def _time(text: str | None) -> float | None:
    return parse_time(text).timestamp() if text else None


class Night:
    def __init__(self, traces: list[dict[str, Any]]):
        self.steps: dict[tuple[str, str], Step] = {}
        self.roots: dict[str, Step] = {}
        self.started_by = {t["summary"]["id"]: t["summary"].get("trigger", {}).get("kind") for t in traces}
        self.named: dict[str, list[Step]] = defaultdict(list)  # the same step in every run, and all its tries
        for trace in traces:
            at = trace["summary"]["id"]
            for span in trace["spans"]:
                if span.get("folded"):  # From the first of many to the last, whatever else went on between.
                    continue
                parent = self.steps.get((at, span.get("parent", "")))
                times = (_time(span.get(k)) for k in ("start", "end", "queued_at"))
                step = self.steps[at, span["id"]] = Step(at, span, parent, *times)
                self.named[step.name].append(step)
                if parent:
                    parent.children.append(step)
                else:
                    self.roots[at] = step
        for step in self.steps.values():
            for link in step.span.get("after", []):
                other = self.steps.get((link.get("trace", step.trace), link.get("span", "")))
                if other and other.trace != step.trace:
                    step.elsewhere.append(other)
                elif other and other.parent is step.parent:
                    step.before.append(other)
            workers = defaultdict(list)
            for child in step.ran:
                if worker := child.span.get("worker"):
                    workers[worker].append(child)
            for lane in workers.values():
                lane.sort(key=lambda s: s.start)
                for first, second in zip(lane, lane[1:], strict=False):
                    second.same_worker = first
        for step in self.steps.values():
            others = [s.end for s in step.elsewhere if s.end is not None]
            if step.seconds is not None and others:
                known = max(others) if not step.waits else max(step.start, *others)
                step.noticed = max(0.0, (step.end if step.waits else step.start) - known)
        self.released: dict[Step, list[Step]] = defaultdict(list)  # what waited for a step
        self.writers: dict[str, list[Step]] = defaultdict(list)  # of a table, in the order they started
        self.checked: dict[tuple[str, ...], list[Step]] = defaultdict(list)  # the same test, whatever ran it
        for step in self.steps.values():
            for other in (*step.before, *step.elsewhere):
                self.released[other].append(step)
            if step.start is not None:
                for at in step.span.get("writes", []):
                    self.writers[at].append(step)
                if tested := step.span.get("checks"):
                    self.checked[step.span["name"], *tested].append(step)
        for steps in self.writers.values():
            steps.sort(key=lambda s: s.start)
        for step in self.steps.values():
            _guess_missing_links(step.ran)

    def slow_path(self, root: Step) -> list[Part]:
        """The chain of work and waiting that decided when the run ended. Its parts add up to the run."""
        parts: list[Part] = []
        _through(root, root.end, root.start, parts)
        return _joined(parts[::-1])


def idle(step: Step) -> list[Stretch]:
    """When nothing of it worked: it waited for something outside, or stood still until it was tried again."""
    if step.waits:
        return [(step.start, step.end)]
    parts = [c for c in step.children if c.start is not None]
    ends = {c: step.end if c.end is None else c.end for c in parts}
    rests = {c: idle(c) if c.end is not None else [] for c in parts}
    worked = [x for c in parts for x in _without([(c.start, ends[c])], rests[c])]
    if parts and (step.tried_again or step.span["kind"] == "pipeline"):
        return _without([(step.start, step.end)], worked)
    return _without([x for c in parts for x in rests[c]], worked)


def _without(stretches: list[Stretch], cuts: list[Stretch]) -> list[Stretch]:
    """What is left of the stretches, joined where they overlap."""
    out, cuts, done = [], sorted(cuts), float("-inf")
    for start, end in sorted(stretches):
        start = max(start, done)
        for since, until in cuts:
            if since >= end:
                break
            if since > start:
                out.append((start, since))
            start = max(start, until)
        if end > start:
            out.append((start, end))
        done = max(done, end)
    return out


def _through(step: Step, until: float, since: float, parts: list[Part]) -> None:
    """From the end of one step back to its start, always to whatever was holding it up."""
    since, until = max(since, step.start), min(until, step.end)
    if step.waits:
        ended = [s for s in step.elsewhere if s.end is not None and since < s.end <= until + NEARBY]
        if ended:
            other = max(ended, key=lambda s: s.end)
            _add(parts, step, other.end, until, "event")
            until = _back(other, min(other.end, until), since, parts)
        return _add(parts, step, since, until, "event")
    ran = [c for c in step.ran if c.start < until]
    if ran:
        last = max(ran, key=lambda s: s.end)
        _add(parts, step, last.end, until)  # What it did itself after its last part ended.
        until = _back(last, min(last.end, until), since, parts, step)
    _add(parts, step, since, until)


def _back(step: Step, until: float, since: float, parts: list[Part], top: Step | None = None) -> float:
    """From the end of a step to the start of everything that led to it, within `top` or its whole run."""
    own = False  # Whether only the step's own time before its first part is left.
    while step and step is not top and until > since:
        if own:
            _add(parts, step, max(since, step.start), until)
        else:
            _through(step, until, since, parts)
        until = max(since, min(until, step.start))
        if step.queued is not None and step.queued < until:
            _add(parts, step, max(since, step.queued), until, "queue")
            until = max(since, step.queued)
        before = step.released_by
        if before:
            _add(parts, step.parent or step, max(since, before.end), until, "between")
            until = max(since, min(until, before.end))
        own = before is None
        step = before or step.parent
    return until


def _add(parts: list[Part], step: Step, start: float, end: float, why: str | None = None) -> None:
    if end > start:
        parts.append(Part(step, start, end, why))


def _guess_missing_links(siblings: list[Step]) -> None:
    """When nothing a step is known to wait for ended just before it, take whatever else did."""
    siblings = sorted(siblings, key=lambda s: s.end)
    ends = [s.end for s in siblings]
    for step in siblings:
        at = step.start if step.queued is None else min(step.start, step.queued)
        last = step.released_by
        began = max(step.parent.start, last.end if last else 0)
        if at - began > NEARBY:
            for other in reversed(siblings[: bisect_right(ends, at + SAME_MOMENT)]):
                if last and other.end <= last.end:
                    break
                if other.start < step.start:
                    step.before.append(other)
                    break


def _joined(parts: list[Part]) -> list[Part]:
    out: list[Part] = []
    for part in parts:
        if out and out[-1].step is part.step and out[-1].why == part.why:
            out[-1].end = part.end
        else:
            out.append(part)
    return out


class Replay:
    """Runs a night again with other durations: `seconds` answers for the steps it knows, else None.

    With `now` it runs only what is left of a night. `seen` holds what already started there, by step name,
    with its start and, once it ended, its end. What failed ends never, and so does all that waits for it.
    """

    def __init__(
        self,
        seconds: Callable[[Step], float | None],
        seen: dict[str, tuple[float, float | None]] | None = None,
        now: float = float("-inf"),
        begins: Callable[["Replay", Step], float] = lambda _, root: root.start,
        lag: Callable[[Step], float] = lambda step: step.lag,
        silent: frozenset[str] = frozenset(),
        longer: Callable[[Step, float, float], float] = lambda step, start, end: end,
    ):
        self.seconds, self.seen, self.now, self.begins, self.lag = seconds, seen or {}, now, begins, lag
        self.silent = silent  # Steps that may have started by now, though nobody would have told.
        self.longer = longer  # When a step really ends that started here and whose parts end there.
        self.overdue: set[Step] = set()  # Steps that end later than their parts explain.
        self.start: dict[Step, float] = {}
        self.end: dict[Step, float] = {}

    def finish(self, step: Step) -> float:
        root = step
        while root.parent:
            root = root.parent
        if root not in self.end:
            self.end[root] = root.end  # Two runs that wait for each other end here.
            self._run(root, self.begins(self, root))
        return self.end.get(step, step.end)

    def _run(self, step: Step, start: float) -> float:
        known = self.seen.get(step.name)
        if known or step.name not in self.silent:
            start = known[0] if known else max(start, self.now)
        self.start[step] = start
        given = self.seconds(step)
        if known and known[1] is not None:
            end = known[1]
            if end == NEVER and given is None and step.ran:
                self._parts(step, step.ran)  # Some of its parts may have got through.
        elif step.waits and (others := [s for s in step.elsewhere if s.end is not None]):
            end = max(start, *(self.finish(s) for s in others)) + step.noticed
        elif given is None and (ran := step.ran):
            last = max(s.end for s in ran)  # All there is of a run that is still going.
            end = self._parts(step, ran) + (last if step.end is None else step.end) - last
            if (later := self.longer(step, start, end)) > end:
                self.overdue.add(step)
                end = later
        else:
            end = start + (step.seconds if given is None else given)
        self.end[step] = end = max(end, self.now) if known and known[1] is None else end
        return end

    def _parts(self, whole: Step, ran: list[Step]) -> float:
        """Whichever step is ready takes the next free thread, in the order of the night itself."""
        ran = sorted(ran, key=lambda s: s.start)
        began = self.start[whole]
        needs = {s: [b for b in s.before if b.seconds is not None and b.start < s.start] for s in ran}
        waiting = {s: len(needs[s]) for s in ran}
        then = defaultdict(list)
        for step in ran:
            for other in needs[step]:
                then[other].append(step)
        order = {s: i for i, s in enumerate(ran)}
        ready: list[tuple[float, int]] = []  # by the time they became ready
        queue: list[tuple[int, float]] = []  # waiting for a thread, by their turn

        def arrive(step: Step) -> None:
            heappush(ready, (max((self.end[b] for b in needs[step]), default=began), order[step]))

        def run(step: Step, at: float) -> float:
            """Returns when its thread is free again."""
            end = self._run(step, at + self.lag(step))
            for other in then[step]:
                waiting[other] -= 1
                if not waiting[other] and other not in started:
                    arrive(other)
            return at if end == NEVER else end

        started = {s for s in ran if s.name in self.seen}
        busy = [(run(s, began), s.span.get("worker")) for s in ran if s in started]
        lanes = len({s.span["worker"] for s in ran if s.span.get("worker")})
        threads = sorted(end for end, worker in busy if worker)[-lanes:] if lanes else []
        threads += [began] * (lanes - len(threads))
        heapify(threads)
        for step in ran:
            if not needs[step] and step not in started:
                arrive(step)
        while ready or queue:
            free = max(threads[0], min(t for _, t in queue)) if queue else ready[0][0]
            while ready and ready[0][0] <= free:
                at, i = heappop(ready)
                if ran[i].span.get("worker"):
                    heappush(queue, (i, at))
                else:
                    run(ran[i], at)
            if could_start := [q for q in queue if q[1] <= free]:
                i, at = min(could_start)
                queue.remove((i, at))
                heapify(queue)
                heappush(threads, run(ran[i], max(heappop(threads), at)))
        return max(self.end[s] for s in ran)
