"""What is wrong with the data of a table goes on into whatever is built on it, although every run went well.

`reach.cells` follows it through the SQL, so a dashboard that only uses good columns is left alone.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .graph import ROWS, Graph
from .reach import cells, uses


@dataclass(frozen=True)
class Flaw:
    node: str
    column: str = ROWS  # The one that holds bad values, or all rows.
    since: float | None = None  # What was built before has none of it.
    more: bool = False  # Rows too many.
    lacks: frozenset[str] = frozenset()  # The days, or "all" of an empty table.


def carry(graph: Graph, flaws: list[Flaw], built: dict[str, float]) -> list[dict[str, Any]]:
    """Per table, dashboard and file: the tables further up that something is wrong with, and which of its
    columns that touches. `built` is when each was last written.
    """
    used = {more: uses(graph, more) for more in {flaw.more for flaw in flaws}}
    reached = {}
    for flaw in flaws:
        before = {at for at, when in built.items() if flaw.since is not None and when < flaw.since}
        reached[flaw] = cells(used[flaw.more], {flaw.node: [flaw.column]}, before)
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


def _explains(one: Flaw, other: Flaw) -> bool:
    """An empty table leaves the next one empty, and a day that never came is missing there too."""
    return one.node != other.node and bool(other.lacks) and other.lacks <= one.lacks
