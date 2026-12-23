"""Put a value next to the same one of another day, and say where on the way the two part.

The same SQL makes both, so there are only four ways: other rows came in, rows stayed behind before some
table, a table used rows more than once, or it was not built again since. The rows in a value tell nothing
about those that stayed behind. So what tells the two values apart, such as the day, is put in terms of each
table on the way, and that table is asked for all its rows of that day. Where this cannot be done, the answer
says so.
"""

import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope

from . import origins
from .columns import EPHEMERAL, open_query, table_of
from .graph import ROWS, ConfigError
from .values import UNKNOWN, Hop, Trail, display, read, written
from .warehouse import CannotAsk

LISTED = 20  # Rows that stayed behind.
MOST_NAMED = 5000  # Fingerprints in one question.
NULL = "'null'"
Place = tuple[str, str]
Terms = dict[str, exp.Expression]  # Over the columns of one table, which is called t.


class NoOtherDay(ConfigError):
    """There is nothing to compare with."""


def compare(now: Trail, then: Trail, days: int | None) -> dict[str, Any]:
    """Follow the value `now` followed also for another day, with `then`, and put the two side by side."""
    asked = now.answer["asked"]
    other = other_day(now, days)
    try:
        then.follow(asked["table"], asked["column"], other, asked.get("through"))
    except ConfigError as error:
        raise NoOtherDay(str(error)) from None
    return Comparison(now, then).answer()


HOW = {
    "came_in": "came in from {table}",
    "lost": "never reached {table}",
    "left_out": "left out by {table}",
    "repeated": "used more than once by {table}",
    "not_built": "{table} not built again since",
}


def told(against: dict[str, Any]) -> list[str]:
    """What a terminal shows of it: for each place first this day, then the other."""
    lines = [f"against {against.get('value', 'the row')} of {', '.join(map(str, against['row'].values()))}"]
    for item in against["parted"]:
        rows, adds = item.get("rows"), item.get("adds")
        parts = ["{} and {} rows ".format(*rows)] if rows else []
        parts += [HOW[item["how"]].format(**item)]
        parts += [", adding {} and {}".format(*adds)] if adds else []
        lines.append("  " + "".join(parts))
    lines += [f"  not known: rows lost between {n['from']} and {n['table']}" for n in against["not_known"]]
    return lines


def other_day(trail: Trail, days: int | None) -> dict[str, str | None]:
    """The row of so many days earlier, or without `days` that of the last day before it."""
    at, row = trail.asked, {k: display(v) for k, v in trail.row.items()}
    if not (name := next((k for k, v in row.items() if _day(v)), None)):
        raise NoOtherDay(f"no day tells the rows of {at} apart")
    if days:
        return row | {name: (_day(row[name]) - timedelta(days)).isoformat() + row[name][10:]}
    day = trail.json(f"t.{origins.quoted(name, trail.project.dialect)}")
    earlier = f"{day} < {origins.literal(written(trail.row[name]), trail.project.dialect)}"
    same = trail.fits({k: v for k, v in row.items() if k != name})
    [[found]] = trail.ask(f"select max({day}) from {trail.relation(at)} as t where {earlier} and {same}")
    if read(found) is None:
        raise NoOtherDay(f"{at} has nothing before {row[name]}")
    return row | {name: display(read(found))}


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


@dataclass
class Stayed:
    """Rows that one of the two values could have had, and that the table made from theirs did not take."""

    there: int = 0
    behind: int = 0
    amount: Decimal | None = None  # What those that stayed behind hold.
    cells: list[dict[str, Any]] = field(default_factory=list)


class Comparison:
    """`now` is the value someone asked about, `then` the one next to it. Both were followed already."""

    def __init__(self, now: Trail, then: Trail):
        self.both, self.project = (now, then), now.project
        self.root, self.dialect = now.asked, now.project.dialect
        self.differ = {k for k in now.row if now.row[k] != then.row.get(k)}
        self.queries: dict[str, Scope | None] = {}
        self.terms: dict[str, Terms] = {self.root: {k: _of("t", k) for k in now.row}}
        found = dict.fromkeys(hop for trail in self.both for hop in trail.hops)
        self.every = sorted(found, key=lambda hop: -now.order.get(hop[0][0], -1))  # The value itself first.
        self.hops: list[tuple[Place, Place]] = []
        for to in dict.fromkeys(to for to, _ in self.every):
            self.hops += self.counted(to)

    def counted(self, to: Place) -> list[tuple[Place, Place]]:
        """What a column is made from. A row of a join stands for one row of each table, and those tables that
        only add something to it, such as the customer of an order, say nothing about how many there are.
        """
        if to[0] != self.root and to not in {place for _, place in self.hops}:
            return []  # Such a table is behind it.
        hops = [hop for hop in self.every if hop[0] == to]
        joined = [hop for hop in hops if hop[1][1] == ROWS]
        if len(joined) < 2:
            return hops

        most = max(joined, key=lambda hop: sum(len(t.hops[hop].rows) for t in self.both if hop in t.hops))
        return [hop for hop in hops if hop not in joined or hop == most]

    def answer(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        unsure: list[dict[str, str]] = []
        there: dict[str, list[int]] = {}
        for to, table in dict.fromkeys((to[0], place[0]) for to, place in self.hops):
            self.put(to, table)
            hops, column = self.largest(to, table), self.best(to, table)[1][1]
            found = [self.behind(i, to, table, column) for i in (0, 1)]
            if None in found:
                unsure.append({"table": to, "from": table})
            for how in found[0] if None not in found else ():
                pair = [f[how] for f in found]
                adds = [-self.worth(s, hops, i) for i, s in enumerate(pair)]
                item = self.item(how, to, table, [s.behind for s in pair], adds, pair[0].cells)
                if all(s.amount is not None or not s.behind for s in pair):
                    item["holds"] = [_text(s.amount or Decimal(0)) for s in pair]
                if self.is_said(table):
                    there[table] = [s.there for s in pair]
                elif how == "lost" and any(item.pop("adds", ())):
                    item["wider"] = True
                items.append(item)
            items.append(self.item("repeated", to, table, [h.again for h in hops], [h.twice for h in hops]))
        now_built = list(items)
        for table in dict.fromkeys(place[0] for trail in self.both for place in trail.behind):
            late = [-sum(v for p, v in t.behind.items() if p[0] == table) for t in self.both]
            items.append(self.item("not_built", table, None, None, [Decimal(n) for n in late]))
        came = self.came_in(there, now_built)
        items = [i for i in items if i.get("rows") != [0, 0]]
        items.sort(key=lambda i: self.both[0].order.get(i["table"], -1))
        then = self.both[1].answer
        out = {"id": then["id"], **{k: v for k, v in then["asked"].items() if k in ("row", "value")}}
        return out | {"steps": self.steps(), "parted": came + items, "not_known": unsure}

    def is_said(self, table: str) -> bool:
        """Can its rows be told to belong to one of the values, and not only to the same day?"""
        return self.terms.get(table, {}).keys() == self.terms[self.root].keys()

    def item(self, how: str, table: str, source: str | None, rows: Any, adds: list, cells: Any = ()) -> dict:
        out = {"how": how, "table": table, "from": source, "rows": rows, "cells": cells}
        hidden = (self.root, self.both[0].column) in self.both[0].personal
        if not hidden and not any(a.is_nan() for a in adds):
            out["adds"] = [_text(a) for a in adds]
        return {k: v for k, v in out.items() if v}

    def came_in(self, there: dict[str, list[int]], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What the tables gave at which the way ends."""
        made, out, total = {to[0] for to, _ in self.hops}, [], [Decimal(0), Decimal(0)]
        for table in dict.fromkeys(place[0] for _, place in self.hops if place[0] not in made):
            adds = [Decimal(0), Decimal(0)]
            for to in dict.fromkeys(to[0] for to, place in self.hops if place[0] == table):
                adds = [a + h.adds for a, h in zip(adds, self.largest(to, table), strict=True)]
            total = [t + a for t, a in zip(total, adds, strict=True)]
            for item in items:  # What was lost on the way did come in.
                if item["rows"] != [0, 0] and table in (above := self.sources(item["from"])):
                    alone = "adds" in item and len(above) == 1
                    lost = map(Decimal, item["adds"]) if alone else (UNKNOWN, UNKNOWN)
                    adds = [a - n for a, n in zip(adds, lost, strict=True)]
            used = [{k for (_, p), h in t.hops.items() if p[0] == table for k in h.rows} for t in self.both]
            whole = all(
                self.whole(t, place) for t in self.both for _, place in self.hops if place[0] == table
            )
            rows = there.get(table) or ([len(u) for u in used] if whole else None)
            out.append(self.item("came_in", table, None, rows, adds))
        for trail, found in zip(self.both, total, strict=True):
            now = _number(trail.value) + sum(trail.behind.values(), Decimal(0))
            if now.is_nan() or found.is_nan() or abs(now - found) > abs(now) / 1000:
                for item in out:  # They make the value in another way than by adding up.
                    item.pop("adds", None)
        return [item for item in out if "rows" in item or "adds" in item]

    def sources(self, table: str) -> set[str]:
        above = {place[0] for to, place in self.hops if to[0] == table}
        return set().union(*map(self.sources, above)) if above else {table}

    def steps(self) -> list[dict[str, Any]]:
        """How many rows of each column are in both values, and what they come to."""
        out = []
        for place in dict.fromkeys(place for _, place in self.every):
            if not all(self.whole(trail, place) for trail in self.both):
                continue
            rows = [
                {k: v for (_, p), h in t.hops.items() if p == place for k, v in h.rows.items()}
                for t in self.both
            ]
            step = {"table": place[0], "column": place[1], "rows": [len(r) for r in rows]}
            step["into"] = [list(to) for to, at in self.every if at == place]
            totals = [sum(r.values(), Decimal(0)) for r in rows]
            if self.adds_up(*place):
                step["totals"] = [_text(t) for t in totals]
            out.append(step)
        return out

    def adds_up(self, table: str, column: str) -> bool:
        """It holds numbers that may be shown."""
        found = [h.rows.values() for t in self.both for (_, p), h in t.hops.items() if p == (table, column)]
        amounts = [a for some in found for a in some]
        personal = (table, column) in self.both[0].personal
        return column != ROWS and not personal and bool(amounts) and not any(a.is_nan() for a in amounts)

    def whole(self, trail: Trail, place: Place) -> bool:
        """Were all rows followed that lead here?"""
        return all(to not in trail.partly and self.whole(trail, to) for to, at in trail.hops if at == place)

    # What stayed behind between two tables.

    def best(self, to: str, table: str) -> tuple[Place, Place]:
        """The columns that say most about the value, when several were taken along."""

        def size(hop: tuple[Place, Place]) -> Decimal:
            adds = sum(abs(t.hops[hop].adds) for t in self.both if hop in t.hops)
            return Decimal(-1) if Decimal(adds).is_nan() else Decimal(adds)

        return max((hop for hop in self.hops if (hop[0][0], hop[1][0]) == (to, table)), key=size)

    def largest(self, to: str, table: str) -> list[Hop]:
        best = self.best(to, table)
        return [t.hops[best] if best in t.hops else Hop() for t in self.both]

    def behind(self, i: int, to: str, table: str, column: str) -> dict[str, Stayed] | None:
        trail = self.both[i]
        if not self.differ <= self.terms.get(table, {}).keys() or not trail.relation(table):
            return None
        if any(to == b[0] and (b in trail.partly or not self.whole(trail, b)) for b, _ in trail.hops):
            return None
        used = self.used(trail, to, table)
        value = f"t.{self.quoted(column)}" if self.adds_up(table, column) else None
        many = any(
            h.most > 1 for t in self.both for (b, p), h in t.hops.items() if (b[0], p[0]) == (to, table)
        )
        try:
            if not many and to != self.root:
                return self.not_there(trail, to, table, value)
            if self.is_said(table):
                day = self.of_that_day(trail, table)
                found = self.not_taken(trail, table, day, used, used, value)
                return found and {"left_out": found}
            return self.not_joined(trail, to, table, used, value)
        except (CannotAsk, origins.CannotFollow, SqlglotError, ValueError) as error:
            print(f"pipeops: {table} into {to}: {error}", file=sys.stderr)
            return None

    def used(self, trail: Trail, to: str | None, table: str) -> set[str]:
        """The rows of a table that are in the value."""
        near = (h for (b, p), h in trail.hops.items() if p[0] == table and to in (None, b[0]))
        return {key for hop in near for key in hop.rows}

    def of_that_day(self, trail: Trail, table: str) -> str:
        """The rows of a table that belong to the row someone asked about."""
        types, tests = self.project.types.get(self.root, {}), []
        for name, term in self.terms[table].items():
            typed = self.typed(term, types.get(name))
            tests.append(f"{trail.json(typed)} = {self.literal(written(trail.row[name]))}")
        return " and ".join(tests)

    def not_taken(
        self, trail: Trail, table: str, those: str, taken: set[str], must: set[str], value: str | None
    ) -> Stayed | None:
        """The rows of `those` that are not among the ones `taken`. All of `must` have to be, or it was not
        put right in terms of this table."""
        if len(taken) > MOST_NAMED:
            return None
        about = trail.about(table)
        key = origins.fingerprint("t", about.identity, self.dialect)
        source = f"from {trail.relation(table)} as t where {those}"
        is_taken = self.among(key, taken)
        left = (
            trail.json(f"sum(case when {is_taken} then null else {value or 'null'} end)") if value else NULL
        )
        [[there, found, known, amount]] = trail.ask(
            f"select count(*), sum(case when {is_taken} then 1 else 0 end), "
            f"count(distinct case when {self.among(key, must)} then {key} end), {left} {source}"
        )
        if (known or 0) != len(must):
            return None
        stayed = Stayed(there, there - (found or 0), read(amount))
        if stayed.behind:
            names = [f"t.{self.quoted(n)}" for n in about.label]
            rows = f"{source} and not ({is_taken})"
            stayed.cells = self.listed(trail, about.label, names, value, rows)
        return stayed

    def not_there(self, trail: Trail, to: str, table: str, value: str | None) -> dict[str, Stayed] | None:
        """Rows of that day that are not in the next table, by what tells the rows of that one apart."""
        names, types = trail.key(to) or trail.about(to).identity, self.project.types.get(to, {})
        terms = self.over(to, table, {n: _of("t", n) for n in names})
        used = self.used(trail, None, to)
        if terms.keys() != set(names) or not trail.relation(to) or len(used) > MOST_NAMED:
            return None
        made = ", ".join(f"{self.typed(t, types.get(n))} as {self.quoted(n)}" for n, t in terms.items())
        columns = ", ".join(map(self.quoted, names))
        if trail.key(to):
            same = " and ".join(f"m.{self.quoted(n)} = h.{self.quoted(n)}" for n in names)
        else:
            same = " = ".join(origins.fingerprint(a, names, self.dialect) for a in "mh")
        key = origins.fingerprint("m", trail.about(to).identity, self.dialect)
        near = (
            f"with typed as (select {made}, {value or '0'} as _v from {trail.relation(table)} as t "
            f"where {self.of_that_day(trail, table)}), "
            f"here as (select {columns}, max(_v) as _v from typed group by {columns}), "
            f"made as (select distinct {columns}, {self.among(key, used)} as _used "
            f"from {trail.relation(to)} as m)"
        )
        joined = f"from here as h left join made as m on {same}"
        [[there, behind, found, amount]] = trail.ask(
            f"{near} select count(*), sum(case when m._used is null then 1 else 0 end), "
            f"sum(case when m._used then 1 else 0 end), "
            f"{trail.json('sum(case when m._used is null then h._v end)')} {joined}"
        )
        if (found or 0) != len(used):
            return None
        stayed = Stayed(there, behind or 0, read(amount) if value else None)
        if behind:
            shown = [n for n in names if (to, n) not in trail.personal and not n.startswith("_")]
            columns = [f"h.{self.quoted(n)}" for n in shown]
            rows = f"{joined} where m._used is null"
            stayed.cells = self.listed(trail, shown, columns, value and "h._v", rows, near)
        return {"lost": stayed}

    def not_joined(
        self, trail: Trail, to: str, table: str, used: set[str], value: str | None
    ) -> dict[str, Stayed] | None:
        """The same where only a part can be said, such as the day and not the country, which another table
        has: rows that this value read and left out, and rows of that day that no row of `to` has."""
        sql = next(iter(self.project.versions(to)), "")
        query, tables = origins.carry(sql, self.project, ROWS, to, trail.about)
        types = self.project.types.get(self.root, {})
        if (
            to != self.root
            or table not in tables
            or not set(tables) <= trail.graph.nodes.keys() - trail.above
        ):
            return None
        about, tests = trail.about(to), []
        for name in self.differ:
            typed = self.typed(self.terms[to][name], types.get(name))
            tests.append(f"{trail.json(typed)} = {self.literal(written(trail.row[name]))}")
        labels = [trail.json(f"t.{self.quoted(n)}") for n in about.label]
        rows = trail.ask(
            f"select {', '.join([origins.fingerprint('t', about.identity, self.dialect), *labels])} "
            f"from {trail.relation(to)} as t where {' and '.join(tests)} limit {MOST_NAMED}"
        )
        named = {key: dict(zip(about.label, map(read, values), strict=True)) for key, *values in rows}
        own, every = set(), set()
        for key, _, size, found in trail.ask(trail.for_rows(to, ROWS, query, named)):
            if size and found is None:
                return None
            read_by = {c["k"] for c, _ in origins.flatten(read(found)) if tables[int(c["t"])] == table}
            every |= read_by
            if named[key] == trail.row:
                own = read_by
        fingerprint = origins.fingerprint("t", trail.about(table).identity, self.dialect)
        mine = self.not_taken(trail, table, self.among(fingerprint, own), used, used, value)
        day = self.of_that_day(trail, table)
        others = self.not_taken(trail, table, day, every, every, value)
        return {"left_out": mine, "lost": others} if mine and others else None

    def worth(self, stayed: Stayed, hops: list[Hop], i: int) -> Decimal:
        """What the value would have more with the rows that stayed behind, going by those that are in it."""
        if not stayed.behind:
            return Decimal(0)
        if any(hop.adds.is_nan() for hop in hops):
            return UNKNOWN
        for hop in (hops[i], hops[1 - i]):
            size, per = Decimal(stayed.behind), Decimal(len(hop.rows))
            if stayed.amount is not None:
                size, per = stayed.amount, sum(hop.rows.values(), Decimal(0))
            if per and not per.is_nan():
                return size * (hop.adds - hop.twice) / per
        return UNKNOWN

    # Small pieces of SQL.

    def quoted(self, name: str) -> str:
        return origins.quoted(name, self.dialect)

    def literal(self, text: str) -> str:
        return origins.literal(text, self.dialect)

    def typed(self, term: exp.Expression, kind: str | None) -> str:
        text = term.sql(dialect=self.dialect)
        return origins.as_type(text, kind, self.dialect) if kind else text

    def among(self, key: str, keys: set[str]) -> str:
        return f"{key} in ({', '.join(map(self.literal, sorted(keys)))})" if keys else "false"

    def listed(
        self, trail: Trail, names: list[str], columns: list[str], value: str | None, rows: str, near: str = ""
    ) -> list[dict[str, Any]]:
        """A few of the rows, by what names them."""
        order = f"order by {', '.join(columns)}" if columns else ""
        shown = ", ".join([trail.json(value) if value else NULL, *map(trail.json, columns)])
        out = []
        for amount, *labels in trail.ask(f"{near} select {shown} {rows} {order} limit {LISTED}"):
            cell = {"row": {n: display(read(v)) for n, v in zip(names, labels, strict=True)}}
            out.append(cell | ({"value": display(read(amount))} if value and amount != "null" else {}))
        return out

    # What tells the two values apart, in terms of the columns of another table.

    def put(self, to: str, table: str) -> None:
        """What tells the two values apart, for the rows of `table`."""
        found = self.over(to, table, self.terms.get(to, {}))
        if len(found) > len(self.terms.get(table, {})):
            self.terms[table] = found

    def over(self, to: str, table: str, terms: Terms) -> Terms:
        """The same for expressions over any columns of `to`. Those that cannot be said are left out."""
        if to not in self.queries:
            sql = next(iter(self.project.versions(to)), None)
            try:
                columns = self.project.columns
                self.queries[to] = open_query(sql, self.dialect, columns, to) if sql else None
            except (SqlglotError, ValueError):
                self.queries[to] = None
        if not (scope := self.queries[to]):
            return {}
        ways = _ways(scope, self.best(to, table)[0][1], terms, lambda s: self.is_table(s, table), ())
        return {
            k: ways[0][k]
            for k in terms
            if ways and all(w.get(k) == ways[0].get(k) for w in ways) and k in ways[0]
        }

    def is_table(self, source: exp.Table | Scope, table: str) -> bool:
        if isinstance(source, exp.Table):
            return bool(source.name) and table_of(source) == table
        made = source.expression.parent
        name = made.alias if isinstance(made, exp.CTE) else ""
        return (
            name.startswith(EPHEMERAL) and self.project.ephemeral.get(name.removeprefix(EPHEMERAL)) == table
        )


def _ways(
    scope: Scope, column: str, terms: Terms, ends: Callable[[Any], bool], seen: tuple[int, ...]
) -> list[Terms]:
    """The terms over what this query gives, as they are for each table behind `column` at which it ends."""
    if id(scope) in seen:  # A recursive CTE.
        return []
    seen = (*seen, id(scope))
    names = [s.alias_or_name.lower() for s in scope.expression.selects]
    if scope.set_operation_scopes:
        out = []
        for part in scope.set_operation_scopes:
            own = dict(zip(names, (s.alias_or_name.lower() for s in part.expression.selects), strict=False))
            renamed = _each(terms, lambda c, own=own: _of("t", own.get(c.name.lower(), c.name)))
            out += _ways(part, own.get(column, column), renamed, ends, seen)
        return out
    made = {n: s.unalias() for n, s in zip(names, scope.expression.selects, strict=True)}
    here = _each(terms, lambda c: made.get(c.name.lower()))
    if column == ROWS or not (used := list(made[column].find_all(exp.Column))):
        left = {j.alias_or_name for j in scope.expression.args.get("joins") or [] if j.side == "LEFT"}
        behind = [(alias, ROWS) for alias in scope.selected_sources if alias not in left]
    else:
        behind = list(dict.fromkeys((c.table, c.name.lower()) for c in used))
    out = []
    for alias, name in behind:
        moved = _each(here, lambda c, alias=alias: _moved(scope, c, alias, ()))
        source = scope.sources.get(alias)
        if source is not None and ends(source):
            out.append(moved)
        elif isinstance(source, Scope) and not isinstance(source.expression, exp.UDTF):
            out += _ways(source, name, moved, ends, seen)
    return out


def _each(terms: Terms, say: Callable[[exp.Column], exp.Expression | None]) -> Terms:
    """Every term with its columns said in other words, without those where one has none."""
    out = {}
    for name, term in terms.items():
        root = exp.paren(term.copy())
        for column in list(root.find_all(exp.Column)):
            said = say(column)
            if said is None or said.find(exp.AggFunc, exp.Window, exp.Query):
                break
            column.replace(exp.paren(said.copy()) if isinstance(said, exp.Binary) else said.copy())
        else:
            out[name] = root.this
    return out


def _moved(
    scope: Scope, column: exp.Column, alias: str, tried: tuple[exp.Expression, ...]
) -> exp.Expression | None:
    """A column in terms of one table of a join. With `on d.day = s.sold_on`, the day is s.sold_on."""
    if column.table == alias:
        return _of("t", column.name)
    tried = (*tried, column)
    for other in _equals(scope, column):
        if other in tried or not other.find(exp.Column):
            continue
        if found := _each({"": other}, lambda c: _moved(scope, c, alias, tried)):
            return found[""]
    return None


def _equals(scope: Scope, column: exp.Column) -> Iterator[exp.Expression]:
    args = scope.expression.args
    tests = [args["where"].this] if args.get("where") else []
    tests += [on for join in args.get("joins") or [] if (on := join.args.get("on"))]
    for test in tests:
        for part in test.unnest().flatten() if isinstance(test.unnest(), exp.And) else [test]:
            if isinstance(part.unnest(), exp.EQ):
                one, two = part.unnest().this, part.unnest().expression
                yield from ([two] if one == column else [one] if two == column else [])


def _of(alias: str, name: str) -> exp.Expression:
    return exp.column(exp.to_identifier(name, quoted=True), table=alias)


def _number(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else UNKNOWN


def _text(number: Decimal) -> str:
    """Without what a division leaves behind."""
    short = round(number, 6).normalize()
    return f"{short:f}" if short else "0"
