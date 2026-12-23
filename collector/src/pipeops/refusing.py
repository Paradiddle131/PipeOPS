"""Which rows a dbt test refuses, asked of the table as it is now.

dbt's own SQL gives back an empty column, or a value and how often it is there. This looks for the rows by the
rule instead, so that each can be named and followed. A rule about a personal column, or one that looks into
another table by itself, tells nothing.
"""

from dataclasses import dataclass
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from . import dbt, origins
from .finding import Hit
from .graph import ROWS
from .rules import TIMES, can_tell, plain, rule_of, where_of
from .text import Names
from .values import PERSONAL, Trail, display, read

MOST = 10  # Rows in one answer,
FURTHEST = 100  # and behind each other. Nobody reads on after that.
BESIDE = 3  # Values that the rule is about, next to a row.


class NotTold(Exception):
    """Closed, personal, unknown or not one of these rules. Whoever asks can't tell which."""


@dataclass
class Refused:
    hits: list[Hit]
    beside: list[dict[str, str | None]]  # For each, the values that the rule is about.
    times: list[int]
    all: int


def refused(trail: Trail, at: str, name: str, names: Names | None, skip: int = 0) -> Refused:
    """Rows of `at` that its test `name` does not want, `MOST` of them after the first `skip`."""
    test = _test(trail, at, name, names)
    dialect, items = trail.project.dialect, trail.project.items
    places = {item["unique_id"]: found for found, item in items.items()}
    others = [places.get(n) for n in test["depends_on"]["nodes"] if n != dbt.tested(test)]
    if any(o not in trail.graph.nodes or o in trail.above for o in others):
        raise NotTold
    [other, *_] = [*others, at]
    rule = rule_of(test, dialect, items[other].get("relation_name"))
    table = items[at].get("relation_name")
    if not rule or not table or not can_tell(test) or not trail.project.columns.get(at):
        raise NotTold
    known, about, where = trail.project.columns[at], trail.about(at), where_of(test)
    used = {*rule.columns, *(n for sql in [*rule.free, where] if sql for n in _columns(sql, dialect, known))}
    pointed = plain((test["test_metadata"].get("kwargs") or {}).get("field"))
    if not used <= set(known) or ({(at, n) for n in used} | {(other, pointed)}) & trail.personal:
        raise NotTold
    if any(PERSONAL.search(n) for n in used):  # Also one that only the catalog knows.
        raise NotTold

    beside = [c for c in dict.fromkeys([*rule.columns, *sorted(used)]) if c in known]
    if rule.empty:  # Without what names it, a row is known by whatever else is in it.
        beside = [c for c in known if c[0] != "_"] if rule.columns[0] in about.label else []
        beside = [c for c in beside if (at, c) not in trail.personal and not PERSONAL.search(c)]
    beside = [c for c in beside if c not in about.label][:BESIDE]

    def there(column: str) -> str:
        return f"t.{origins.quoted(column, dialect)}"

    inside = "x.*"
    if rule.alike:
        inside += f", count(*) over (partition by {_list(rule.alike, dialect)}) as {TIMES}"
    from_ = f"(select {inside} from {table} as x where {where or 'true'})" if where or rule.alike else table
    shown = [f"{trail.json(there(c))} as _v{i}" for i, c in enumerate([*about.label, *beside])]
    order = [f"{there(c)} as _o{i}" for i, c in enumerate([*rule.alike, *about.label])]
    ways = [f"_o{i}" + ("" if i < len(rule.alike) else " desc") for i in range(len(order))]
    key = origins.fingerprint("t", about.identity, dialect)
    one = ", ".join(["_key", *(f"_v{len(about.label) + i}" for i in range(len(beside)))])
    rows = trail.ask(
        f"with bad as (select {', '.join([f'{key} as _key', *shown, *order])} "
        f"from {from_} as t where {rule.fails}), "
        f"one as (select *, count(*) over (partition by {one}) as _times, "
        f"row_number() over (partition by {one}) as _nth from bad) "
        f"select _key, _times, count(*) over () as _all{''.join(f', _v{i}' for i in range(len(shown)))} "
        f"from one where _nth = 1 order by {', '.join([*ways, one])} limit {MOST} offset {skip}"
    )
    column = rule.columns[0] if len(rule.columns) == 1 and rule.columns[0] in known else ROWS
    out = Refused([], [], [], rows[0][2] if rows else 0)
    for row_key, times, _, *values in rows:
        said = [display(read(v)) for v in values]
        value = None if column == ROWS else "null"
        if value and not rule.empty:
            value = values[[*about.label, *beside].index(column)]
        label = tuple(zip(about.label, said, strict=False))
        out.hits.append(Hit(at, column, row_key, label, value))
        out.beside.append(dict(zip(beside, said[len(label) :], strict=True)))
        out.times.append(times)
    return out


def _test(trail: Trail, at: str, name: str, names: Names | None) -> dict[str, Any]:
    """By the name that this audience knows it by."""
    if at in trail.graph.nodes and at not in trail.above and (item := trail.project.items.get(at)):
        for test in trail.project.tests:
            if dbt.tested(test) == item["unique_id"]:
                if name == (names.cut(test["name"]) if names else test["name"]):
                    return test
    raise NotTold


def _columns(sql: str, dialect: str, known: list[str]) -> set[str]:
    """The columns a condition looks at, if it looks at nothing else. `address.email` is in `address`."""
    try:
        tree = parse_one(sql, dialect=dialect, into=exp.Condition)
    except SqlglotError as error:
        raise NotTold from error
    if tree.find(exp.Table, exp.Star, exp.Query):
        raise NotTold
    found = set()
    for column in tree.find_all(exp.Column):
        names = [part.name.lower() for part in column.parts]
        if not (here := next((n for n in names if n in known), None)):
            raise NotTold  # Perhaps the whole row.
        found |= {here, names[-1] if names[-1] in known else here}
    return found


def _list(names: list[str], dialect: str) -> str:
    return ", ".join(f"x.{origins.quoted(n, dialect)}" for n in names)
