"""What will probably not be there at its usual time, found by running the rest of the night from now on.

Every pipeline gets its last good run as a pattern. What already started keeps its real times, the rest takes
as long as it usually does, and what waits for something late moves with it. Doing that many times, with
durations picked from earlier runs, gives the range.
"""

import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from operator import attrgetter
from statistics import median

from .analysis import (
    ENOUGH_RUNS,
    MUCH_SLOWER,
    PAST_RUNS,
    STILL,
    Analysis,
    Cause,
    around,
    inside,
    root,
    tried_again,
    tries,
)
from .replay import NEVER, Replay, Step

DRAWS = 40
WORTH_SAYING = 0.05  # A smaller delay than this share of the time a table usually takes is not worth saying.
OVERRUN = [0.1, 0.4, 1, 2.3, 9]  # Longer than ever before: as long again, or far off either way.
WEEK = 7 * 86400.0
STRETCH = 2.0  # On real nights that already ran late, the rest took up to this much longer.
WORTH_BLAMING = 0.2  # What explains less than this share of a delay is not the reason.
SUSPECTS = 8  # So many things that went slower than usual are tried as the reason.

BY_HAND = ("manual", "backfill")  # Such runs start whenever someone asks, so they are never late.

Measure = Callable[[Step], float]
SECONDS: Measure = attrgetter("seconds")
LAG: Measure = attrgetter("lag")
Fact = tuple[str, str]  # took, waited or began, and the name of the step or pipeline


class Habit:
    """When a pipeline usually starts, from at least three earlier starts."""

    def __init__(self, starts: list[float]):
        gap, length = median(b - a for a, b in zip(starts, starts[1:], strict=False)), starts[-1] - starts[0]
        self.starts, self.gap = starts, length / max(1, round(length / gap)) if gap else 0
        off = [s - starts[-1] - self._turns(s - starts[-1]) * self.gap for s in starts]
        self.first = starts[-1] + median(off)
        self.regular = bool(gap) and median(abs(o - median(off)) for o in off) < self.gap / 10
        self.latest = max(off) - median(off) + self.gap / 50  # after which it counts as not started

    def _turns(self, seconds: float) -> int:
        return round(seconds / self.gap) if self.gap else 0

    def turn(self, time: float) -> float:
        """The usual start nearest to a time."""
        return self.first + self._turns(time - self.first) * self.gap

    def next(self, after: float) -> float:
        """The next usual start, leaving out the days of the week on which it never runs."""
        first = at = self.turn(after) + self.gap
        while self.starts[0] < at - WEEK < self.starts[-1] + self.gap / 2:
            if any(abs(s - at + WEEK) < self.gap / 2 for s in self.starts):
                return at
            at += self.gap
        return first  # Nothing is known about the week before.


class Usual:
    """What a step usually does."""

    def __call__(self, past: list[Step], measure: Measure) -> float:
        return median(map(measure, past))

    def more(self, ran: float) -> float:
        return ran * (1 + median(OVERRUN))


class Dice(Usual):
    """What it did on some earlier night, the same night for all of a pipeline: slow steps come together."""

    def __init__(self, seed: int):
        self.random = random.Random(seed)
        self.nights: dict[str, str] = {}

    def __call__(self, past: list[Step], measure: Measure) -> float:
        name = root(past[0]).name
        if name not in self.nights:
            self.nights[name] = self.random.choice(past).trace
        same = [s for s in past if s.trace == self.nights[name]]
        return measure(same[0] if same else self.random.choice(past))

    def more(self, ran: float) -> float:
        return ran * (1 + self.random.choice(OVERRUN))


@dataclass(eq=False)
class Pipeline:
    habit: Habit
    pattern: Step  # its last good run
    runs: list[Step]
    landings: dict[str, list[float]]  # when each table landed, in seconds after the usual start
    begins: float = 0.0  # the usual start of the run that is going or comes next
    tonight: Step | None = None  # that run, once it started
    copy: dict[Step, Step] = field(default_factory=dict)  # the pattern, moved to tonight

    @property
    def last(self) -> Step:
        return self.runs[-1]

    def normal(self, at: str) -> tuple[float, float]:
        """When a table usually lands, and the latest that is nothing special."""
        times = self.landings[at]
        return self.begins + median(times), self.begins + max(*times, (1 + WORTH_SAYING) * median(times))


@dataclass(eq=False)
class Late:
    node: str
    usual: float
    due: float  # the latest that is still normal
    expected: float
    pipeline: Pipeline | None = None  # that writes it, if any does
    earliest: float | None = None
    latest: float | None = None
    chance: float = 1.0
    why: tuple[str, Step] | None = None  # took, waited, began or not started
    was: float = 0.0  # how many seconds that was, or the time it began
    normally: float = 0.0
    cause: Cause | None = None  # of the failure that keeps it from coming


def _going(run: Step) -> bool:
    return run.end is None or run.span["status"] in STILL


def find_late(analysis: Analysis, now: float, planned: dict[str, float]) -> list[Late]:
    """`planned` is when the next run of a pipeline starts, where that is known. Others go by habit."""
    return Tonight(analysis, now, planned).late()


class Tonight:
    """The runs that are going and those that will be affected, each as a copy of its pattern."""

    def __init__(self, analysis: Analysis, now: float, planned: dict[str, float]):
        self.analysis, self.now, self.planned = analysis, now, planned
        runs = defaultdict(list)
        for run in sorted(analysis.night.roots.values(), key=lambda r: r.start or 0):
            planned = run.span["kind"] == "pipeline" and analysis.night.started_by[run.trace] not in BY_HAND
            if planned and run.start is not None and run.start <= now:
                runs[run.name].append(run)
        self.known = {name: p for name, r in runs.items() if (p := self._pipeline(r))}
        self.active: dict[str, Pipeline] = {}
        self.seen: dict[str, tuple[float, float | None]] = {}
        self._choose()
        for pipeline in self.active.values():
            self._see(pipeline)
        self.silent = self._silent()

    def _pipeline(self, runs: list[Step]) -> Pipeline | None:
        past = [r for r in runs if not _going(r)]
        good = [r for r in past if r.span["status"] == "ok"][-PAST_RUNS:]
        if len(good) < ENOUGH_RUNS or not (habit := Habit([r.start for r in past[-PAST_RUNS:]])).regular:
            return None
        landings = defaultdict(list)
        for run in good:
            for step in inside(run):
                if step.end is not None and step.span["status"] == "ok":
                    for at in step.span.get("writes", []):
                        landings[at].append(step.end - habit.turn(run.start))
        smooth = [r for r in good if not any(s.tried_again for s in inside(r))]
        return Pipeline(habit, (smooth or good)[-1], runs, landings)

    def _choose(self) -> None:
        """Follow what is going, failed or overdue to every pipeline that waits for it."""
        waiting = []
        for name, p in self.known.items():
            p.begins = self.planned.get(name) or p.habit.next(p.last.start)
            if _going(p.last) or (p.last.span["status"] == "failed" and self.now < p.begins):
                p.tonight, p.begins = p.last, p.habit.turn(p.last.start)
                self._add(name, p)
            else:
                waiting.append((name, p))
        for look in (self._held, self._overdue, self._held):
            found = True
            while found:
                found = [(name, p) for name, p in waiting if name not in self.active and look(p)]
                for name, p in found:
                    self._add(name, p)
        for p in self.active.values():
            for step, other in self._waits(p):
                source = self.active.get(root(other).name)
                if source and self._meant(p, other, source):
                    same = [c for s, c in source.copy.items() if s.name == other.name]
                    p.copy[step].elsewhere.append(same[0] if same else source.copy[source.pattern])

    def _overdue(self, p: Pipeline) -> bool:
        return self.now > p.begins + p.habit.latest

    def _held(self, p: Pipeline) -> bool:
        sources = [(other, self.active.get(root(other).name)) for _, other in self._waits(p)]
        return any(source and self._meant(p, other, source) for other, source in sources)

    def _waits(self, p: Pipeline) -> list[tuple[Step, Step]]:
        """What the pattern waited for in other pipelines, as a whole or in one of its steps."""
        holding = [s for s in inside(p.pattern) if s is p.pattern or s.waits]
        return [(s, other) for s in holding for other in s.elsewhere]

    def _meant(self, p: Pipeline, other: Step, source: Pipeline) -> bool:
        """Whether it waits for this run of the source, and not for the one before or after."""
        usual = p.begins - (p.pattern.start - root(other).start)
        return abs(source.begins - usual) < p.habit.gap / 2

    def _add(self, name: str, p: Pipeline) -> None:
        shift = p.begins - p.pattern.start
        for step in inside(p.pattern):
            times = {k: t + shift for k in ("start", "end", "queued") if (t := getattr(step, k)) is not None}
            p.copy[step] = replace(step, children=[], before=[], elsewhere=[], **times)
        for step, copy in p.copy.items():
            copy.parent, copy.same_worker = p.copy.get(step.parent), p.copy.get(step.same_worker)
            copy.children = [p.copy[c] for c in step.children]
            copy.before = [p.copy[b] for b in step.before]
        self.active[name] = p

    def _see(self, p: Pipeline) -> None:
        """What already happened tonight, by step name."""
        whole = {s.name for s in p.copy.values() if s.whole}
        for step in inside(p.tonight) if p.tonight else []:
            outer = around(step)[1:]
            tried = next((s for s in outer if s.span["kind"] == "attempt"), None)
            again = tried and tried.span["status"] == "failed" and _going(tried.parent)
            if (
                step.span["kind"] == "attempt"
                or tried_again(step)
                or again
                or any(s.name in whole for s in outer)
            ):
                continue
            status = step.span["status"]
            if status in ("failed", "blocked"):
                self.seen[step.name] = (step.start or self.now, NEVER)
            elif status == "skipped":
                self.seen[step.name] = (self.now, self.now)
            elif step.start is not None:
                over = step.end is not None and status not in STILL
                last = tries(step)[-1].start if step.tried_again and not over else None
                self.seen[step.name] = (last or step.start, step.end if over else None)
        for step in p.copy.values():  # What nobody reported from inside something that failed did not run.
            if step.name not in self.seen and any(self._gone(s) for s in around(step)):
                self.seen[step.name] = (self.now, NEVER)

    def _silent(self) -> dict[str, Step]:
        """The parts of what runs without telling, as dbt does until it is done, with the step that runs."""
        out: dict[str, Step] = {}
        for step in (s for p in self.active.values() for s in p.copy.values()):
            runs = self.seen.get(step.name, (0, 0))[1] is None
            told = step.span["kind"] == "command" and any(c.name in self.seen for c in step.children)
            if runs and step.parent and not told:
                unseen = (c for c in step.children if c.name not in self.seen)
                out |= {s.name: step for c in unseen for s in inside(c)}
        return out

    def _gone(self, step: Step) -> bool:
        return self.seen.get(step.name, (0, 0))[1] == NEVER

    # running the rest

    def _past(self, step: Step) -> list[Step]:
        same = [s for s in self.analysis.night.named[step.name] if s.span["status"] == "ok" and s.seconds]
        return [s for s in same if s.end <= self.now and s.trace not in self._traces][-PAST_RUNS:]

    @property
    def _traces(self) -> set[str]:
        return {p.tonight.trace for p in self.active.values() if p.tonight}

    def _run(self, pick: Usual, told: dict[Fact, float] | None = None) -> Replay:
        """When every step starts and ends. With `told`, the whole night again from only these facts."""

        def seconds(step: Step) -> float | None:
            if step.elsewhere or not (step.whole or step.waits):
                return None
            past = self.past[step.name]
            if told is not None and ("took", step.name) in told:
                return told["took", step.name]
            known = self.seen.get(step.name) if told is None else None
            if not known:
                return pick(past, SECONDS) * (self.pace if told is None else 1)
            ran = self.now - known[0]
            longer = [p for p in past if p.seconds > ran]
            return pick(longer, SECONDS) if longer else pick.more(ran)

        def lag(step: Step) -> float:
            return (told or {}).get(("waited", step.name)) or pick(self.past[step.name], LAG)

        def begins(replay: Replay, start: Step) -> float:
            if known := (told or {}).get(("began", start.name)):
                return known
            return max([start.start, *(replay.finish(o) + start.noticed for o in start.elsewhere)])

        seen, now = (self.seen, self.now) if told is None else ({}, float("-inf"))

        def longer(step: Step, start: float, end: float) -> float:
            if told is not None:
                return start + told.get(("took", step.name), 0)
            if not step.parent or self.seen.get(step.name, (0, 0))[1] is not None:
                return end
            longest = max(s.seconds for s in self.past.get(step.name, [step]))
            over = self.now - max(end, start + MUCH_SLOWER * longest)  # Until then it may still be normal.
            return self.now + pick.more(over) - over if over > 0 else end

        replay = Replay(
            seconds, seen, now, begins, lag, frozenset(self.silent) if told is None else frozenset(), longer
        )
        for p in self.active.values():
            replay.finish(p.copy[p.pattern])
        for step in [s for s in replay.end if s.name in self.silent]:
            inside_of = self.silent[step.name]
            if inside_of in replay.overdue:  # Nobody knows which of its parts takes so long.
                replay.end[step] = max(replay.end[step], replay.end[inside_of])
            elif told is None:  # Nothing nobody saw end can have ended before now.
                replay.end[step] = max(replay.end[step], self.now)
        return replay

    def _pace(self) -> float:
        """How much slower than usual everything runs tonight."""
        done = [
            (known[1] - known[0]) / usual
            for p in self.active.values()
            for step in p.copy.values()
            if step.whole and (known := self.seen.get(step.name)) and known[1] not in (None, NEVER)
            if (usual := Usual()(self.past.get(step.name, [step]), SECONDS)) > 0
        ]
        pace = median(done) if len(done) >= 8 else 1.0
        return pace if pace > MUCH_SLOWER else 1.0

    def late(self) -> list[Late]:
        steps = [s for p in self.active.values() for s in p.copy.values()]
        self.past = {s.name: self._past(s) or [s] for s in steps if s.seconds is not None}
        self.pace = self._pace()
        rest = self._run(Usual())
        ends, self.overdue = rest.end, rest.overdue
        found = {}
        for p in self.active.values():
            for step in p.copy.values():
                for at in step.span.get("writes", []):
                    known = self.seen.get(step.name)
                    here = known and known[1] not in (None, NEVER)
                    if step not in ends or not p.landings.get(at) or here:
                        continue
                    if p.tonight and self.analysis.written(at, p.tonight.start, self.now):  # By hand, since.
                        continue
                    usual, due = p.normal(at)
                    if ends[step] > due or self.now > due:
                        found[at] = (Late(at, usual, due, ends[step], p), step)
        if found:
            self._ranges(found)
            self._reasons(found, ends)
        return self._and_what_shows_them([late for late, _ in found.values()])

    def _ranges(self, found: dict[str, tuple[Late, Step]]) -> None:
        many = [self._run(Dice(seed)).end for seed in range(DRAWS)]
        for late, step in found.values():
            if late.expected < NEVER:
                times = sorted(m[step] for m in many)
                longest = self.now + STRETCH * (times[-1 - DRAWS // 20] - self.now)
                late.earliest = min(late.expected, times[DRAWS // 20])
                late.latest = max(late.expected, longest)
                late.chance = sum(t > late.due for t in times) / DRAWS

    def _reasons(self, found: dict[str, tuple[Late, Step]], ends: dict[Step, float]) -> None:
        """Blame the fact without which the table would have come earliest."""
        facts, usual = self._facts(ends)
        failed = self._trying_again()
        more = {fact: facts[fact] - usual[fact] for fact in facts}
        as_it_is, best = self._run(Usual(), facts).end, {}
        slower = sorted(more, key=more.get, reverse=True)
        # Two that fail side by side hide each other: without one of them, the other still holds all up.
        beside = defaultdict(set)
        for part in failed:
            beside[part.split("/")[0]] |= {f for f in slower if f[1].startswith(part)}
        for some in [*filter(None, beside.values()), *({fact} for fact in slower[:SUSPECTS])]:
            fact = next(f for f in slower if f in some)
            without = self._run(Usual(), {f: v for f, v in facts.items() if f not in some}).end
            for at, (_, step) in found.items():
                won = as_it_is[step] - without[step]
                if won > best.get(at, (WORTH_BLAMING * (found[at][0].expected - found[at][0].usual),))[0]:
                    best[at] = won, fact
        for at, (late, _) in found.items():
            if late.expected == NEVER:
                late.cause = self._why_never(late.pipeline)
            elif at in best:
                fact = best[at][1]
                what = "not started" if fact[0] == "began" and not self.active[fact[1]].tonight else fact[0]
                late.why, late.was, late.normally = (what, self._real(fact[1])), facts[fact], usual[fact]
                late.cause = next((c for part, c in failed.items() if fact[1].startswith(part)), None)

    def _trying_again(self) -> dict[str, Cause]:
        """Why the tries of a task failed that still goes on, by its name."""
        runs = (p.tonight for p in self.active.values() if p.tonight and _going(p.tonight))
        tasks = ((s, c) for run in runs for c in self.analysis.causes(run) for s in around(c.step))
        return {s.name: c for s, c in tasks if s.tried_again and s.span["status"] in STILL}

    def _facts(self, ends: dict[Step, float]) -> tuple[dict[Fact, float], dict[Fact, float]]:
        """What is known of tonight, and what is usual for the same."""
        facts: dict[Fact, float] = {}
        usual: dict[Fact, float] = {}
        for name, p in self.active.items():
            if p.tonight or self._overdue(p):
                facts["began", name] = p.tonight.start if p.tonight else self.now
                usual["began", name] = p.begins
            for step in inside(p.tonight) if p.tonight else []:
                if step.name in self.past and step.parent and step.start is not None:
                    facts["waited", step.name] = step.lag
            for step in p.copy.values() if p.tonight else []:
                if step.name in self.past and (ready := self._ready(step)):
                    facts["waited", step.name] = self.now - ready
        usual |= {(what, at): Usual()(self.past[at], LAG) for what, at in facts if what == "waited"}
        for step, end in ends.items():
            known = self.seen.get(step.name)
            if known and known[1] != NEVER and (step.whole or step.waits or step in self.overdue):
                facts["took", step.name] = end - known[0]
                usual["took", step.name] = Usual()(self.past[step.name], SECONDS)
        return facts, usual

    def _ready(self, step: Step) -> float | None:
        """Since when a step that has not started could have."""
        around = [self.seen.get(s.name, (0, NEVER)) for s in (step.parent, *step.before) if s]
        waits = step.name in self.seen or step.name in self.silent or step.elsewhere or not step.parent
        if waits or any(end in (None, NEVER) for _, end in around[1:]) or around[0][1] is not None:
            return None
        return max(around[0][0], *(end for _, end in around[1:]), 0)

    def _why_never(self, p: Pipeline, asked: tuple[Pipeline, ...] = ()) -> Cause | None:
        """The failure in its own run, or in the runs it waits for."""
        if p.tonight and (causes := self.analysis.causes(p.tonight)):
            return causes[0]
        sources = {root(other).name: None for step in p.copy.values() for other in step.elsewhere}
        for source in (self.active[name] for name in sources):
            if source not in asked and (cause := self._why_never(source, (*asked, p))):
                return cause
        return None

    def _real(self, name: str) -> Step:
        """The span of tonight's run, or the pattern of a pipeline that has not started."""
        if name in self.active:
            return self.active[name].tonight or self.active[name].pattern
        same = self.analysis.night.named[name]
        tonight = [s for s in same if s.trace in self._traces and s.span["kind"] != "attempt"]
        found = next(iter(tonight or same))
        return found.parent if found.span["kind"] == "pod" else found  # Nobody knows a pod by its name.

    def _and_what_shows_them(self, found: list[Late]) -> list[Late]:
        """Dashboards, files and whoever gets them: as late as the last table they need."""
        late, usual = {x.node: x for x in found}, {}
        for p in self.active.values():
            usual |= {at: p.normal(at) for at in p.landings}
        queue = list(late)
        for at in queue:
            for child in self.analysis.children.get(at, []):
                if child in usual or self.analysis.graph.nodes[child]["stage"] != "output":
                    continue
                needs = self.analysis.parents[child]
                last = max((late[n] for n in needs if n in late), key=lambda x: x.expected)
                due = max(
                    x.due if (x := late.get(n)) else usual[n][1] for n in needs if n in late or n in usual
                )
                known = max(
                    x.usual if (x := late.get(n)) else usual[n][0] for n in needs if n in late or n in usual
                )
                if last.expected > due:
                    if child not in late:
                        queue.append(child)
                    late[child] = replace(last, node=child, usual=known, due=due)
        return sorted(late.values(), key=lambda x: x.usual)
