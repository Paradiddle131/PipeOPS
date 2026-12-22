"""Learn what a task waits for when no tool reports it.

A task that asks a table, a bucket or a service again and again until something is there names no run. But the
same task of another pipeline ends shortly before it goes on, every time, and when that one ends later, the
wait takes longer. Two pipelines that only run at the same hour do not move together like that.
"""

import re
from bisect import bisect_right
from collections import defaultdict
from math import log
from operator import itemgetter
from statistics import median
from typing import Any

from .graph import parse_time

ENOUGH = 4  # different moments that ended a real wait. Runs that all went on at once tell as much as one.
REALLY = 0.1  # Shorter than this share of its longest wait means that everything was there already.
AT_THE_END = 0.25  # The other task ends in this last part of the wait,
ALMOST_ALWAYS = 0.9  # in this share of the runs.
TOUCHES = re.compile(r"\b(?:from|into|update) (\S+)$")

Span = dict[str, Any]


def learn(spans: dict[str, Span]) -> None:
    """Link every such wait to the task of another run that let it go on."""
    tables, pipeline, waits, tasks = defaultdict(set), {}, defaultdict(list), []
    for span in spans.values():
        parent = spans.get(span["parent"])
        pipeline[span["key"]] = span["step"].split("/")[0]
        if parent and span["kind"] == "query" and (named := TOUCHES.search(span["name"])):
            tables[parent["key"]].add(named[1])
        if not (span.get("start") and span.get("end") and span["status"] == "ok"):
            continue
        times = parse_time(span["start"]).timestamp(), parse_time(span["end"]).timestamp(), span
        if span["kind"] == "task":
            tasks.append(times)
        elif span["kind"] == "wait" and parent and parent["kind"] == "pipeline":
            if all(spans[x["key"]]["trace"] == span["trace"] for x in span["after"] if x["key"] in spans):
                waits[span["step"]].append(times)
    tasks.sort(key=itemgetter(1))
    ends = [end for _, end, _ in tasks]

    for step, runs in waits.items():
        longest = max(end - start for start, end, _ in runs)
        asked = set().union(*(tables[span["key"]] for *_, span in runs))
        seen: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
        real = [(start, end) for start, end, _ in runs if end - start > REALLY * longest]
        for start, end in real:
            during = tasks[bisect_right(ends, start) : bisect_right(ends, end)]
            last = {t["step"]: at for _, at, t in during if pipeline[t["key"]] != step.split("/")[0]}
            for name, at in last.items():
                seen[name].append((start, at, end))
        fits = {name: _distance(v) for name, v in seen.items() if _releases(v, len(real))}
        same_table = {t["step"] for *_, t in tasks if t["step"] in fits and tables[t["key"]] & asked}
        if fits:
            found = min(same_table or fits, key=fits.get)
            could = [(at, t["key"]) for _, at, t in tasks if t["step"] == found]
            for _, end, span in runs:
                if done := bisect_right(could, end, key=itemgetter(0)):
                    span["after"].append({"key": could[done - 1][1], "why": "data", "derived": True})


def _releases(seen: list[tuple[float, float, float]], runs: int) -> bool:
    before, after = [at - start for start, at, _ in seen], [end - at for _, at, end in seen]
    often = len({at for _, at, _ in seen}) >= ENOUGH and len(seen) >= ALMOST_ALWAYS * runs
    near = median((end - at) / (end - start) for start, at, end in seen) <= AT_THE_END
    return often and near and _spread(after) <= _spread(before) / 2


def _spread(values: list[float]) -> float:
    """How far off the middle seven out of ten are at most."""
    middle = median(values)
    return sorted(abs(v - middle) for v in values)[int(len(values) * 0.7)]


def _distance(seen: list[tuple[float, float, float]]) -> float:
    return sum(log(max(1e-3, (end - at) / (end - start))) for start, at, end in seen)
