"""Which days, hours or months a pipeline left out, and which tables still lack them.

A last run that went well hides a day that never ran. What was promised comes from the pipeline's own runs:
one that handles day after day should have had the days in between too.
"""

from calendar import monthrange
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from itertools import pairwise
from statistics import mode
from typing import Any

from .graph import Graph, parse_time

ENOUGH_PERIODS = 5
DAY = timedelta(days=1)
MONTH = (28 * DAY, 31 * DAY)


def find_gaps(summaries: Iterable[dict[str, Any]], graph: Graph) -> list[dict[str, Any]]:
    """Per pipeline, the periods without a run and the tables that lack some, the most missed in front."""
    runs, had, lost, unclear = defaultdict(set), defaultdict(set), defaultdict(set), set()
    writes = defaultdict(set)
    for run in summaries:
        at = parse_time(run["data_from"]) if "data_from" in run else None
        if at:
            runs[run["name"]].add(at)
        for table in run["tables"]:
            writes[run["name"]].add(table["node"])
            if not at:  # Nobody knows which periods this run brought.
                unclear.add(table["node"])
            elif table["status"] == "ok":
                had[table["node"]].add(at)
            elif table["status"] in ("failed", "blocked"):
                lost[table["node"]].add(at)
    out = []
    for name, periods in runs.items():
        if not (rhythm := Rhythm.of(periods)):
            continue
        none, lacking = rhythm.left_out(), []
        known = {at for at in writes[name] - unclear if had[at] and at in graph.nodes}  # Others were dropped.
        for node in sorted(at for at in known if adds_up(graph.nodes[at])):
            first, last = max(min(had[node]), rhythm.periods[0]), max(had[node])
            if lacks := [at for at in sorted({*none, *lost[node]} - had[node]) if first < at < last]:
                lacking.append({"node": node, "lacks": [at.isoformat() for at in lacks]})
        if none or lacking:
            out.append({
                "pipeline": name, "every": rhythm.unit, "none": [at.isoformat() for at in none],
                "tables": lacking,
            })  # fmt: skip
    return sorted(out, key=lambda g: (-len(g["tables"]), -len(g["none"]), g["pipeline"]))


def adds_up(node: dict[str, Any]) -> bool:
    """Whether each run adds its own period. What is built anew every time gets a lost day back with the next
    run, and so may an incremental model.
    """
    if node.get("restricted") or node.get("materialized") or node["kind"] == "model":
        return node.get("materialized") == "snapshot"
    return "<date>" in node["id"] or node["stage"] != "output"


class Rhythm:
    """Periods that follow each other in steps of one length."""

    def __init__(self, periods: list[datetime], step: timedelta):
        self.periods, self.step = periods, step
        self.monthly = MONTH[0] <= step <= MONTH[1]
        self.unit = "month" if self.monthly else "day" if step >= DAY else "hour"

    @classmethod
    def of(cls, periods: set[datetime]) -> "Rhythm | None":
        """The rhythm they have now, or None when there is none to hold them to."""
        known = sorted(periods)
        gaps = [b - a for a, b in pairwise(known)]
        if len(known) < ENOUGH_PERIODS:
            return None
        step = mode(gaps)
        for i in reversed(range(2, len(gaps))):  # Three longer steps in a row were a rhythm of their own.
            if gaps[i] == gaps[i - 1] == gaps[i - 2] > step:
                known, gaps = known[i + 1 :], gaps[i + 1 :]
                break
        rhythm = cls(known, step)
        steady = sum(map(rhythm._is_step, gaps))
        return rhythm if steady >= ENOUGH_PERIODS - 1 and steady >= len(gaps) / 2 else None

    def _is_step(self, gap: timedelta) -> bool:
        if self.monthly:
            return MONTH[0] <= gap <= MONTH[1]
        return abs(gap - self.step) <= self.step / 10  # A day is 23 or 25 hours when the clock changes.

    def left_out(self) -> list[datetime]:
        """What is missing between the first and the last. Days of the week and hours that never come up, such
        as Sundays, were not promised.
        """
        days, hours = {p.weekday() for p in self.periods}, {p.hour for p in self.periods}
        out = []
        for a, b in pairwise(self.periods):
            count = 1
            while (at := self._after(a, count)) < b - self.step / 2:
                if self.step > DAY or (at.weekday() in days and at.hour in hours):
                    out.append(at)
                count += 1
        return out

    def _after(self, at: datetime, steps: int) -> datetime:
        if not self.monthly:
            return at + steps * self.step
        years, month = divmod(at.month - 1 + steps, 12)
        year, month = at.year + years, month + 1
        return at.replace(year=year, month=month, day=min(at.day, monthrange(year, month)[1]))
