"""What depends on what, column by column, where the SQL says so."""

from collections import defaultdict
from collections.abc import Collection
from heapq import heapify, heappop, heappush

from .graph import ROWS, Graph

Cell = tuple[str, str]  # A table, and one of its columns or its rows (`*`).
Uses = dict[Cell, set[Cell]]
UNREAD = ""  # Stands for the columns of a table where nobody knows which of them are used.


def uses(graph: Graph, more: bool = False) -> Uses:
    """By column, or by the rows (`*`) of a table, the columns made from it. Where the rows depend on it so
    does every column, and none is named. `more` is for rows too many, which a join repeats.
    """
    # Tables that are joined whole each bring the key, so it is there without one of them.
    keys = {(table, column, to) for table, column, to, name, how in graph.column_edges if how == "join"}
    made_of: dict[Cell, set[Cell]] = defaultdict(set)
    for table, column, to, name, _ in graph.column_edges:
        made_of[to, name].add((table, column))
    shared = {
        (to, name) for (to, name), origins in made_of.items()
        if len({table for table, _ in origins}) > 1 and all((*o, to) in keys for o in origins)
    }  # fmt: skip
    found: Uses = defaultdict(set)
    for table, column, to, name, how in graph.column_edges:
        found[table, column].add((to, name))
        # Without a match a row stays, but may not pass.
        if (name != ROWS or how == "filter" or more) and (to, name) not in shared:
            found[table, ROWS].add((to, name))
    read, linked = {e[2] for e in graph.column_edges}, {(e[0], e[2]) for e in graph.column_edges}
    for (source, target), edge in graph.edges.items():
        # A tool may name the columns of some of the tables that a dashboard shows.
        unsure = (source, target) not in linked or (source, ROWS, target) in graph.column_unsure
        whole = graph.nodes[target].get("stage") == "output" and unsure
        if whole or target not in read:
            found[source, UNREAD].add((target, ROWS))
        elif edge.get("restricted") or graph.nodes[source].get("restricted"):
            found[source, ROWS] |= {gap for gap in graph.column_gaps if gap[0] == target}
    for table, column, to in graph.column_unsure:
        if column != ROWS:
            found[table, column].add((to, ROWS))
    return found


def cells(used: Uses, start: dict[str, list[str]], without: Collection[str] = ()) -> dict[Cell, int]:
    """All that depends on these columns or rows by what `uses` says, and how many tables away each is.
    It does not go through the tables in `without`.
    """
    queue = [(column != ROWS, 0, at, column) for at, columns in start.items() for column in columns]
    heapify(queue)
    seen: dict[Cell, int] = {}
    while queue:  # Rows first, as they say more than columns.
        _, far, at, column = heappop(queue)
        if (at, column) in seen or (at, ROWS) in seen or at in without:
            continue
        seen[at, column] = far
        for to, name in used.get((at, column), set()) | used.get((at, UNREAD), set()):
            heappush(queue, (name != ROWS, far + 1, to, name))
    return seen


def tables(used: Uses, start: dict[str, list[str]]) -> list[str]:
    """The tables whose data depends on these columns or rows, these ones in front."""
    return list(dict.fromkeys(at for at, _ in cells(used, start)))
