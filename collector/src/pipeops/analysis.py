"""Answers about a run: what went wrong and why, what that holds up, what decided its length, what changed.

Each cause says how sure it is: `known` when a tool's own message names it, `likely` when what changed points
at it, `guess` when it is only the usual suspect.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations
from statistics import median
from typing import Any

from .counts import find_tables, off
from .graph import CARRIES, Graph
from .replay import NEARBY, NEVER, Night, Part, Replay, Step
from .suspects import Suspects

# The first pattern that fits a message names the kind of failure.
MESSAGES = {
    "stopped": r"state was manually set to",
    "locked": r"set lock on file|database (table )?is locked|deadlock|lock (wait )?timeout|obtain lock"
    r"|due to concurrent update|concurrent(append|delete|write|transaction)\w*exception",
    # Snowflake says "does not exist or not authorized" of a table that is gone.
    "permission": r"permission denied|not permitted|access denied|(?<!exist or )not authorized|unauthorized"
    r"|forbidden|\b40[13]\b|authentication failed|login failed|invalid_grant"
    r"|(incorrect|invalid) (user ?name|password|credential|access token)"
    r"|reauthenticat|role \"[^\"]+\" does not exist",
    "schema": r"(column|relation) .* does not exist|unrecognized name|not found: table|no such column"
    r"|unknown column|invalid identifier|column .* not found in from clause|does not have a column named"
    r"|(table|object|view) .* does not exist|table_or_view_not_found|unresolved_column",
    "contract": r"enforced contract",
    "image": r"failed to pull|(err|error)imagepull|errimage|imagepullbackoff",
    "lost": r"server closed the connection|terminating connection|broken pipe"
    r"|connection (reset|already closed|has been closed)",
    "killed": r"sigkill|sigterm|oomkilled|evicted|\b137\b|zombie|heartbeat|deleted before"
    r"|pod .*(deleted|not found)|finished with state \w+, but .* is running",
    "data": r"got \d+ results?, configured to fail|invalid input syntax|out of range|overflow|cannot cast"
    r"|division by zero|divide by zero|duplicate key|violates|constraint failed|could not convert"
    r"|bad \w+ value|value .* is not recognized|cast_invalid_input",
    "unreachable": r"tim(ed|e) ?out|connection refused|max retries|\b50[234]\b|could not connect|unreachable"
    r"|did not answer|name or service not known|connection to server",
    "code": r"syntax error|compilation error|is ambiguous|must appear in the group by"
    r"|function .* does not exist|no function matches|has no attribute"
    r"|\b(type|key|name|attribute|import|modulenotfound)error\b",
}
GONE_TABLE = re.compile(
    r"(?:relation|table|object|view)(?: with name| or view)? [\"'`]*([\w.:-]+)[\"'`]*"
    r"(?: does not exist| was not found| cannot be found)",
    re.I,
)
GONE_COLUMN = re.compile(
    r"column \"?(?:\w+\.)?(\w+)\"? (?:does not exist|not found)|unrecognized name: (\w+)"
    r"|have a column named \"(\w+)\"|invalid identifier '(\w+)'",
    re.I,
)
# These say what the machines did. The others may quote the code or the data.
MACHINES = ("stopped", "locked", "permission", "image", "lost", "killed", "unreachable")
MOVES = ("load", "delivery", "task", "attempt")  # Spans that bring data in or out, when they touch a table.
STILL = ("queued", "running")
PAST_RUNS = 20
ENOUGH_RUNS = 3
MUCH_SLOWER = 1.25
MOST_AT_ONCE = 20
# Of 20 noisy nights this finds most steps that doubled, and 1 in 140 that did not.
LONG_ENOUGH, GROWN, MOSTLY = 9, 1.3, 0.4


@dataclass
class Cause:
    step: Step  # that failed: a task, or the model, test or load in it
    kind: str
    sure: str
    node: str | None = None  # where it began
    missing: str | None = None  # the column or table a message says is not there
    column: str | None = None  # that holds the bad data
    brought: str | None = None  # the raw table it may have come with, when nothing says so
    changed: bool = False  # whether its code did
    changes: list[str] = field(default_factory=list)  # that can have broken it, the nearest first
    by_hand: bool = False  # whether somebody stopped it, whatever else was wrong
    said: Step | None = None  # the span inside the step whose message explains it
    quote: str = ""


@dataclass
class Change:
    step: Step
    what: str  # slower, growing, queue, event, everything, retry, rows or code
    usual: float | None = None
    now: float | None = None
    added: float = 0.0  # Seconds it made the run longer, often less than it took longer itself.
    cause: "Cause | None" = None  # why the first tries failed
    follows: str | None = None  # the table whose count says what is usual


class Normal:
    """What a number usually is. The spread is measured so that one odd run does not move it."""

    def __init__(self, values: list[float]):
        self.middle = median(values)
        self.spread = 1.4826 * median(abs(v - self.middle) for v in values)

    def exceeded_by(self, value: float) -> bool:
        return value > max(1.5 * self.middle, self.middle + 4 * self.spread, self.middle + 0.5)


def grown(values: list[float]) -> tuple[float, float] | None:
    """What a number was in the oldest third of the runs and is in the latest, when it kept growing."""
    third = len(values) // 3
    was, now = median(values[:third] or [0]), median(values[-third:] or [0])
    if len(values) < LONG_ENOUGH or now < GROWN * was:
        return None
    pairs = list(combinations(values, 2))
    return (was, now) if sum((b > a) - (b < a) for a, b in pairs) >= MOSTLY * len(pairs) else None


def _queued(step: Step) -> float:
    return max(0.0, step.start - step.queued) if step.queued is not None else 0.0


def _waited(step: Step) -> float:
    return step.seconds if step.waits else 0.0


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
            if other.trace != step.trace and other.start < began_at(step):
                if status is None or other.span["status"] == status:
                    found.append(other)
                    if len(found) == PAST_RUNS:
                        break
        return found


def began_at(step: Step) -> float:
    """When it started, or when it should have."""
    for time in (step.start, step.queued, root(step).start, root(step).queued):
        if time is not None:
            return time
    return 0.0


def root(step: Step) -> Step:
    while step.parent:
        step = step.parent
    return step


def inside(step: Step) -> list[Step]:
    found = [step]
    for s in found:
        found += s.children
    return found


def around(step: Step) -> list[Step]:
    """The step and everything it is part of."""
    found = [step]
    while found[-1].parent:
        found.append(found[-1].parent)
    return found


def tries(task: Step) -> list[Step]:
    return sorted((c for c in task.children if c.span["kind"] == "attempt"), key=began_at)


def tried_again(step: Step) -> bool:
    """An attempt counts only when it was the last one."""
    return any(s.span["kind"] == "attempt" and s is not tries(s.parent)[-1] for s in around(step))


def _failed(step: Step) -> bool:
    """Also when someone marked it as success since: that repairs nothing."""
    return step.span["status"] == "failed" or step.span.get("by_hand") == "failed"


def _made_up_for(step: Step) -> bool:
    """Whether a later try of its task has ended. While that still runs, the last failure is all there is."""
    return any(
        later.span["status"] not in STILL
        for s in around(step)
        if s.span["kind"] == "attempt"
        for later in tries(s.parent)[tries(s.parent).index(s) + 1 :]
    )


def _piece(step: Step) -> Step:
    """The model, test, load or task a span is part of."""
    outer = around(step)
    known = [s for s in outer if s.span.get("writes") or s.span.get("checks") or s.waits]
    known += [s for s in outer if s.span["kind"] == "task"]
    found = next(iter(known), step)
    if found.span["kind"] == "wait":  # Airflow lets a task wait elsewhere, and that is a part of the task.
        found = next((s for s in reversed(around(found)) if s.span["kind"] in ("task", "wait")), found)
    return found


def tables(step: Step) -> list[str]:
    return step.span.get("writes") or step.span.get("checks") or []


def only_machines(text: str) -> str:
    """The lines about the machines, for readers who may not know what a step was working on."""
    kinds = {
        line: {k for k, way in MESSAGES.items() if re.search(way, line, re.I)} for line in text.splitlines()
    }
    return "\n".join(line for line, found in kinds.items() if found and found <= {*MACHINES})


def _message(leaves: list[Step], piece: Step) -> tuple[str, Step, str]:
    """What kind of failure the messages are about, which span says so, and the line that does."""
    spans = dict.fromkeys(s for leaf in reversed(leaves) for s in [leaf, *around(leaf)])
    spans = [s for s in spans if s in leaves or piece in around(s)]
    for step in spans:
        lines = [*step.span.get("status_reason", "").splitlines(), *step.span.get("log", {}).get("tail", [])]
        for kind, pattern in MESSAGES.items():
            if found := next((line for line in lines if re.search(pattern, line, re.I)), None):
                return kind, step, found.strip()
    said = next((s for s in spans if s.span.get("status_reason", "").strip()), leaves[-1])
    return "unknown", said, next(iter(said.span.get("status_reason", "").strip().splitlines()), "")


def _code(step: Step) -> str | None:
    return (step.span.get("attributes") or {}).get("dbt.code")


class Analysis:
    def __init__(
        self, traces: list[dict[str, Any]], graph: Graph, now: float = NEVER, suspects: Suspects | None = None
    ):
        self.night, self.graph, self.now, self.suspects = Night(traces), graph, now, suspects
        self.history = History(self.night)
        self.parents, self.counted = graph.parents(), find_tables(self.night, graph)
        self.children: dict[str, list[str]] = defaultdict(list)
        for source, target in graph.edges:
            self.children[source].append(target)
        self.column_parents = defaultdict(set)
        for table, column, to, name, how in graph.column_edges:
            if how in CARRIES:
                self.column_parents[to, name].add((table, column))

    # why it failed

    def causes(self, run: Step) -> list[Cause]:
        """One per failure that no other failure explains, the one that started first in front.

        Of a run that failed or is still trying, or of one try of a task that got through later.
        """
        early = tried_again(run)
        failed = [s for s in inside(run) if _failed(s) and (early or not _made_up_for(s))]
        outer = {a for s in failed for a in around(s)[1:]}
        pieces: dict[Step, list[Step]] = defaultdict(list)
        for step in sorted((s for s in failed if s not in outer), key=began_at):
            piece = _piece(step)
            got_over_it = piece.span["status"] == "ok" and not (early and piece is run.parent)
            got_over_it |= (
                piece.span.get("by_hand") == "deleted"
            )  # Whoever did it wants to hear no more of it.
            if not got_over_it:
                pieces[piece].append(step)
        broken = {at for piece in pieces for at in tables(piece)}
        found: dict[tuple, Cause] = {}
        for piece, leaves in pieces.items():
            own = set(tables(piece))
            if not self.above(own) & (broken - own):
                cause = self._cause(piece, *_message(leaves, piece))
                if cause.kind in ("unknown", "stopped") and not early:
                    cause = self._told_earlier(piece) or cause
                if any(
                    re.search(MESSAGES["stopped"], s.span.get("status_reason", "")) for s in around(piece)
                ):
                    cause = replace(cause, by_hand=True)
                found.setdefault((cause.kind, cause.node or cause.step), cause)
        for step in inside(run) if run.span["status"] == "running" else []:
            if self._overdue(step):
                cause = self._never_came(step)
                if not cause and any(r.span["status"] in STILL for r in self._waits_for(step)[0]):
                    continue  # Nothing is wrong yet: what it waits for is only late.
                cause = cause or Cause(step, "missing", "guess")
                found.setdefault((cause.kind, cause.node or cause.step), cause)
        return list(found.values())

    def _told_earlier(self, step: Step) -> Cause | None:
        """What an earlier try of a task said, when the last one gives no reason."""
        task = step.parent if step.span["kind"] == "attempt" else step
        for attempt in reversed(tries(task)[:-1]):
            for cause in self.causes(attempt)[:1]:
                if cause.kind not in ("unknown", "stopped"):
                    return replace(cause, sure="guess" if cause.sure == "guess" else "likely")
        return None

    def _overdue(self, step: Step) -> bool:
        """Whether it still waits, and for longer than in any other run."""
        if not step.waits or step.start is None or step.span["status"] not in STILL:
            return False
        others = [s.seconds for s in self.history.steps[step.name] if s.span["status"] == "ok"]
        return len(others) >= ENOUGH_RUNS and self.now - step.start > max(others)

    def above(self, tables: set[str]) -> set[str]:
        found, stack = set(), list(tables)
        while stack:
            for parent in self.parents.get(stack.pop(), []):
                if parent not in found:
                    found.add(parent)
                    stack.append(parent)
        return found

    def _is_raw(self, at: str) -> bool:
        return self.graph.nodes.get(at, {}).get("stage") == "raw"

    def _cause(self, step: Step, kind: str, said: Step, line: str) -> Cause:
        def cause(sure: str, node: str | None = None, **more: Any) -> Cause:
            return Cause(step, kind, sure, node, said=said, quote=line, **more)

        if step.waits and (kind in ("unknown", "stopped") or kind == "unreachable" and said is step):
            return self._never_came(step) or cause("known" if kind == "stopped" else "guess")

        own = tables(step)[0] if len(tables(step)) == 1 else None
        if kind in ("lost", "killed", "stopped", "locked"):
            return cause("known", own)
        if step.span["kind"] in MOVES and own and self._is_raw(own):
            return cause("guess" if kind == "unknown" else "known", own)
        gone = GONE_TABLE.search(line)
        if gone and kind == "schema" and not (own and self._changed_code(step, own) == own):
            return cause("known", self._called(gone[1]), missing=gone[1])
        if own is None:
            clear = kind in ("unreachable", "permission", "image")
            return cause("known" if clear else "guess" if kind == "unknown" else "likely")
        if kind == "permission" and (named := self._named(line, own)):
            return cause("known", named)
        changed, changes = self._changed_code(step, own), []
        if self.suspects and (good := next(iter(self.history.before(step)), None)):
            looked_at = {at: None for at in step.span.get("reads", [])} | {own: self.column(step, line, own)}
            if found := self.suspects.of(step, good, looked_at, self._writer):
                changed, changes = found[0][1], [change for change, _ in found]
            elif changed and self.suspects.explained(changed, step, good, self._writer):
                changed = None  # The code did change, but nothing that this step looks at.
        if changed:
            certain = changed == own and kind in ("schema", "code", "contract")
            by_code = cause("known" if certain else "likely", changed, changed=True, changes=changes)
            return replace(by_code, kind="code")
        if kind == "code":
            return cause("likely", own)
        gone = GONE_COLUMN.search(line)
        missing = gone and next(filter(None, gone.groups()))
        column = missing or self.column(step, line, own)
        raw = self._came_from(own, column)
        if len(raw) != 1:
            return cause("guess", own, missing=missing, column=column)
        if column is None:  # One table above is no proof: the step may as well stop on what it made itself.
            return cause("guess", own, brought=raw[0][0])
        return cause("likely", raw[0][0], missing=missing, column=raw[0][1])

    def _called(self, name: str) -> str | None:
        """The table a tool calls by the last parts of its address."""
        found = [at for at in self.graph.nodes if at == name or at.endswith("." + name)]
        return found[0] if len(found) == 1 else None

    def _named(self, text: str, own: str) -> str | None:
        """The table a message is about, if it is one the failed step is built from."""
        words = {w.lower() for w in re.findall(r"[\w.]+", text)}
        named = [at for at in self.above({own}) if words & {at, at.split(".", 1)[-1], at.split(".")[-1]}]
        # A view passes on what is wrong with the table under it, and often has the same name.
        return min(named, key=lambda at: (len(self.above({at})), at), default=None)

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
        """Whether no try of this run had the code that all of the last good runs had."""
        tonight = {_code(s) for s in self.night.named[step.name] if s.trace == step.trace}
        before = self.history.before(step)
        good = [s for s in before if root(s).span["status"] == "ok"] or before
        past = {c for s in good[:5] if (c := _code(s))}
        return len(past) == 1 and None not in tonight and not tonight & past

    def column(self, step: Step, text: str, own: str) -> str | None:
        """The column a message or the name of a test is about."""
        if gone := re.search(
            r"column \"?(?:\w+\.)?(\w+)\"? does not exist|unrecognized name: (\w+)", text, re.I
        ):
            return gone[1] or gone[2]
        about = [at for at in (own, *self.parents.get(own, [])) if at in self.graph.nodes]
        columns = {c["name"] for at in about for c in self.graph.nodes[at]["columns"]}
        words = set(re.findall(r"\w+", text))
        name = step.span["name"]
        for at in about:  # Tests are called after their table too, and its name can hold that of a column.
            name = name.replace((self.graph.nodes[at].get("dbt_id") or at).split(".")[-1], "")
        named = [c for c in columns if c in words or re.search(rf"(^|_){re.escape(c)}(_|$)", name)]
        return max(named, key=len, default=None)

    def _came_from(self, own: str, column: str | None) -> list[tuple[str, str | None]]:
        """The raw columns this one was copied from. When nobody knows: those of the same name, or all."""
        found, stack, seen = {}, [(own, column)], set()
        while stack:
            at = stack.pop(0)
            if at not in seen:
                seen.add(at)
                if self._is_raw(at[0]):
                    found.setdefault(*at)
                stack += sorted(self.column_parents.get(at, ()))
        above = [at for at in self.above({own}) if self._is_raw(at)]
        same = [at for at in above if any(c["name"] == column for c in self.graph.nodes[at]["columns"])]
        return list(found.items()) or [(at, column) for at in same or above]

    def _never_came(self, step: Step) -> Cause | None:
        """A wait that ran out or goes on: blame what it waits for, in its own run if there was one."""
        waited_for, missing = self._waits_for(step)
        if missing:
            return Cause(step, "missing", "likely", self._brings(missing[0]))
        for run in waited_for:
            if run.span["status"] != "ok" and (found := self.causes(run)):
                return found[0]
        return None

    def _waits_for(self, step: Step) -> tuple[list[Step], list[Step]]:
        """The runs that may release it, and an earlier run of each pipeline that did not start this time."""
        until = self.now if step.span["status"] in STILL else step.end
        there, missing = [root(s) for s in step.elsewhere], []
        usual = [root(s) for past in self.history.before(step)[:5] for s in past.elsewhere]
        for past in {r.name: r for r in reversed(usual)}.values():
            same = (r for r in self.night.roots.values() if r.name == past.name)
            since = [r for r in same if past.start < (r.start or 0) <= until]
            if since:
                there.append(max(since, key=lambda r: r.start))
            else:
                missing.append(past)
        return there, missing

    def _brings(self, run: Step) -> str | None:
        """The first table a run loads."""
        loads = [s for s in inside(run) if s.span["kind"] in MOVES and s.span.get("writes")]
        return loads[0].span["writes"][0] if loads else None

    # what was different

    def changes(self, run: Step) -> list[Change]:
        """What was not as usual, the step that cost the run most time in front."""
        ran = [s for s in inside(run) if s.seconds is not None and s is not run]
        steps = [s for s in ran if not s.tried_again]
        usual = {s: past for s in steps if len(past := self.history.before(s)) >= ENOUGH_RUNS}
        own = [s for s in usual if s.whole and not s.parent.whole and s.span["status"] == "ok"]
        pace, path, out = self._pace(own, usual), self.night.slow_path(run), []
        length, worth = self._again(run, {}), max(1.0, 0.03 * run.seconds)

        def on_path(step: Step, why: str) -> float:
            return sum(p.end - p.start for p in path if p.step is step and p.why == why)

        for step in own:
            normal = Normal([p.seconds for p in usual[step]])
            if normal.exceeded_by(step.seconds / pace):
                added = length - self._again(run, {step: normal.middle * pace})
                out.append(Change(step, "slower", normal.middle, step.seconds, added))
            elif more := grown([p.seconds for p in (*reversed(usual[step]), step)]):
                added = length - self._again(run, {step: more[0]})
                out.append(Change(step, "growing", *more, added))
        self._side_by_side(run, length, [c for c in out if c.added < worth <= c.now - c.usual])
        for step, past in usual.items():
            for why, wait in (("queue", _queued), ("event", _waited)):
                normal = Normal([wait(p) for p in past])
                if normal.exceeded_by(wait(step)):
                    added = min(wait(step) - normal.middle, on_path(step, why))
                    out.append(Change(step, why, normal.middle, wait(step), added))
        if pace > MUCH_SLOWER:
            all_usual = {s: s.seconds / pace for s in own}
            out.append(Change(run, "everything", 1.0, pace, length - self._again(run, all_usual)))
        out = sorted((c for c in out if c.added >= worth), key=lambda c: -c.added)
        return out + self._retries(ran, path) + self._odd_rows(run) + self._new_code(steps)

    def _side_by_side(self, run: Step, length: float, slow: list[Change]) -> None:
        """Steps that were slow at once hide each other: without one, the run still waits for the next."""
        slow = sorted(slow, key=lambda c: c.usual - c.now)[:MOST_AT_ONCE]
        usual = {c.step: c.usual for c in slow}
        shortest = self._again(run, usual)
        for change in slow if length > shortest else []:
            rest = {step: s for step, s in usual.items() if step is not change.step}
            change.added = self._again(run, rest) - shortest

    def _again(self, run: Step, seconds: dict[Step, float]) -> float:
        return Replay(seconds.get).finish(run)

    def _pace(self, own: list[Step], usual: dict[Step, list[Step]]) -> float:
        """How much slower than usual everything ran together. One slow step doesn't move it."""
        ratios = [s.seconds / m for s in own if (m := median(p.seconds for p in usual[s])) > 0]
        return max(1.0, median(ratios)) if len(ratios) >= 8 else 1.0

    def _retries(self, steps: list[Step], path: list[Part]) -> list[Change]:
        """Tasks that ran again. What failed answers for the time, not what only ran again with it."""
        again = {t: began_at(tries(t)[-1]) for t in steps if len(tries(t)) > 1}
        why = {t: next((c for one in tries(t)[:-1] for c in self.causes(one)), None) for t in again}
        lost = [p for p in path if any(t in again and p.start < again[t] for t in around(p.step))]
        out = []
        for task in sorted(again, key=lambda t: why[t] is None):
            mine = [p for p in lost if began_at(task) - NEARBY <= p.start < again[task]]
            lost = [p for p in lost if p not in mine]
            if mine or why[task]:
                added = sum(p.end - p.start for p in mine)
                out.append(Change(task, "retry", 1, len(tries(task)), added, why[task]))
        return out

    def _odd_rows(self, run: Step) -> list[Change]:
        """The furthest off in front."""
        found = {}
        for step in inside(run):
            for at in step.span.get("writes", []):
                table = self.counted.get(at)
                if table and (odd := table.odd.get(run.trace)) and step in table.writes:
                    found[step] = Change(step, "rows", odd.usual, step.span["rows"], follows=odd.follows)
        return sorted(found.values(), key=lambda c: -off(c.now, c.usual))

    def _new_code(self, steps: list[Step]) -> list[Change]:
        """Not on the first few runs, when a table that grows bit by bit was still being set up."""
        new = {s.name: s for s in steps if s.span.get("writes") and self._code_differs(s)}
        return [Change(s, "code") for s in new.values() if len(self.history.before(s)) >= ENOUGH_RUNS]

    # what it holds up

    def held_up(self, cause: Cause) -> list[str]:
        """What stayed old because of this until the pipeline ran again, nearest first."""
        failed, run = cause.step, root(cause.step)
        began = began_at(run)
        again = [s.start for s in self.history.steps[run.name] if s.start > began]
        until = min(again, default=float("inf"))
        failing = tables(failed) or ([cause.node] if cause.node else [])
        waiting = [at for s in self._stopped_with(failed) for at in s.span.get("writes", [])]
        found = dict.fromkeys(at for at in waiting if not self.written(at, began, until))
        queue = failing + list(found)
        for at in queue:
            for child in self.children.get(at, []):
                if child not in found and child not in failing and not self.written(child, began, until):
                    found[child] = None
                    queue.append(child)
        # What never came after it went well does not wait for it now. Perhaps it never went well.
        once = bool(self.history.before(failed))
        return [at for at in found if at not in failing and (self.reported(at) or not once)]

    def reported(self, at: str) -> bool:
        """Nobody can say of any other table what it waits for or what is in it."""
        node = self.graph.nodes.get(at, {})
        return node.get("status") != "unknown" or node["stage"] == "output" or bool(self.night.writers[at])

    def _stopped_with(self, failed: Step) -> list[Step]:
        """What came after this step the last times it went well. Once may not do: other steps fail too."""
        usual = self.history.before(failed)[:3]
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

    def written(self, at: str, since: float, until: float) -> bool:
        return any(since <= s.start < until and s.span["status"] == "ok" for s in self.night.writers[at])
