"""What is wrong with the data of a table goes on into whatever is built on it, although every run went well.

`reach.cells` follows it through the SQL, so a dashboard that only uses good columns is left alone.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from math import inf
from typing import Any

from .graph import ROWS, Graph
from .reach import cells, uses


@dataclass(frozen=True)
class Flaw:
    node: str
    column: str = ROWS  # The one that holds bad values, or all rows.
    since: float | None = None  # What was built before has none of it.
    more: bool = False  # Rows too many.
    lacks: frozenset[str] = frozenset()  # The days, or "all" of an empty table, "some" of a sample.
    until: float | None = None  # When it was put right. What was built before still has it.


def carry(graph: Graph, flaws: list[Flaw], written: dict[str, list[float]]) -> list[dict[str, Any]]:
    """Per table, dashboard and file: the tables further up that something is wrong with, and which of its
    columns that touches. `written` is when each table was written, in order. A view has no such times.
    """
    used = {more: uses(graph, more) for more in {flaw.more for flaw in flaws}}
    reached = {}
    for flaw in flaws:
        start = {flaw.node: [flaw.column]}
        reached[flaw] = cells(used[flaw.more], start)
        if flaw.since is not None:
            near = {at for at, _ in reached[flaw]}
            ever, now = _built_on(graph, flaw, written, near)
            again = cells(used[flaw.more], start, near - ever)
            reached[flaw] = {cell: far for cell, far in again.items() if cell[0] in {*now, flaw.node}}
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for flaw, touched in reached.items():
        if any(_explains(other, flaw) and (flaw.node, ROWS) in reached[other] for other in flaws):
            continue
        for at, column in touched:
            if at != flaw.node:
                found[at, flaw.node].add(column)
    return [
        {"node": at, "from": origin} | ({} if ROWS in columns else {"columns": sorted(columns)})
        for (at, origin), columns in sorted(found.items())
    ]


def _built_on(
    graph: Graph, flaw: Flaw, written: dict[str, list[float]], near: set[str]
) -> tuple[set[str], set[str]]:
    """Which of these tables were ever built while it was wrong further up, and which have not been since."""
    parents, seen = graph.parents(), {}

    def had(at: str, when: float) -> bool:
        if at == flaw.node:
            return flaw.since <= when and (flaw.until is None or when < flaw.until)
        if at not in near:
            return False
        if times := written.get(at):
            if not (n := bisect_right(times, when)):
                return False
            when = times[n - 1]
        if (at, when) not in seen:
            seen[at, when] = False  # Ends a loop.
            seen[at, when] = any(had(parent, when) for parent in parents.get(at, []))
        return seen[at, when]

    now = {at for at in near if had(at, inf)}
    for at in near:
        for when in written.get(at, []):
            had(at, when)
    return {flaw.node} | {at for (at, _), it_had in seen.items() if it_had}, now


def _explains(one: Flaw, other: Flaw) -> bool:
    """An empty table leaves the next one empty, and a day that never came is missing there too."""
    return one.node != other.node and bool(other.lacks) and other.lacks <= one.lacks
