"""Find a number that a chart added up over many rows: over all days, a month, a week, or since some day.

Many sums are tried, so one can fit by chance. How many would is worked out from how many are about as
large as the number and how exactly it was typed. A sum is told only when chance would hardly give one. Whole
tables are tried first and any first day last, so a number with few digits can still be a total that charts
often show.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from . import origins
from .adding import adds_up
from .values import PERSONAL, Over, Trail, display, read

CHANCE = Decimal("0.01")  # Sums that fit by chance, in one answer.
MOST_GROUPS = 5
WAYS = (1, 2, 3)  # All rows; a week, a month, a year, the last 7 or 30 days; since any day.
DAY = re.compile(r"date|timestamp.*|datetime", re.IGNORECASE)
TEXT = re.compile(r"text|string|(var)?char.*|character.*", re.IGNORECASE)
DAYS_BEFORE = {"bigquery": "date_sub({}, interval {} day)"}
START = {"bigquery": {"week": "date_trunc({}, isoweek)", "": "date_trunc({}, {})"}}

Range = tuple[Decimal, Decimal]


@dataclass(frozen=True)
class Total:
    table: str
    column: str
    row: tuple[tuple[str, str | None], ...]
    over: Over


@dataclass
class Totals:
    """What fits in the tables looked at, by the ways to add up."""

    hits: dict[int, list[Total]] = field(default_factory=lambda: defaultdict(list))
    chance: dict[int, Decimal] = field(default_factory=lambda: defaultdict(Decimal))

    def sure(self) -> tuple[list[Total], bool]:
        """Those that are hardly there by chance, and whether others were left out."""
        found: dict[Total, None] = {}
        chance = Decimal(0)
        for way in WAYS:
            chance += self.chance[way]
            if chance > CHANCE:
                return list(found), any(t not in found for w in WAYS for t in self.hits[w])
            found |= dict.fromkeys(self.hits[way])
        return list(found), False


def look(
    trail: Trail, at: str, types: dict[str, str], columns: list[str], numbers: list[Range], into: Totals,
    most: int,
) -> None:  # fmt: skip
    """Adds what fits in one table. `columns` are those with numbers that may be shown."""
    columns = [c for c in columns if adds_up(trail.project, at, c)]
    numbers = [(low, high) for low, high in numbers if low + high]
    if not columns or not numbers:
        return
    day, groups = _groups(trail, at, types)
    for way, chance, first, last, *rest in trail.ask(_sql(trail, at, day, groups, columns, numbers, most)):
        names, fits = rest[: len(groups)], rest[len(groups) :]
        if first == "chance":
            into.chance[way] += Decimal(str(chance))
            continue
        row = tuple((g, display(read(v))) for g, v in zip(groups, names, strict=True) if v is not None)
        over = Over(day, first, last) if day else Over()
        into.hits[way] += [Total(at, c, row, over) for c, fit in zip(columns, fits, strict=True) if fit]


def _groups(trail: Trail, at: str, types: dict[str, str]) -> tuple[str | None, list[str]]:
    """The day of its rows, and what a chart may split them by. Personal columns are neither."""
    key = trail.key(at)
    own = [c for c in trail.project.columns[at] if not c.startswith("_") and (at, c) not in trail.personal]
    own = [c for c in own if not PERSONAL.search(c)]  # Also one that only the catalog knows.
    days = sorted(
        (c for c in own if DAY.fullmatch(types.get(c, ""))), key=lambda c: types[c].lower() != "date"
    )
    if day := next((c for c in days if c in key), None):
        return day, [c for c in key if c in own and c != day][:MOST_GROUPS]
    texts = [c for c in own if TEXT.fullmatch(types.get(c, "")) and c not in key and not c.endswith("_id")]
    return next(iter(days), None), texts[:MOST_GROUPS]


def _sql(
    trail: Trail, at: str, day: str | None, groups: list[str], columns: list[str], numbers: list[Range],
    most: int,
) -> str:  # fmt: skip
    """One look at the table for all sums.

    Every row comes once for each way to split it: by nothing, by one of the groups, by all of them.
    """
    dialect, table = trail.project.dialect, trail.project.items[at]["relation_name"]

    def there(column: str) -> str:
        return f"t.{origins.quoted(column, dialect)}"

    def before(date: str, days: int) -> str:
        return DAYS_BEFORE.get(dialect, "({} - {})").format(date, days)

    def start(part: str) -> str:
        own = START.get(dialect, {})
        return own.get(part, own.get("", "date_trunc('{1}', {0})")).format("d", part)

    amounts = [f"{there(c)} as s{i}" for i, c in enumerate(columns)]
    names = [f"k{i}" for i in range(len(groups))]
    sums = [f"s{i}" for i in range(len(columns))]
    splits = [set(), *({i} for i in range(len(groups))), *([set(range(len(groups)))] if groups[1:] else [])]
    split = [
        f"case when g.n in ({', '.join(str(n) for n, some in enumerate(splits) if i in some)}) "
        f"then {trail.json(there(c))} end as k{i}"
        for i, c in enumerate(groups)
    ]
    when = origins.as_type(there(day), "date", dialect) if day else "cast('2000-01-01' as date)"
    by = ", ".join(["n", *names])
    added = [f"sum({s}) as {s}" for s in ["r", *sums]]
    since = [f"sum({s}) over (partition by {by} order by d desc rows unbounded preceding) as {s}"
             for s in ["r", *sums]]  # fmt: skip
    periods = [
        f"select {by}, 2 as way, min(d) as lo, max(d) as hi, {', '.join(added)} from days "
        f"group by {by}, {start(part)}"
        for part in ("week", "month", "year")
    ]
    fits, near = [], []
    for s in sums:
        fits.append(" or ".join(f"{s} between {low:f} and {high:f}" for low, high in numbers))
        for low, high in numbers:
            size = abs(low + high) / 2
            near.append(
                f"case when abs({s}) between {size / 2:f} and {size * 2:f} "
                f"then {(high - low) / size / Decimal('1.5'):.12f} else 0 end"
            )
    fit = " or ".join(fits)
    text = "string" if dialect == "bigquery" else "text"
    empty = [f"cast(null as {text})"] * len(names) + ["false"] * len(sums)
    listed = [*names, *(f"coalesce({f}, false)" for f in fits)]
    return f"""
        with base as (
          select {", ".join(["g.n", *split, f"{when} as d", *amounts])}
          from {table} as t
          cross join ({" union all ".join(f"select {n} as n" for n in range(len(splits)))}) as g
          {f"where {there(day)} is not null" if day else ""}),
        days as (select {by}, d, count(*) as r, {", ".join(f"sum({s}) as {s}" for s in sums)}
          from base group by {by}, d),
        placed as (select *, max(d) over () as z, max(d) over (partition by {by}) as hi,
          lag(d) over (partition by {by} order by d) as was from days),
        parts as (
          select {by}, case when was is null then 1
            when {" or ".join(f"(d > {before('z', n)} and was <= {before('z', n)})" for n in (7, 30))} then 2
            else 3 end as way, d as lo, hi, {", ".join(since)} from placed
          {"".join(f" union all {p}" for p in periods) if day else ""}),
        many as (select * from parts where r > 1),
        fitting as (select *, row_number() over (partition by way order by hi desc, lo, {by}) as nth
          from many where {fit})
        select way, cast(0 as numeric) as chance, cast(lo as {text}) as lo, cast(hi as {text}) as hi,
          {", ".join(listed)} from fitting where nth <= {most}
        union all
        select way, cast(sum({" + ".join(near)}) as numeric), 'chance', null, {", ".join(empty)}
        from many group by way"""
