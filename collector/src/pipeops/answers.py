"""Write what the analysis found into each run's file: short sentences, and the spans they are about.

It works on what the audience may see, so nothing it says can give away more than that.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import takewhile
from operator import itemgetter
from statistics import median
from typing import Any

from . import replies
from .again import plans
from .analysis import (
    ENOUGH_RUNS,
    PAST_RUNS,
    STILL,
    Analysis,
    Cause,
    Change,
    around,
    began_at,
    root,
    tables,
    tries,
)
from .carried import Flaw, carry
from .counts import Table, off
from .cut import Cut, find_cuts
from .gaps import find_gaps
from .graph import ROWS, Graph, iso, parse_time, spell
from .late import Late, find_late
from .problems import Failure, Problem, Spell, about, find_problems
from .replay import NEVER, Part, Step, idle
from .status import WHOLE
from .suspects import Suspects
from .timetable import Plan, not_coming

WAITS = {"event", "queue", "schedule", "again"}  # Nothing of the run works meanwhile.
LEAST_WAIT = 0.5  # Seconds.
SMALL = 0.03  # Parts of the slow path below this share of the run are folded together.
MOST_PARTS = 12
MOST_CHANGES = 8
MOST_SUSPECTS = 5
QUOTE = 300
HOST = re.compile(r"(?:[\w+]+://)?(?:[^/@]*@)?([\w.-]+)")

SAID = {  # With the table where it began, and without one.
    "unreachable": ("{table} could not be loaded: its source did not answer", "{step} got no answer"),
    "permission": ("No permission to read {table}", "{step} was refused access"),
    "schema": ("{missing} is gone from {table}, or has a new name", "{missing} does not exist"),
    "data": ("{table} has {rows} that {fail} a test", "{step} stopped on bad data"),
    "code": ("An error in the code of {table}", "An error in the code of {step}"),
    "contract": ("{table} no longer has the columns it promises", "{step} broke a contract"),
    "image": ("The image of {step} could not be loaded",) * 2,
    "killed": ("Worker stopped during {step}",) * 2,
    "locked": ("Database locked during {step}",) * 2,
    "lost": ("Database connection dropped during {step}",) * 2,
    "missing": (
        "{step} waits for {table}, which has not come",
        "{step} waits for something that has not come",
    ),
    "stopped": ("{step} was stopped by hand",) * 2,
    "unknown": ("{step} failed",) * 2,
}
LACKS = {"empty": ["all", "some"], "sample": ["some"]}  # An empty table leaves only samples of nothing.
TESTS = {  # What a table has when dbt's own tests complain, by the start of their names.
    "not_null": "{rows} without {column}",
    "unique": "more than one row with the same {column}",
    "accepted_values": "a new kind of {column}",
    "relationships": "{rows} whose {column} points at nothing",
}


def add_answers(
    traces: list[dict[str, Any]],
    graph: Graph,
    now: datetime,
    suspects: Suspects | None = None,
    timetable: dict[str, Plan] | None = None,
    earlier: Iterable[dict[str, Any]] = (),
) -> dict[str, list[dict[str, Any]]]:
    """Put `analysis` in every run and its first cause in the summary. Of `earlier` runs there are only the
    summaries, enough to tell which days are missing.

    Returns what the runs say together: the `problems`, what will probably be `late`, the `counts` of rows
    that look wrong, the `gaps` in what pipelines handled, what is built on those (`carried`), and what to
    run `again`. `answered` names people, so it goes in access.json.
    """
    analysis = Analysis(traces, graph, now.timestamp(), suspects)
    failures: list[Failure] = []
    timings: dict[Step, Timing] = {}
    for trace in traces:
        run = analysis.night.roots[trace["summary"]["id"]]
        if run.seconds is not None:
            timings[run] = _timing(analysis, run, "restricted" in trace["summary"])
            if timings[run].waited >= LEAST_WAIT:
                trace["summary"]["waited_s"] = round(timings[run].waited, 2)
    for trace in traces:
        run = analysis.night.roots[trace["summary"]["id"]]
        if answers := _answers(analysis, run, timings, failures):
            trace["analysis"] = answers
            if causes := answers.get("causes"):
                trace["summary"]["cause"] = {
                    k: v for k, v in causes[0].items() if k in ("text", "sure", "problem", "by_hand")
                }
    problems = find_problems(analysis, failures)
    told = {p.about.id: text for p in problems if (text := _silent(analysis, p))}
    for trace in traces:  # Whatever ran into it, it is the same story everywhere.
        for cause in trace.get("analysis", {}).get("causes", []):
            cause["text"] = told.get(cause["problem"], cause["text"])
        if cause := trace["summary"].get("cause"):
            cause["text"] = told.get(cause["problem"], cause["text"])
    gaps = find_gaps([*(t["summary"] for t in traces), *earlier], graph)
    timetable = timetable or {}
    planned = {name: plan.next.timestamp() for name, plan in timetable.items()}
    found = find_late(analysis, now.timestamp(), planned)
    late = {x.node: _late(graph, x, now.timestamp()) for x in found}
    late |= {x["node"]: x for x in not_coming(analysis, timetable, now)}
    cuts, warnings = find_cuts(analysis.night, graph), _warnings(analysis)
    left_out = {c.node: _cut(analysis, c) for c in cuts if not c.until}
    counts = [*left_out.values(), *(c for c in _counts(analysis) if c["node"] not in left_out)]
    carried = _carried(graph, *_flaws(analysis, counts, warnings, gaps, cuts))
    carried = [c for c in carried if analysis.reported(c["node"])]
    # What a test only warns of was let through on purpose.
    flaws, over, written = _flaws(analysis, counts, [], gaps, cuts)
    flaws += [flaw for some, _ in over for flaw in some]
    answered = replies.wrong(graph, graph.replies, flaws, written)
    return {
        "problems": [_problem(analysis, p) for p in problems],
        "late": sorted(late.values(), key=itemgetter("usual")),
        "counts": counts,
        "warnings": [w for w, _ in warnings],
        "gaps": gaps,
        "carried": carried,
        "again": plans(analysis, traces, problems, gaps, counts, carried),
        "answered": answered,
    }


@dataclass
class Timing:
    """What decided the length of a run, what its time went to, and how long nothing of it worked."""

    path: list[Part]
    spent: list[dict[str, Any]]
    waited: float


def _timing(analysis: Analysis, run: Step, restricted: bool) -> Timing:
    path = analysis.night.slow_path(run)
    found = spent(run, path)
    # Where steps are kept from the audience, one of them may have worked in a gap.
    waits = WAITS - {"schedule"} if restricted else WAITS
    return Timing(path, found, sum(x["seconds"] for x in found if x["what"] in waits))


def _answers(
    analysis: Analysis, run: Step, timings: dict[Step, Timing], failures: list[Failure]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    past = [max(0.0, p.seconds - timings[p].waited) for p in analysis.history.before(run) if p in timings]
    if len(past) >= ENOUGH_RUNS:
        out |= {"usual_s": round(median(past), 2), "past_runs": len(past)}
    causes = analysis.causes(run) if run.span["status"] != "ok" else []
    failures += [Failure(run, c) for c in causes]
    out["causes"] = [_cause(analysis, run, c) for c in causes]
    if run.span["status"] in ("failed", "blocked"):
        out["held_up"] = list(dict.fromkeys(at for c in causes for at in analysis.held_up(c)))
    if run.seconds:
        out["spent"] = timings[run].spent
        out["slow_path"] = [_part(run, *p) for p in folded(timings[run].path)]
        changes = analysis.changes(run)
        got_through = [c for c in changes if c.cause and c.step.span["status"] == "ok"]
        failures += [Failure(run, c.cause) for c in got_through]
        out["changes"] = [_change(analysis.graph, run, c) for c in changes[:MOST_CHANGES]]
    return {k: v for k, v in out.items() if v not in ([], None)}


def shown(step: Step) -> Step:
    """The span people know: the one that writes the table, not one of its tries or queries."""
    at = step
    while at.parent and not at.span.get("writes"):
        at = at.parent
    if at.span.get("writes"):
        step = at
    return step.parent if step.span["kind"] == "attempt" else step


def _where(run: Step, step: Step) -> dict[str, str]:
    step = shown(step)
    return {"span": step.span["id"]} | ({"trace": step.trace} if step.trace != run.trace else {})


def _cause(analysis: Analysis, run: Step, cause: Cause) -> dict[str, Any]:
    said = cause.said or cause.step
    where = {"span": said.span["id"]} | ({"trace": said.trace} if said.trace != run.trace else {})
    return {
        **where,
        "kind": cause.kind,
        **_why(analysis.graph, cause),
        "problem": about(cause).id,
        **({"by_hand": True} if cause.by_hand and cause.kind != "stopped" else {}),
        **_suspects(cause),
    }


def _suspects(cause: Cause) -> dict[str, list[str]]:
    return {"changes": cause.changes[:MOST_SUSPECTS]} if cause.changes else {}


def _why(graph: Graph, cause: Cause) -> dict[str, str]:
    said = {"node": cause.node, "quote": cause.quote[:QUOTE]}
    return {"sure": cause.sure, "text": sentence(graph, cause)} | {k: v for k, v in said.items() if v}


def sentence(graph: Graph, cause: Cause) -> str:
    span, node = shown(cause.step).span, graph.nodes.get(cause.node or "")
    said = SAID[cause.kind][0 if node else 1]
    if cause.changed:
        said = "Broken by a change to {table}"
    elif cause.kind == "data" and not span.get("checks"):
        said = SAID["data"][1]
    elif cause.column and cause.kind == "data":
        said = "{table} has " + _found(shown(cause.step), cause.column)
    elif cause.kind == "killed" and cause.said.span.get("tool") == "kubernetes":
        said = "The pod of {step} was stopped before it was done"
    elif cause.missing and not cause.column:  # A whole table.
        said = "{missing} does not exist"
    elif cause.kind == "schema" and cause.sure == "guess" and cause.node in span.get("writes", []):
        said = "{table} asks for {missing}, which is not there"
    return said.format(
        table=node["name"] if node else span["name"],
        step=span["name"],
        rows=_rows(span),
        fail=_fail(span),
        missing=cause.missing or "A column",
    )


def _rows(test: dict[str, Any]) -> str:
    failures = test.get("failures")
    return f"{failures} row{'s' if failures != 1 else ''}" if failures else "rows"


def _fail(test: dict[str, Any]) -> str:
    return "fails" if test.get("failures") == 1 else "fail"


def _found(test: Step, column: str | None) -> str:
    """What a test does not want to see."""
    known = (text for start, text in TESTS.items() if test.span["name"].startswith(start))
    said = next(known, None) if column else None
    return (said or "{rows} that {fail} a test").format(
        rows=_rows(test.span), fail=_fail(test.span), column=column
    )


def _silent(analysis: Analysis, problem: Problem) -> str | None:
    """What does not answer or lets nobody in, when that stopped more than one step."""
    what = problem.about
    if not what.who or len({f.cause.step.name for f in problem.spells[0].failures}) < 2:
        return None
    who = _named(analysis.graph, what.who)
    return f"{who} {'did not answer' if what.kind == 'unreachable' else 'was refused access'}"


def _problem(analysis: Analysis, problem: Problem) -> dict[str, Any]:
    what, latest = problem.about, problem.spells[0]
    last = latest.failures[-1]
    said = last.cause.said or last.cause.step
    text = _silent(analysis, problem) or sentence(analysis.graph, last.cause)
    failed = dict.fromkeys(at for f in latest.failures for at in tables(f.cause.step))
    # Of a step that failed night after night, the last one says what is still held up.
    lasting = {f.cause.step.name: f.cause for f in latest.failures if f.run.span["status"] != "ok"}
    held = dict.fromkeys(at for c in lasting.values() for at in analysis.held_up(c) if at not in failed)
    return {
        "id": what.id, "kind": what.kind, "sure": last.cause.sure, "text": text,
        "trace": said.trace, "span": said.span["id"],
        "began": list(dict.fromkeys(f.cause.node for f in latest.failures if f.cause.node)),
        "failed": list(failed), "held_up": list(held), **_suspects(latest.failures[0].cause),
        "times": [_time(times) for times in problem.spells],
    }  # fmt: skip


def _named(graph: Graph, who: str) -> str:
    """A source by its name, when `pipeops.yml` says that this host is its address."""
    for node in graph.nodes.values():
        at = HOST.match(node.get("address") or node.get("url") or "")
        if at and at[1] == who and node["stage"] == "source":
            return node["name"]
    return re.sub(r"\.[\w-]+\.svc\b.*", "", who)  # Kubernetes adds where in the cluster it is.


def _time(times: Spell) -> dict[str, Any]:
    return {
        "since": iso(times.since),
        "last": iso(times.failures[-1].at),
        **({"over": iso(times.over)} if times.over < NEVER else {}),
        "runs": list(dict.fromkeys(f.run.trace for f in reversed(times.failures))),
    }


def spent(run: Step, path: list[Part]) -> list[dict[str, Any]]:
    """What the time of a run went to, the most first. Together it is the length of the run."""
    seconds: dict[str, float] = defaultdict(float)
    rests = idle(run)
    for part in path:
        rest = sum(max(0.0, min(part.end, end) - max(part.start, start)) for start, end in rests)
        its_own, what = root(part.step) is run, use(part)
        if rest:
            again = what == "retry" and its_own and not part.step.waits
            seconds["again" if again else what if its_own and what in WAITS else "event"] += rest
        # What this waited for elsewhere may have worked, but the run did something else meanwhile.
        seconds["beside" if what in WAITS or not its_own else what] += part.end - part.start - rest
    most_first = sorted(seconds.items(), key=lambda x: -x[1])
    return [{"what": what, "seconds": round(s, 2)} for what, s in most_first if s >= 0.005]


def use(part: Part) -> str:
    """What a stretch of the slow path went to, from the span it belongs to and what that is part of."""
    outer = around(part.step)
    kinds = {s.span["kind"] for s in outer}
    if any(began_at(t[0]) <= part.start < (t[-1].start or 0) for s in outer if len(t := tries(s)) > 1):
        return "retry"
    if part.why == "queue":
        return "queue"
    if part.step.waits:
        return "event"
    if "test" in kinds:
        return "test"
    if kinds & {"model", "seed", "snapshot"}:
        return "build"
    if kinds & {"load", "delivery"} or any(s.span.get("writes") for s in outer if s.whole):
        return "load"
    if kinds == {"pipeline"}:
        return "schedule"
    of = part.step.parent if part.step.span["kind"] == "wait" else part.step
    work = [c for c in of.ran if c.span["kind"] != "wait"]
    if work and part.start >= max(c.end for c in work):
        return "stop"
    if part.step.span["kind"] in ("wait", "pod") or work and part.end <= min(c.start for c in work):
        return "start"
    return "other"


def folded(parts: list[Part]) -> list[tuple[Part, int]]:
    """At most a dozen parts, each with how many steps it stands for. Together they still add up."""
    groups = [[Part(shown(p.step), p.start, p.end, p.why)] for p in parts]
    total = sum(p.end - p.start for p in parts)

    def length(group: list[Part]) -> float:
        return group[-1].end - group[0].start

    def alike(a: list[Part], b: list[Part], small: float) -> bool:
        if a[-1].step is b[0].step and a[-1].why == b[0].why and len(a) == len(b) == 1:
            return True
        return length(a) < small and length(b) < small and root(a[0].step) is root(b[0].step)

    small = 0.0
    while True:
        out: list[list[Part]] = []
        for group in groups:
            if out and alike(out[-1], group, small):
                if small == 0.0:
                    out[-1][-1].end = group[-1].end
                else:
                    out[-1] = out[-1] + group
            else:
                out.append(group)
        groups = out
        if small >= SMALL * total and len(groups) <= MOST_PARTS or small > total:
            break
        small = max(SMALL * total, small * 1.5)
    out = []
    for part, steps in map(_one, groups):
        if out and steps > 1 and out[-1][1] > 1 and out[-1][0].step is part.step:
            out[-1] = Part(part.step, out[-1][0].start, part.end), out[-1][1] + steps
        else:
            out.append((part, steps))
    return out


def _one(group: list[Part]) -> tuple[Part, int]:
    if len(group) == 1:
        return group[0], 1
    steps = list(dict.fromkeys(p.step for p in group if not p.why))
    above = [around(s) for s in steps or [group[0].step]]
    common = next(s for s in above[0] if all(s in a for a in above))
    return Part(common, group[0].start, group[-1].end), len(steps)


def _part(run: Step, part: Part, steps: int) -> dict[str, Any]:
    return {
        **_where(run, part.step), "start": iso(part.start), "end": iso(part.end),
        **({"why": part.why} if part.why else {}), **({"steps": steps} if steps > 1 else {}),
    }  # fmt: skip


def _change(graph: Graph, run: Step, change: Change) -> dict[str, Any]:
    numbers = {"usual": change.usual, "now": change.now, "added_s": change.added or None}
    follows = {"follows": change.follows} if change.follows else {}
    return {
        **_where(run, change.step), "what": change.what,
        **{k: round(v, 2) for k, v in numbers.items() if v is not None},
        **(_why(graph, change.cause) if change.cause else {}), **follows,
    }  # fmt: skip


def _counts(analysis: Analysis) -> list[dict[str, Any]]:
    """Tables whose last write left fewer or more rows than usual, or none, the furthest off in front."""
    out = []
    for at, table in analysis.counted.items():
        built = analysis.graph.nodes.get(at, {}).get("materialized") in WHOLE  # Others only add to it.
        if found := _odd_count(table, built):
            out.append({"node": at, **found})
    return sorted(out, key=lambda c: (-off(c["rows"], c.get("usual", c["rows"])), c["node"]))


def _odd_count(table: Table, built: bool) -> dict[str, Any] | None:
    last, rows = table.writes[-1], table.rows[-1]
    empty = built and rows == 0
    if last.trace not in table.odd and not empty:
        return None
    first, usual, follows = len(table.rows) - 1, None, None
    while first >= 0 and (table.writes[first].trace in table.odd or (empty and table.rows[first] == 0)):
        if odd := table.odd.get(table.writes[first].trace):
            usual, follows = odd.usual, odd.follows
        first -= 1
    if usual is None and first >= 0:
        usual = table.rows[first]
    return {
        "trace": last.trace, "span": shown(last).span["id"], "rows": rows,
        **({"usual": usual} if usual is not None else {}), **({"follows": follows} if follows else {}),
        "since": iso(table.writes[first + 1].start),
    }  # fmt: skip


def _cut(analysis: Analysis, cut: Cut) -> dict[str, Any]:
    table, last = analysis.counted.get(cut.node), cut.last
    before = [n for t, n in zip(table.times, table.rows, strict=True) if t < cut.since] if table else []
    return {
        "node": cut.node, "trace": last.trace, "span": shown(last).span["id"], "cut": cut.how,
        **({"rows": last.span["rows"]} if "rows" in last.span else {}),
        **({"usual": before[-1]} if before else {}), "since": iso(cut.since),
    }  # fmt: skip


def _carried(
    graph: Graph, flaws: list[Flaw], over: list[tuple[list[Flaw], dict]], written: dict[str, list[float]]
) -> list[dict[str, Any]]:
    """What is built on all of these."""
    found = {(c["node"], c["from"]): c for c in carry(graph, flaws, written)}
    wrong = {at for at, _ in found} | {flaw.node for flaw in flaws}
    for some, was in over:  # Put right since, but not in what was built on it.
        still = (c for c in carry(graph, some, written) if "cut" not in was or c["node"] not in wrong)
        found |= {(c["node"], c["from"]): c | was for c in still}
    return [found[key] for key in sorted(found)]


def _flaws(
    analysis: Analysis,
    counts: list[dict],
    warnings: list[tuple[dict, str | None]],
    gaps: list[dict],
    cuts: list[Cut],
) -> tuple[list[Flaw], list[tuple[list[Flaw], dict]], dict[str, list[float]]]:
    """What is wrong now, what was and is not any more, and when each table was written. A view shows what its
    tables hold now, however old it is."""
    written: dict[str, list[float]] = defaultdict(list)
    for step in analysis.night.steps.values():
        if step.span["status"] == "ok" and step.start:
            for at in step.span.get("writes", []):
                if analysis.graph.nodes.get(at, {}).get("materialized") != "view":
                    written[at].append(step.start)

    def since(found: dict) -> float | None:
        """When the rows came that a test found later, or that were counted."""
        seen = parse_time(found["since"]).timestamp() + 0.001  # It is told in whole milliseconds.
        return max((at for at in written[found["node"]] if at <= seen), default=None)

    flaws = [Flaw(t["node"], lacks=frozenset(t["lacks"])) for gap in gaps for t in gap["tables"]]
    for c in (c for c in counts if "cut" not in c):
        empty = frozenset(["all"] if c["rows"] == 0 else [])
        flaws.append(Flaw(c["node"], since=since(c), more=c["rows"] > c.get("usual", 0), lacks=empty))
    for w, column in warnings:
        twice = w["test"].startswith("unique")
        flaws.append(Flaw(w["node"], ROWS if twice or not column else column.lower(), since(w), twice))
    for times in written.values():
        times.sort()
    flaws += [Flaw(c.node, since=c.since, lacks=frozenset(LACKS[c.how])) for c in cuts if not c.until]
    over = []
    for how in LACKS:
        was = [c for c in cuts if c.until and c.how == how]
        then = frozenset(["then"])
        over.append(([Flaw(c.node, since=c.since, until=c.until, lacks=then) for c in was], {"cut": how}))
    for at, table in analysis.counted.items():
        if any(flaw.node == at for flaw in flaws):
            continue
        for old, new in table.replaced:
            was = {"rows": old.span["rows"], "now": new.span["rows"]}
            lacks = frozenset([] if was["rows"] else ["all"])
            over.append(([Flaw(at, since=old.start, until=new.start, lacks=lacks)], was))
    return flaws, over, written


def _warnings(analysis: Analysis) -> list[tuple[dict[str, Any], str | None]]:
    """Tests that let bad rows through the last time they ran, with the column, the most rows in front."""
    tests: dict[tuple[str, str], dict[str, Step]] = defaultdict(dict)
    for step in sorted(analysis.night.steps.values(), key=lambda s: s.start or 0):
        if step.span["kind"] == "test" and step.span["status"] in ("ok", "failed"):
            for at in step.span.get("checks", [])[:1]:
                tests[at, step.span["name"]][step.trace] = step
    out = []
    for (at, _), by_run in tests.items():
        *before, last = by_run.values()
        if not last.span.get("warned"):
            continue
        since = last
        for step in takewhile(lambda s: s.span.get("warned"), reversed(before)):
            since = step
        runs = [{"trace": s.trace, "rows": s.span.get("failures", 0)} for s in (*before, last)]
        column = analysis.column(last, "", at)
        found = {
            "node": at, "test": last.span["name"], "text": _found(last, column),
            "trace": last.trace, "span": last.span["id"], "since": iso(since.start),
            "runs": runs[-PAST_RUNS:],
        }  # fmt: skip
        out.append((found, column))
    return sorted(out, key=lambda w: (-w[0]["runs"][-1]["rows"], w[0]["node"], w[0]["test"]))


def _late(graph: Graph, late: Late, now: float) -> dict[str, Any]:
    waits = late.why and late.why[0] == "not started"
    times = {"usual": late.usual}
    if late.expected < NEVER:
        times |= {"earliest": late.earliest} if waits else {}
        times |= {} if waits else {k: getattr(late, k) for k in ("expected", "earliest", "latest")}
    sure = "likely" if late.chance >= 0.5 else "guess"
    if late.expected == NEVER or now > late.due:
        sure = "known"
    blamed = late.cause.step if late.cause else late.why[1] if late.why and not waits else None
    return {
        "node": late.node, **{k: iso(t) for k, t in times.items()},
        **({"trace": blamed.trace, "span": shown(blamed).span["id"]} if blamed else {}),
        "sure": sure, "text": _excuse(graph, late, now),
    }  # fmt: skip


def _excuse(graph: Graph, late: Late, now: float) -> str:
    if late.cause:
        again = ". It is trying again" if late.expected < NEVER else ""
        return sentence(graph, late.cause) + again
    if late.expected == NEVER:
        return "Something it needs failed"
    if not late.why:
        return "Many steps took a little longer than usual"
    what, step = late.why
    step, was = shown(step), spell(late.was)
    name = step.span["name"]
    if step.parent and step.span["kind"] in ("task", "command"):  # Every pipeline has a "dbt_build".
        name += f" of {root(step).span['name']}"
    usually = f", usually {spell(late.normally)}" if late.normally >= 1 else ""
    if what == "not started":
        return f"{name} should have started {spell(now - late.normally)} ago"
    if what == "began":
        return f"{name} started {spell(late.was - late.normally)} late"
    if what == "waited":
        return f"{name} {'waited' if step.start else 'has waited'} {was} to start{usually}"
    if step.span["status"] in STILL or step.end > now:
        return (
            f"{name} has {'waited' if step.waits else 'been running for'} {spell(now - step.start)}{usually}"
        )
    return f"{name} took {was}{usually}"
