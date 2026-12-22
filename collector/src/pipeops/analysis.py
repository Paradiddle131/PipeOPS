"""Answers about a run: what went wrong and why, what that holds up, what decided its length, what changed.

Each cause says how sure it is: `known` when a tool's own message names it, `likely` when what changed points
at it, `guess` when it is only the usual suspect.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from statistics import median
from typing import Any

from .graph import CARRIES, Graph
from .replay import Night, Replay, Step

# The first pattern that fits a message names the kind of failure.
MESSAGES = {
    "permission": r"permission denied|access denied|not authorized|unauthorized|forbidden|\b40[13]\b",
    "schema": r"(column|relation) .* does not exist|unrecognized name|not found: table|no such column"
    r"|unknown column|invalid identifier",
    "contract": r"enforced contract",
    "lost": r"server closed the connection|terminating connection|broken pipe"
    r"|connection (reset|already closed|has been closed)",
    "killed": r"sigkill|sigterm|oomkilled|evicted|\b137\b|zombie|heartbeat|pod .*(deleted|not found)",
    "data": r"got \d+ results?, configured to fail|invalid input syntax|out of range|overflow|cannot cast"
    r"|division by zero|duplicate key|violates",
    "unreachable": r"tim(ed|e) ?out|connection refused|max retries|\b50[234]\b|could not connect|unreachable"
    r"|did not answer|name or service not known|connection to server",
    "code": r"syntax error|compilation error|is ambiguous|must appear in the group by"
    r"|function .* does not exist",
}
MOVES = ("load", "delivery", "task", "attempt")  # Spans that bring data in or out, when they touch a table.
PAST_RUNS = 20
ENOUGH_RUNS = 3
MUCH_SLOWER = 1.25


@dataclass
class Cause:
    step: Step  # that failed
    kind: str
    sure: str
    node: str | None = None  # where it began
    column: str | None = None


@dataclass
class Change:
    step: Step
    what: str  # slower, queue, event, everything, retry, rows or code
    usual: float | None = None
    now: float | None = None
    added: float = 0.0  # Seconds it made the run longer, often less than it took longer itself.


class Normal:
    """What a number usually is. The spread is measured so that one odd run does not move it."""

    def __init__(self, values: list[float]):
        self.middle = median(values)
        self.spread = 1.4826 * median(abs(v - self.middle) for v in values)

    def exceeded_by(self, value: float) -> bool:
        return value > max(1.5 * self.middle, self.middle + 4 * self.spread, self.middle + 0.5)


def _queued(step: Step) -> float:
    return max(0.0, step.start - step.queued) if step.queued is not None else 0.0


def _waited(step: Step) -> float:
    return step.seconds if step.span["kind"] == "wait" else 0.0


class History:
    """What each step usually does, from the runs before."""

    def __init__(self, night: Night):
        self.steps: dict[str, list[Step]] = defaultdict(list)
        for step in night.steps.values():
            if step.start is not None and step.end is not None and not step.tried_again:
                self.steps[step.name].append(step)
        for steps in self.steps.values():
            steps.sort(key=lambda s: s.start)

    def before(self, step: Step, status: str | None = "ok") -> list[Step]:
        """The latest earlier runs of the same step, newest first."""
        found = []
        for other in reversed(self.steps[step.name]):
            if other.trace != step.trace and other.start < _began(step):
                if status is None or other.span["status"] == status:
                    found.append(other)
                    if len(found) == PAST_RUNS:
                        break
        return found


def _began(step: Step) -> float:
    """When it started, or when it should have."""
    for time in (step.start, step.queued, root(step).start, root(step).queued):
        if time is not None:
            return time
    return 0.0


def root(step: Step) -> Step:
    while step.parent:
        step = step.parent
    return step


def _inside(step: Step) -> list[Step]:
    found = [step]
    for s in found:
        found += s.children
    return found


def _tried_again(step: Step | None) -> bool:
    """An attempt counts only when it was the last one."""
    while step:
        if step.span["kind"] == "attempt":
            last = max(step.parent.children, key=_began)
            if step is not last:
                return True
        step = step.parent
    return False


def _tables(step: Step) -> set[str]:
    return set(step.span.get("writes") or step.span.get("checks") or [])


def _code(step: Step) -> str | None:
    return (step.span.get("attributes") or {}).get("dbt.code")


class Analysis:
    def __init__(self, traces: list[dict[str, Any]], graph: Graph):
        self.night, self.graph = Night(traces), graph
        self.history = History(self.night)
        self.parents = graph.parents()
        self.children: dict[str, list[str]] = defaultdict(list)
        for source, target in graph.edges:
            self.children[source].append(target)
        self.column_parents = defaultdict(set)
        for table, column, to, name, how in graph.column_edges:
            if how in CARRIES:
                self.column_parents[to, name].add((table, column))

    # why it failed

    def causes(self, run: Step) -> list[Cause]:
        """One per failure that no other failure explains, the one that started first in front."""
        failed = [s for s in _inside(run) if s.span["status"] == "failed"]
        around = {s.parent for s in failed}
        first = [s for s in failed if s not in around and not _tried_again(s)]
        first.sort(key=_began)
        broken = {at for s in first for at in _tables(s)}
        alone = [s for s in first if not self._above(_tables(s)) & (broken - _tables(s))]
        found: dict[tuple, Cause] = {}
        for cause in map(self._cause, alone):
            found.setdefault((cause.kind, cause.node or cause.step), cause)
        return list(found.values())

    def _above(self, tables: set[str]) -> set[str]:
        found, stack = set(), list(tables)
        while stack:
            for parent in self.parents.get(stack.pop(), []):
                if parent not in found:
                    found.add(parent)
                    stack.append(parent)
        return found

    def _is_raw(self, at: str) -> bool:
        return self.graph.nodes.get(at, {}).get("stage") == "raw"

    def _cause(self, step: Step) -> Cause:
        text = step.span.get("status_reason") or ""
        kind = next((k for k, p in MESSAGES.items() if re.search(p, text, re.I)), "unknown")
        own = next(iter(_tables(step)), None)
        if step.span["kind"] == "wait":
            return self._never_came(step)
        if kind in ("lost", "killed"):
            return Cause(step, kind, "known", own)
        if own and self._is_raw(own) and step.span["kind"] in MOVES:
            return Cause(step, kind, "guess" if kind == "unknown" else "known", own)
        if own is None:
            return Cause(step, kind, "guess")
        if kind == "permission" and (named := self._named(text, own)):
            return Cause(step, kind, "known", named)
        if changed := self._changed_code(step, own):
            certain = changed == own and kind in ("schema", "code", "contract")
            return Cause(step, "code", "known" if certain else "likely", changed)
        if kind == "code":
            return Cause(step, kind, "likely", own)
        column = self._column(step, text, own)
        raw = self._came_from(own, column)
        if len(raw) == 1:
            return Cause(step, kind, "likely", *raw[0])
        return Cause(step, kind, "guess", own, column)

    def _named(self, text: str, own: str) -> str | None:
        """The table a message is about, if it is one the failed step is built from."""
        words = {w.lower() for w in re.findall(r"[\w.]+", text)}
        named = [at for at in self._above({own}) if words & {at, at.split(".", 1)[-1], at.split(".")[-1]}]
        # A view passes on what is wrong with the table under it, and often has the same name.
        return min(named, key=lambda at: (len(self._above({at})), at), default=None)

    def _changed_code(self, step: Step, own: str) -> str | None:
        """The nearest table at or above this one whose code differs from its last good runs."""
        level, seen = [own], set()
        while level:
            for at in level:
                writer = self._writer(at, step)
                if writer and self._code_differs(writer):
                    return at
            seen |= set(level)
            level = sorted({p for at in level for p in self.parents.get(at, [])} - seen)
        return None

    def _writer(self, at: str, step: Step) -> Step | None:
        """The span that last wrote a table before this step ended."""
        until = step.end or root(step).end or float("inf")
        return next((s for s in reversed(self.night.writers[at]) if s.start <= until), None)

    def _code_differs(self, step: Step) -> bool:
        code, past = _code(step), [c for s in self.history.before(step)[:5] if (c := _code(s))]
        return bool(code and past and code not in past and len(set(past)) == 1)

    def _column(self, step: Step, text: str, own: str) -> str | None:
        """The column a message or the name of a test is about."""
        if gone := re.search(
            r"column \"?(?:\w+\.)?(\w+)\"? does not exist|unrecognized name: (\w+)", text, re.I
        ):
            return gone[1] or gone[2]
        about = [at for at in (own, *self.parents.get(own, [])) if at in self.graph.nodes]
        columns = {c["name"] for at in about for c in self.graph.nodes[at]["columns"]}
        words = set(re.findall(r"\w+", text))
        named = [
            c for c in columns if c in words or re.search(rf"(^|_){re.escape(c)}(_|$)", step.span["name"])
        ]
        return max(named, key=len, default=None)

    def _came_from(self, own: str, column: str | None) -> list[tuple[str, str | None]]:
        """The raw columns this one was copied from, or all raw tables above when nobody knows."""
        found, stack, seen = {}, [(own, column)], set()
        while stack:
            at = stack.pop(0)
            if at not in seen:
                seen.add(at)
                if self._is_raw(at[0]):
                    found.setdefault(*at)
                stack += sorted(self.column_parents.get(at, ()))
        return list(found.items()) or [(at, column) for at in self._above({own}) if self._is_raw(at)]

    def _never_came(self, step: Step) -> Cause:
        """A wait that ran out: blame what it waited for, in its own run if there was one."""
        waited_for = [root(s) for s in step.elsewhere]
        usual = [root(s) for past in self.history.before(step)[:5] for s in past.elsewhere]
        for past in {r.name: r for r in reversed(usual)}.values():
            since = [
                r
                for r in self.night.roots.values()
                if r.name == past.name and past.start < r.start <= step.end
            ]
            if not since:
                brought = [s for s in _inside(past) if s.span["kind"] in MOVES and s.span.get("writes")]
                return Cause(step, "missing", "likely", brought[0].span["writes"][0] if brought else None)
            waited_for.append(max(since, key=lambda r: r.start))
        for run in waited_for:
            if run.span["status"] != "ok" and (found := self.causes(run)):
                return found[0]
        return Cause(step, "missing", "guess")

    # what was different

    def changes(self, run: Step) -> list[Change]:
        """What was not as usual, the step that cost the run most time in front."""
        steps = [s for s in _inside(run) if s.seconds is not None and s is not run and not s.tried_again]
        usual = {s: past for s in steps if len(past := self.history.before(s)) >= ENOUGH_RUNS}
        own = [s for s in usual if not s.ran and s.span["kind"] != "wait" and s.span["status"] == "ok"]
        pace, path, out = self._pace(own, usual), self.night.slow_path(run), []
        length = self._again(run, {})

        def on_path(step: Step, why: str) -> float:
            return sum(p.end - p.start for p in path if p.step is step and p.why == why)

        for step in own:
            normal = Normal([p.seconds for p in usual[step]])
            if normal.exceeded_by(step.seconds / pace):
                added = length - self._again(run, {step: normal.middle * pace})
                out.append(Change(step, "slower", normal.middle, step.seconds, added))
        for step, past in usual.items():
            for why, wait in (("queue", _queued), ("event", _waited)):
                normal = Normal([wait(p) for p in past])
                if normal.exceeded_by(wait(step)):
                    added = min(wait(step) - normal.middle, on_path(step, why))
                    out.append(Change(step, why, normal.middle, wait(step), added))
        if pace > MUCH_SLOWER:
            all_usual = {s: s.seconds / pace for s in own}
            out.append(Change(run, "everything", 1.0, pace, length - self._again(run, all_usual)))
        worth = max(1.0, 0.03 * run.seconds)
        out = sorted((c for c in out if c.added >= worth), key=lambda c: -c.added)
        return out + self._retries(steps) + self._different_rows(usual) + self._new_code(steps)

    def _again(self, run: Step, seconds: dict[Step, float]) -> float:
        return Replay(seconds.get).finish(run)

    def _pace(self, own: list[Step], usual: dict[Step, list[Step]]) -> float:
        """How much slower than usual everything ran together. One slow step doesn't move it."""
        ratios = [s.seconds / m for s in own if (m := median(p.seconds for p in usual[s])) > 0]
        return max(1.0, median(ratios)) if len(ratios) >= 8 else 1.0

    def _retries(self, steps: list[Step]) -> list[Change]:
        tries = defaultdict(list)
        for step in steps:
            if step.span["kind"] == "attempt":
                tries[step.parent].append(step)
        return [
            Change(task, "retry", 1, len(tried), max(t.start for t in tried) - task.start)
            for task, tried in tries.items()
        ]

    def _different_rows(self, usual: dict[Step, list[Step]]) -> list[Change]:
        out = []
        for step, past in usual.items():
            rows = [p.span["rows"] for p in past if "rows" in p.span]
            if len(rows) >= ENOUGH_RUNS and step.span["status"] == "ok" and step.span.get("writes"):
                now = step.span.get("rows", 0)
                if now > 1.5 * max(rows) + 10 or now < min(rows) / 2 - 5:
                    out.append(Change(step, "rows", median(rows), now))
        return out

    def _new_code(self, steps: list[Step]) -> list[Change]:
        return [Change(s, "code") for s in steps if s.span.get("writes") and self._code_differs(s)]

    # what it holds up

    def held_up(self, cause: Cause) -> list[str]:
        """What stayed old because of this until the pipeline ran again, nearest first."""
        failed, run = cause.step, root(cause.step)
        began = _began(run)
        again = [s.start for s in self.history.steps[run.name] if s.start > began]
        until = min(again, default=float("inf"))
        failing = list(_tables(failed) or ({cause.node} if cause.node else ()))
        waiting = [at for s in self._stopped_with(failed) for at in s.span.get("writes", [])]
        found = dict.fromkeys(at for at in waiting if not self._written(at, began, until))
        queue = failing + list(found)
        for at in queue:
            for child in self.children.get(at, []):
                if child not in found and child not in failing and not self._written(child, began, until):
                    found[child] = None
                    queue.append(child)
        return [at for at in found if at not in failing]

    def _stopped_with(self, failed: Step) -> list[Step]:
        """The steps that come after this one, as the last good run of its pipeline had them."""
        usual = self.history.before(failed)[:1]
        found: dict[Step, None] = {}
        queue = [failed, *usual]
        for step in queue:
            if step in found:
                continue
            found[step] = None
            if step is not failed and step not in usual:
                queue += step.children
            around = step
            while around:  # What waits for a whole task waits for each of its parts.
                queue += self.night.released[around]
                around = around.parent
        return [s for s in found if s is not failed and s not in usual]

    def _written(self, at: str, since: float, until: float) -> bool:
        return any(since <= s.start < until and s.span["status"] == "ok" for s in self.night.writers[at])
