"""Which writes gave a table a number of rows that does not fit what came before.

What fits is learned for each table: from its own past, or from the count of a table it is made of. The way
that was least wrong on the last writes is used, and a count is odd when it is much further off than that way
ever was. So a table that swings a lot may go on doing so, and one that only follows an odd table is not odd.
"""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from math import inf, log, sqrt
from statistics import mean, median

from .graph import Graph
from .replay import Night, Step

ENOUGH = 3  # writes to learn from, and guesses that were checked
JUDGED_BY = 14  # guesses
LEARNED_FROM = 7  # writes
LASTING = 4  # So many odd counts in a row are how it is now.
NEAREST = 8  # of the tables it is made of
MARGIN = 2.0  # times the worst guess so far
DAY = 86400.0
WEEK = 6.9 * DAY  # Before that nobody knows what a weekend looks like.

Guess = tuple["Table | None", float | None]  # What one way expects, and the table that it follows.


@dataclass
class Odd:
    usual: int
    follows: str | None  # The table whose count says what is usual. Without one its own past does.


def find_tables(night: Night, graph: Graph) -> "dict[str, Table]":
    """Every table with counts, and the nearest ones it is made of: past a view, which has none."""
    found, parents = {}, graph.parents()
    for at, steps in night.writers.items():
        last, redone = {}, []
        for step in (
            s for s in steps if s.span["status"] == "ok" and "rows" in s.span and "cut" not in s.span
        ):
            if (old := last.get(step.trace)) and old.name == step.name:
                redone.append((old, step))
            last[step.trace] = step
        if last:
            found[at] = Table(at, sorted(last.values(), key=lambda s: s.start), redone)
    for at, table in found.items():
        seen, queue = {at}, list(parents.get(at, []))
        for above in queue:
            if above not in seen and len(table.made_of) < NEAREST:
                seen.add(above)
                if above in found:
                    table.made_of.append(found[above])
                else:
                    queue += parents.get(above, [])
    return found


class Table:
    def __init__(self, at: str, writes: list[Step], redone: Iterable[tuple[Step, Step]] = ()):
        self.at, self.writes = at, writes
        self.redone = redone  # Writes that the same run did again, each with the one that took its place.
        self.made_of: list[Table] = []
        self.times = [s.start for s in writes]
        self.rows = [s.span["rows"] for s in writes]

    @cached_property
    def odd(self) -> dict[str, Odd]:
        """The odd ones, by run."""
        return self._odd(self.made_of)

    @cached_property
    def moved(self) -> dict[str, Odd]:
        """Those that don't fit its own past."""
        return self._odd([])

    def _odd(self, made_of: "list[Table]") -> dict[str, Odd]:
        found: dict[str, Odd] = {}
        good: list[int] = []  # An odd count teaches nothing, unless it stays.
        wrong: list[list[float | None]] = []  # by how much each way was, for the good ones
        theirs = [(table, [table._latest(t) for t in self.times]) for table in made_of]
        for i, step in enumerate(self.writes):
            guesses = self._guesses(good, i, theirs)
            worst, (above, usual) = _best(guesses, wrong[-JUDGED_BY:])
            rows = self.rows[i]
            known = self.times[i] - self.times[0] >= WEEK
            far = known and usual is not None and not _fits(rows, usual, worst)
            if far and any(table.had_moved(step.start) for table in made_of):  # It may follow that, or not.
                far = not any(_fits(rows, guess, worst) for _, guess in guesses)
            if far and (before := self._before(i, 7)) is not None:  # Weekends may be quiet.
                far = not _fits(rows, self.rows[before], worst)
            if far:
                found[step.trace] = Odd(round(max(usual, 0)), above and above.at)
                if i - (good[-1] if good else -1) == LASTING:
                    good += range(good[-1] + 1, i + 1)
            else:
                good.append(i)
                wrong.append([None if guess is None else off(rows, guess) for _, guess in guesses])
        return found

    def _guesses(
        self, good: list[int], i: int, theirs: "list[tuple[Table, list[int | None]]]"
    ) -> list[Guess]:
        """What each way expects of this write."""
        last = good[-LEARNED_FROM:]
        if len(last) < ENOUGH:
            return []
        rows = [self.rows[j] for j in last]
        added = [b - a for a, b in pairwise(rows)]
        out: list[Guess] = [(None, median(rows)), (None, rows[-1]), (None, rows[-1] + median(added))]
        for days in (1, 7):  # As many as at this time of an earlier day.
            j = self._before(i, days)
            out.append((None, self.rows[j] if j in good else None))
        for table, seen in theirs:
            above = [None if seen[j] is None else table.rows[seen[j]] + 1 for j in (*last, i)]
            if None in above:
                out += [(table, None)] * 2
                continue
            share = median(r / a for r, a in zip(rows, above, strict=False))
            more = median(r / a for r, a in zip(added, above[1:], strict=False))
            out += [(table, share * above[-1]), (table, rows[-1] + more * above[-1])]
        return out

    def _before(self, i: int, days: int) -> int | None:
        """Its write nearest to the same time of an earlier day."""
        then = self.times[i] - days * DAY
        after = bisect_right(self.times, then)
        j = min(range(max(after - 1, 0), after + 1), key=lambda j: abs(self.times[j] - then))
        return j if abs(self.times[j] - then) < days * DAY / 14 else None

    @cached_property
    def far(self) -> list[tuple[Step, Step]]:
        """Writes with far fewer rows than the same run brought when it was started again. More rows prove
        nothing: a load that only fetches what is new finds little the second time.
        """

        def thin(was: int, now: int) -> bool:
            return was < now and not _fits(was, now, 0)

        return [(old, new) for old, new in self.redone if thin(old.span["rows"], new.span["rows"])]

    @property
    def replaced(self) -> list[tuple[Step, Step]]:
        """Those that no table it is made of explains."""
        above = {old.trace for table in self.made_of for old, _ in table.far}
        return [(old, new) for old, new in self.far if old.trace not in above]

    def had_moved(self, time: float) -> bool:
        last = self._latest(time)
        return last is not None and self.writes[last].trace in self.moved

    def _latest(self, time: float) -> int | None:
        """Its last write at that time."""
        return i - 1 if (i := bisect_right(self.times, time)) else None


def _best(guesses: list[Guess], wrong: list[list[float | None]]) -> tuple[float, Guess]:
    """The way that was least wrong so far, and how wrong it was at worst."""
    best, found = (inf, inf), (inf, (None, None))
    for way, guess in enumerate(guesses):
        by = [w[way] for w in wrong if w and w[way] is not None]
        if len(by) >= ENOUGH and guess[1] is not None and (max(by), mean(by)) < best:
            best, found = (max(by), mean(by)), (max(by), guess)
    return found


def off(rows: float, usual: float) -> float:
    """As a factor, so that a tenth and ten times as many are equally far off."""
    return abs(log((rows + 1) / (max(usual, 0.0) + 1)))


def _fits(rows: int, guess: float | None, worst: float) -> bool:
    if guess is None:
        return False
    few = 0.05 + 1.5 / sqrt(max(guess, 0.0) + 1)  # A few rows more or less mean nothing in a small table.
    return off(rows, guess) <= MARGIN * worst + few
