"""Which change to the code a failed step can come from.

A merge right before a failure is rarely the reason: it may touch something else, or not be released yet.
A change is a suspect when runs took up its code after the step last went well, and when what it changed
reaches a column the step looks at.
"""

from collections.abc import Callable
from typing import Any

from .changes import FILLS, Codes
from .graph import ROWS, Graph, parse_time
from .reach import cells, uses
from .replay import Step

Change = dict[str, Any]
Wrote = Callable[[str, Step], Step | None]  # The span that last wrote a table before a step ended.


class Suspects:
    def __init__(self, changes: list[Change], codes: Codes, graph: Graph):
        self.used = uses(graph)
        self.versions: dict[str, list[tuple[float, str | None, str | None]]] = {}
        for (_, node), (old, new, at) in sorted(codes.items(), key=lambda c: c[1][2]):
            self.versions.setdefault(node, []).append((parse_time(at).timestamp(), old, new))
        self.landed: dict[str, list[tuple[float, Change, dict]]] = {}
        for change in sorted((c for c in changes if c["state"] == "merged"), key=lambda c: c["at"]):
            for touch in change.get("touches", []):
                if touch["how"] in (*FILLS, "removed"):
                    entry = (parse_time(change["at"]).timestamp(), change, touch)
                    self.landed.setdefault(touch["node"], []).append(entry)
        self.reached: dict[tuple[str, str], dict[tuple[str, str], int]] = {}

    def of(self, step: Step, good: Step, columns: dict[str, str | None], wrote: Wrote) -> list[tuple]:
        """Change and table, the nearest to the step first. `columns` are the tables it looks at, and the
        column where it is known."""
        found = []
        for at in self.landed:
            for landed, change, touch in self._taken_up(at, wrote(at, step), wrote(at, good)):
                if (steps := self._steps(change, touch, columns)) is not None:
                    found.append((steps, -landed, change["id"], at))
        best = {}
        for *_, change, at in sorted(found):
            best.setdefault(change, (change, at))
        return list(best.values())

    def explained(self, at: str, step: Step, good: Step, wrote: Wrote) -> bool:
        """Whether known commits are the whole reason that a table has other code than before."""
        now, before = wrote(at, step), wrote(at, good)
        versions = {code for _, *pair in self.versions.get(at, []) for code in pair}
        known = now and before and {_code(now), _code(before)} <= versions
        return bool(known) and all(t["sure"] == "known" for *_, t in self._taken_up(at, now, before))

    def _taken_up(self, at: str, now: Step | None, before: Step | None) -> list[tuple[float, Change, dict]]:
        """The changes to a table that came in between two runs, by the code each run had."""
        entries = self.landed.get(at, [])
        if not now or not before or now is before or now.start is None or before.start is None:
            return []
        new, old = (_code(s) for s in (now, before))
        if new and new == old:
            return []
        versions = [v for v in self.versions.get(at, []) if v[0] < now.start]
        # A release can carry many commits, and stay behind others. Without its code, only the time can tell.
        until = next((v[0] for v in reversed(versions) if new and v[2] == new), now.start)
        since = next((v[0] for v in reversed(versions) if old and v[2] == old and v[0] < until), None)
        if since is None:
            since = next((v[0] - 1 for v in versions if old and v[1] == old), before.start)
        return [e for e in entries if since < e[0] <= until]

    def _steps(self, change: Change, touch: dict, columns: dict[str, str | None]) -> int | None:
        """How many tables lie between what changed and what the step looks at, or None when it can't tell."""
        key = change["id"], touch["node"]
        if key not in self.reached:
            self.reached[key] = cells(self.used, {touch["node"]: touch.get("columns", [ROWS])})
        hits = [
            far for (at, column), far in self.reached[key].items()
            if at in columns and (column == ROWS or columns[at] in (None, column))
        ]  # fmt: skip
        return min(hits, default=None)


def _code(step: Step) -> str | None:
    return (step.span.get("attributes") or {}).get("dbt.code")
