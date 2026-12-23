"""Find the row a number is in, for someone who only knows what they see: `10,599.03`, or a day.

Nothing that comes back holds a value of the warehouse, only which row and column fit.
"""

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from . import origins, totals
from .graph import ROWS
from .values import Over, Trail, display, read
from .warehouse import CannotAsk

MOST = 8
MOST_PER_TABLE = 3  # When it looks in many tables.
COUNTS = re.compile(
    r"(u?(tiny|small|big|huge)?int(eger)?\d*|(big)?(numeric|decimal)|double( precision)?|float\d*|real)"
    r"( ?\(.*\))?",
    re.IGNORECASE,
)
MONEY = re.compile(r"[€$£\s'\u00a0\u202f]|eur|usd|gbp")
TYPED = re.compile(r"([-\u2212(]?)([\d.,]*\d)(k|m|mln|b|bn)?(%?)\)?")
TIMES = {None: 1, "k": 10**3, "m": 10**6, "mln": 10**6, "b": 10**9, "bn": 10**9}
MONTHS = {
    name: number
    for number, names in enumerate(
        "jan feb mar|mrt apr may|mei jun jul aug sep oct|okt nov dec".split(), start=1
    )
    for name in names.split("|")
}

Range = tuple[Decimal, Decimal]


@dataclass(frozen=True)
class Hit:
    table: str
    column: str
    key: str  # The row's fingerprint. It could confirm a guess at a personal value, so it stays here.
    row: tuple[tuple[str, str | None], ...]
    value: str | None = None  # As JSON, where rows that share a fingerprint are told apart by it.
    over: Over | None = None  # It is the sum of all rows like this.


@dataclass
class Found:
    hits: list[Hit]
    more: bool = False
    silent: int = 0  # Tables that gave no answer.
    summed: bool = False  # Totals were looked for too,
    vague: bool = False  # and some that fit were left out, because that can be chance.


def ranges(typed: str) -> list[Range]:
    """The numbers that would be shown like this, rounded as it is. `10.599` is read in both ways."""
    if not (match := TYPED.fullmatch(MONEY.sub("", typed.lower()))):
        return []
    sign, digits, unit, percent = match.groups()
    found = set()
    for mark, group in (".,", ",."):
        whole, _, rest = digits.partition(mark)
        if re.fullmatch(rf"\d{{1,3}}(\{group}\d{{3}})+|\d+", whole) and re.fullmatch(r"\d*", rest):
            number = Decimal(f"{whole.replace(group, '')}.{rest or 0}") * TIMES[unit]
            near = Decimal(5).scaleb(-len(rest) - 1) * TIMES[unit]
            found |= {(number, near)} | ({(number / 100, near / 100)} if percent else set())
    return sorted((-n - near, -n + near) if sign else (n - near, n + near) for n, near in found)


def words(typed: str) -> list[str]:
    """`20 Dec NL` as it would stand in the columns that name a row: `-12-20` and `nl`."""
    found = re.findall(r"[^\s,]+", typed.lower())
    for i, word in enumerate(found):
        if month := MONTHS.get(word[:3]) if word.isalpha() else None:
            for j in (i - 1, i + 1):
                if 0 <= j < len(found) and re.fullmatch(r"[0-3]?\d(st|nd|rd|th)?\.?", found[j]):
                    day = int(re.match(r"\d+", found[j])[0])
                    return [*found[: min(i, j)], f"-{month:02}-{day:02}", *found[max(i, j) + 1 :]]
    return found


def find(trail: Trail, typed: str, within: str | None = None, column: str | None = None) -> Found:
    """Rows of `within`, a table or what is made from tables, or else of all tables people see numbers of."""
    tables = [at for at in places(trail, within) if column in (None, *trail.project.columns[at])]
    if (column is None and not typed.strip()) or not tables:
        return Found([])
    most = MOST if len(tables) == 1 else MOST_PER_TABLE
    found = Found([])
    for at in tables:
        try:
            tests = _tests(trail, at, typed, column, _types(trail, at))
            if within and (named := _named(trail, at, typed)):
                place = column or ROWS
                tests[place] = f"{tests[place]} or {named}" if place in tests else named
            hits = list(_look(trail, at, tests, most + 1)) if tests else []
        except (CannotAsk, origins.CannotFollow) as error:
            if len(tables) == 1:
                raise
            print(f"pipeops: {at}: {error}", file=sys.stderr)
            found.silent += 1
            continue
        found.more |= len(hits) > most
        found.hits += hits[:most]
        if len(found.hits) > MOST:
            return Found(found.hits[:MOST], True)
    return found


def find_totals(trail: Trail, typed: str, within: str | None = None, column: str | None = None) -> Found:
    """The same for a number that a chart added up over rows."""
    found, into, numbers = Found([], summed=True), totals.Totals(), ranges(typed)
    tables = [at for at in places(trail, within) if column in (None, *trail.project.columns[at])]
    for at in tables if numbers else []:
        try:
            types = _types(trail, at)
            keys = trail.key(at)
            columns = [n for n in _counts(types) if (n == column if column else n not in keys)]
            columns = [n for n in columns if (at, n) not in trail.personal]
            totals.look(trail, at, types, columns, numbers, into, MOST + 1)
        except (CannotAsk, origins.CannotFollow) as error:
            if len(tables) == 1:
                raise
            print(f"pipeops: {at}: {error}", file=sys.stderr)
            found.silent += 1
    sure, found.vague = into.sure()
    found.hits = [Hit(t.table, t.column, "", t.row, over=t.over) for t in sure[:MOST]]
    found.more = len(sure) > MOST
    return found


def places(trail: Trail, within: str | None) -> list[str]:
    """Tables that can be asked. One that is hidden is left out just like one that does not exist."""
    graph, items = trail.graph, trail.project.items
    if within in items:
        near = [within]
    elif within:
        near = _made_from(trail, within) if within in graph.nodes and within not in trail.above else []
    else:
        read = {source for source, _ in graph.edges}
        ends = [at for at in graph.nodes if at not in items]
        near = [t for at in ends if at not in trail.above for t in _made_from(trail, at)]
        near += [at for at in items if at not in read and items[at]["resource_type"] in ("model", "snapshot")]
    return [
        at
        for at in dict.fromkeys(near)
        if at in graph.nodes
        and at not in trail.above
        and trail.project.columns.get(at)
        and items[at].get("relation_name")
    ]


def _made_from(trail: Trail, at: str) -> list[str]:
    """The nearest tables behind a dashboard, a report or a file."""
    found, seen, stack = [], {at}, [at]
    while stack:
        for parent in sorted(set(trail.parents.get(stack.pop(), [])) - seen):
            seen.add(parent)
            (found if parent in trail.project.items else stack).append(parent)
    return found


def _look(trail: Trail, at: str, tests: dict[str, str], most: int) -> Iterator[Hit]:
    """The rows in which one of these tests holds, the newest first, and the column it is about."""
    dialect, about = trail.project.dialect, trail.about(at)
    names = [f"t.{origins.quoted(n, dialect)}" for n in about.label]
    key = origins.fingerprint("t", about.identity, dialect)
    fits = [f"coalesce({test}, false)" for test in tests.values()]
    rows = trail.ask(
        f"select {', '.join([key, *fits, *map(trail.json, names)])} "
        f"from {trail.project.items[at]['relation_name']} as t where {' or '.join(tests.values())} "
        f"order by {', '.join(f'{name} desc' for name in names) or 1} limit {most}"
    )
    for key, *values in rows:
        row = tuple(zip(about.label, map(display, map(read, values[len(tests) :])), strict=True))
        yield from (Hit(at, name, key, row) for name, fit in zip(tests, values, strict=False) if fit)


def _tests(trail: Trail, at: str, typed: str, column: str | None, types: dict[str, str]) -> dict[str, str]:
    """For each column in which the number may be, what has to hold. A personal one never confirms a guess."""
    if not (numbers := ranges(typed)):
        return {}
    keys, found = trail.key(at), {}
    for name in _counts(types):
        if (at, name) not in trail.personal and (name == column if column else name not in keys):
            there = f"t.{origins.quoted(name, trail.project.dialect)}"
            found[name] = " or ".join(f"{there} between {low:f} and {high:f}" for low, high in numbers)
    return found


def _named(trail: Trail, at: str, typed: str) -> str | None:
    """The row has these words in the columns that name it."""
    dialect = trail.project.dialect
    label = [f"t.{origins.quoted(n, dialect)}" for n in trail.about(at).label]
    names = [f"lower({origins.as_text(name, dialect)})" for name in label]
    if not names:
        return None
    if ranges(typed):  # A number has to be all of a name, because 12 is in every day of December.
        return " or ".join(f"{name} = {origins.literal(typed.strip(), dialect)}" for name in names)
    wanted = [origins.literal(word, dialect) for word in words(typed)]
    each = (" or ".join(f"strpos({name}, {word}) > 0" for name in names) for word in wanted)
    return " and ".join(f"({one})" for one in each) or "true"


def _types(trail: Trail, at: str) -> dict[str, str]:
    """Without dbt's catalog only the warehouse knows."""
    types: dict[str, Any] = trail.project.types.get(at) or {}
    if not types:
        item, dialect = trail.project.items[at], trail.project.dialect
        name = item.get("identifier") or item.get("alias") or item["name"]
        listed, here = "information_schema.columns", {"table_schema": item["schema"], "table_name": name}
        if dialect == "bigquery":  # Every dataset has its own.
            within = [origins.quoted(item[part], dialect) for part in ("database", "schema")]
            listed = ".".join([*within, "INFORMATION_SCHEMA.COLUMNS"])
        where = " and ".join(f"{k} = {origins.literal(v, dialect)}" for k, v in here.items())
        types = dict(trail.ask(f"select lower(column_name), data_type from {listed} where {where}"))
    return {n: types[n] for n in trail.project.columns[at] if n in types}


def _counts(types: dict[str, str]) -> list[str]:
    """The columns with numbers in them."""
    return [n for n, kind in types.items() if COUNTS.fullmatch(kind)]
