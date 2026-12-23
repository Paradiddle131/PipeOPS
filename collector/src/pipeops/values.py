"""Follow one value back to the rows it was made from, table by table, by running each model's SQL again.

`origins.carry` makes the SQL say which rows a value came from. This asks it for the rows that matter, from
the value down to the raw tables, and adds the run that filled each table and the version of its code. It runs
only when someone asks for a value: what it writes holds data, not metadata.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlglot.errors import SqlglotError

from . import history, origins
from .audience import above_clearance
from .columns import Project
from .graph import CARRIES, NUMBER, ROWS, ConfigError, Graph, find, parse_time
from .warehouse import Ask, CannotAsk

Cell = dict[str, Any]

SHOWN = 50  # Rows listed behind one value. The largest parts come first.
MOST_ADDED = (
    2000  # Rows in one total, and listed in each table behind it: what is wrong can be in a small one.
)
FEWEST = 5
LONGEST_VALUE = 200
MOST_TRIED = 12  # Late rows to try every mix of. Among more, one would fit by chance.
UNKNOWN = Decimal("NaN")  # Anything worked out with it is not known either.
MOST_TEXT = 20_000_000  # Characters of origins the warehouse may send for one value.
NOT_A_KEY = ("delete+insert", "insert_overwrite", "microbatch")  # Here unique_key names a group of rows.
KEEPS_ROWS = ("incremental", "snapshot")  # Rows of an earlier run stay, and nothing says which run it was.
SNAPSHOT_KEEPS = ("dbt_valid_to", "dbt_scd_id")  # dbt works these out from the versions it saw before.
PERSONAL = re.compile(
    r"(^|_)(e?mail|phone|mobile|iban|bsn|ssn|passport|birth|birthday|dob|street|address|ip"
    r"|(first|last|full|family|contact|customer|person|employee)_?name|surname)(_|$)",
    re.IGNORECASE,
)
PEOPLE = re.compile(  # A `name` in such a table is a person's.
    r"(^|_)(customer|client|person|people|contact|employee|candidate|applicant|patient|member|user|lead)s?(_|$)"
)
FIELD = re.compile(r"[<,]\s*(\w+)\s+[A-Z]", re.IGNORECASE)  # In `STRUCT<email STRING, city STRING>`.
LOADED = re.compile(r"load|sync|extract|ingest", re.IGNORECASE)


class TooMany(ConfigError):
    """More rows than anyone would follow."""


@dataclass(frozen=True)
class Over:
    """The rows a total adds up: all, or those of some days, the first and the last included."""

    column: str | None = None
    first: str | None = None
    last: str | None = None


@dataclass
class Hop:
    """What a column gave to a column of the next table, for one value. Also the rows that are not listed."""

    rows: dict[str, Decimal] = field(default_factory=dict)  # The amount in each row, by its fingerprint.
    most: int = 0  # Rows that made one row of the next table.
    adds: Decimal = Decimal(0)  # To the value in question.
    again: int = 0  # Rows used more than once,
    twice: Decimal = Decimal(0)  # and what that added.


class Trail:
    """One walk from a value to its sources. `clearance` is that of the people who will read the result."""

    def __init__(
        self,
        project: Project,
        graph: Graph,
        ask: Ask,
        clearance: str,
        traces: Iterable[dict[str, Any]] = (),
        repo: Path | None = None,
    ):
        self.project, self.graph, self.ask, self.repo = project, graph, ask, repo
        self.above = above_clearance(graph, clearance)
        self.parents = graph.parents()
        self.personal = personal_columns(graph)
        self.order = {at: i for i, at in enumerate(project.items)}  # Parents first.
        self.writers = _writers(traces)
        self.known: dict[str, origins.Table] = {}
        self.built_at: datetime | None = None  # When the table with the value in question was made.
        self.scale: dict[int, Decimal] = defaultdict(Decimal)  # What it gains with one more of this cell.
        self.late: list[tuple[Cell, Decimal]] = []  # Rows loaded since, and what each of them adds to it.
        self.cells: dict[tuple[str, str, str], Cell] = {}
        self.steps: dict[tuple[str, str], dict[str, Any]] = {}
        self.waiting: dict[tuple[str, str], dict[str, Cell]] = defaultdict(dict)
        self.row: dict[str, Any] = {}  # What names the row in question, as the warehouse holds it.
        self.hops: dict[tuple[tuple[str, str], tuple[str, str]], Hop] = defaultdict(Hop)
        self.partly: set[tuple[str, str]] = set()  # Not all its rows were followed further.
        self.total = False  # Many rows were asked about.
        self.behind: dict[tuple[str, str], Decimal] = defaultdict(Decimal)  # What the value misses of now.

    def follow(
        self, reference: str, column: str, where: dict[str, str | None], through: str | None = None
    ) -> dict[str, Any]:
        at, found = self.table(reference, column)
        if through in self.above:
            raise ConfigError(f"{through} is above the clearance of those who will read this")
        if unknown := where.keys() - set(self.project.columns[at]):
            raise ConfigError(f"{at} has no column {', '.join(sorted(unknown))}")
        return self.walk(at, column, self.fits(where), through or found)

    def fits(self, where: dict[str, str | None]) -> str:
        """The row of `t` in which these columns read like this, as somebody writes it or as we show it."""
        dialect, tests = self.project.dialect, ["true"]
        for name, text in where.items():
            there = f"t.{origins.quoted(name, dialect)}"
            if text is None:
                tests.append(f"{there} is null")
                continue
            ways = {origins.as_text(there, dialect): text, self.json(there): written(text)}
            tests.append(f"({' or '.join(f'{k} = {origins.literal(v, dialect)}' for k, v in ways.items())})")
        return " and ".join(tests)

    def follow_row(
        self, at: str, column: str, key: str, through: str | None = None, value: str | None = None
    ) -> dict[str, Any]:
        """The same for a row whose fingerprint is known, and what `column` holds when that is not enough."""
        if {at, through} & self.above:
            raise ConfigError(f"{at} is above the clearance of those who will read this")
        dialect = self.project.dialect
        test = (
            f"{origins.fingerprint('t', self.about(at).identity, dialect)} = {origins.literal(key, dialect)}"
        )
        if value is not None:
            there = self.json(f"t.{origins.quoted(column, dialect)}")
            test += f" and {there} = {origins.literal(value, dialect)}"
        return self.walk(at, column, test, through)

    def follow_total(
        self, at: str, column: str, where: dict[str, str | None], over: Over, through: str | None = None
    ) -> dict[str, Any]:
        """The sum of a column over many rows, each of them followed."""
        if {at, through} & self.above:
            raise ConfigError(f"{at} is above the clearance of those who will read this")
        if {(at, name) for name in (*where, column, over.column)} & self.personal:
            raise ConfigError(f"{at} is told apart by something personal here")
        dialect, tests = self.project.dialect, [self.fits(where)]
        if over.column:
            day = origins.as_type(f"t.{origins.quoted(over.column, dialect)}", "date", dialect)
            first, last = (f"cast({origins.literal(d, dialect)} as date)" for d in (over.first, over.last))
            tests.append(f"{day} between {first} and {last}")
        self.total = True
        found = self.walk(at, column, " and ".join(tests), through)
        days = {"column": over.column, "from": over.first, "to": over.last} if over.column else {}
        rows = len(self.steps[at, column]["cells"])
        found["asked"] |= {"row": where, "value": display(self.value), "over": {"rows": rows} | days}
        return found

    def walk(self, at: str, column: str, test: str, through: str | None) -> dict[str, Any]:
        value = self.start_all(at, column, test) if self.total else self.start(at, column, test)
        while self.waiting:  # The table built last goes first, so all values that need a row are known.
            step = max(self.waiting, key=lambda s: self.order.get(s[0], -1))
            self.explain(*step, self.waiting.pop(step))
        self.settle(value)
        self.mark_partly()
        first = next(iter(self.cells.values()))
        asked = {"table": at, "column": column, "row": first["row"], "value": first.get("value")}
        self.asked, self.column, self.value = at, column, value
        self.answer = {
            "id": uuid4().hex[:16],  # Not made from the row, which could give a hidden name away.
            "asked": {k: v for k, v in (asked | {"through": through}).items() if v is not None},
            "steps": list(self.steps.values()),
        }
        return self.answer

    def relation(self, at: str) -> str | None:
        item = self.project.items.get(at) or {}
        if (item.get("config") or {}).get("materialized") == "ephemeral":
            return next((f"({sql})" for sql in self.project.versions(at)), None)
        return item.get("relation_name")

    def table(self, reference: str, column: str) -> tuple[str, str | None]:
        """The table a value is in. A dashboard or a file shows the values of the table it is made from."""
        at, through = find(reference, set(self.graph.nodes), "pipeops value"), None
        if at not in self.project.items:
            through = at
            made_from = [t for t in self.parents[at] if column in (*self.project.columns.get(t, []), ROWS)]
            if len(made_from) != 1:
                found = ", ".join(sorted(made_from)) or "none"
                raise ConfigError(f"{at} is not a table, so name the one with {column}. It reads: {found}")
            [at] = made_from
        if {at, through} & self.above:
            raise ConfigError(f"{reference} is above the clearance of those who will read this")
        if column not in (*self.project.columns.get(at, []), ROWS):
            raise ConfigError(f"{at} has no column {column}")
        return at, through

    def start(self, at: str, column: str, test: str) -> Any:
        dialect, about = self.project.dialect, self.about(at)
        labels = [self.json(f"t.{origins.quoted(n, dialect)}") for n in about.label]
        value = "'null'" if column == ROWS else self.json(f"t.{origins.quoted(column, dialect)}")
        found = self.ask(
            f"select distinct {origins.fingerprint('t', about.identity, dialect)}, "
            f"{', '.join([value, *labels])} "
            f"from {self.project.items[at]['relation_name']} as t where {test} limit 2"
        )
        if len(found) != 1:
            many = "more than one row" if found else "no row"
            raise ConfigError(f"{many} of {at} fits. Its rows are told apart by {', '.join(about.identity)}")
        key, value, *labels = found[0]
        first = self.cell(at, column, key, read(value), [read(x) for x in labels])
        self.scale[first["id"]], self.row = Decimal(1), first["_row"]
        return read(value)

    def start_all(self, at: str, column: str, test: str) -> Decimal:
        """Every row that has something to add, each once: a row that is there twice can't be told apart."""
        dialect, about = self.project.dialect, self.about(at)
        there = f"t.{origins.quoted(column, dialect)}"
        labels = [self.json(f"t.{origins.quoted(n, dialect)}") for n in about.label]
        found = self.ask(
            f"select {origins.fingerprint('t', about.identity, dialect)}, "
            f"{', '.join([self.json(there), *labels])} "
            f"from {self.project.items[at]['relation_name']} as t where {test} and {there} is not null "
            f"limit {MOST_ADDED + 1}"
        )
        if len(found) > MOST_ADDED:
            raise TooMany(f"more than {MOST_ADDED} rows of {at} are in it")
        if not found or len({key for key, *_ in found}) < len(found):
            raise ConfigError(f"no rows of {at} fit, or some are there twice")
        amounts = [read(value) for _, value, *_ in found]
        if not all(isinstance(amount, Decimal) and amount.is_finite() for amount in amounts):
            raise ConfigError(f"{at}.{column} holds more than numbers")
        for (key, _, *labels), amount in zip(found, amounts, strict=True):
            self.scale[self.cell(at, column, key, amount, [read(x) for x in labels])["id"]] = Decimal(1)
        return sum(amounts, Decimal(0))

    def mark_partly(self) -> None:
        """Say of a table where not every row is listed. Then those behind it are not all there either."""
        rows: dict[tuple[str, str], set[str]] = defaultdict(set)
        after_cut = set()

        def cut(place: tuple[str, str]) -> bool:
            return place in after_cut or len(rows[place]) > len(self.steps[place]["cells"])

        for (to, place), hop in self.hops.items():  # In the order of the walk.
            rows[place] |= hop.rows.keys()
            if cut(to) or any("too_many" in c for c in self.steps[to]["cells"]):
                after_cut.add(place)
        for place, step in self.steps.items():
            if cut(place):
                step["partly"] = True

    def json(self, value: str) -> str:
        return f"coalesce({origins.JSON[self.project.dialect].format(value)}, 'null')"

    # What tells the rows of a table apart, and what to call them.

    def key(self, at: str) -> list[str]:
        if (item := self.project.items.get(at)) is None:
            return []
        config = item.get("config") or {}
        unique = None if config.get("incremental_strategy") in NOT_A_KEY else config.get("unique_key")
        found = item.get("primary_key") or unique or self.project.unique.get(item["unique_id"]) or []
        names = [n.lower() for n in ([found] if isinstance(found, str) else found)]
        if item["resource_type"] == "snapshot":
            names.append("dbt_valid_from")
        return names if set(names) <= set(self.project.columns.get(at, [])) else []

    def about(self, at: str) -> origins.Table:
        if at not in self.known:
            self.known[at] = self.describe(at)
        return self.known[at]

    def describe(self, at: str) -> origins.Table:
        columns = self.project.columns.get(at)
        if not columns:
            raise origins.CannotFollow(f"nobody reports the columns of {at}")
        built, label = self.project.built.get(at, columns), self.key(at)
        if not label:  # What the tables made from it tell their rows apart by, else the first column alone.
            used = {e for e in self.graph.column_edges if e[0] == at and e[4] in CARRIES}
            label = sorted({e[1] for e in used if e[3] in self.key(e[2])} - {ROWS})
            label = label or [n for n in columns if not n.startswith("_")][:1]
        loader = [n for n in columns if n.startswith("_")] if self.is_raw(at) else []
        shown = [n for n in dict.fromkeys([*label, *loader]) if (at, n) not in self.personal]
        return origins.Table(self.key(at) or [n for n in columns if n in built], shown)

    def is_raw(self, at: str) -> bool:
        return at not in self.project.items or self.project.items[at]["resource_type"] == "source"

    # One table at a time.

    def cell(self, at: str, column: str, key: str, value: Any, labels: list[Any]) -> Cell:
        """The value of one column in one row, listed once however often it is used."""
        if found := self.cells.get((at, column, key)):
            return found
        row = dict(zip(self.about(at).label, map(display, labels), strict=True))
        loaded = {k: v for k, v in row.items() if k.startswith("_")} if self.is_raw(at) else {}
        cell: Cell = {"id": len(self.cells), "row": {k: v for k, v in row.items() if k not in loaded}}
        if column != ROWS and (at, column) not in self.personal:
            cell["value"] = display(value)
        if loaded := {k: v for k, v in loaded.items() if v is not None}:
            cell["loaded"] = loaded
            cell |= self.arrival(at, loaded)
        if (at, column) not in self.steps:
            self.steps[at, column] = {"table": at, "column": column, "cells": []} | self.made_by(at)
            if (at, column) in self.personal:
                self.steps[at, column]["personal"] = True
        self.steps[at, column]["cells"].append(cell)
        self.cells[at, column, key] = self.waiting[at, column][key] = cell
        cell |= {"_value": value, "_row": dict(zip(self.about(at).label, labels, strict=True))}
        return cell

    def explain(self, at: str, column: str, cells: dict[str, Cell]) -> None:
        """Find what each of these values was made from, one table further up."""
        step = self.steps[at, column]
        values = {key: cell.pop("_value") for key, cell in cells.items()}
        named = {key: cell.pop("_row") for key, cell in cells.items()}
        item = self.project.items.get(at)
        if item is None or item["resource_type"] in ("source", "seed"):
            step["ends"] = "source"
            for key, cell in cells.items():
                if "late" in cell:
                    self.late.append((cell, self.scale[cell["id"]] * _amount(column, values[key])))
            return
        into = {e[0] for e in self.graph.column_edges if e[2] == at} | set(self.parents.get(at, []))
        if into & self.above:
            step["restricted"] = True
            return
        if item["resource_type"] == "snapshot" and column in SNAPSHOT_KEEPS:
            step["ends"] = "unreadable"
            return
        waiting, reason = dict(cells), None
        for sql in self.project.versions(at):  # An older run may have written a row that is still there.
            if not waiting:
                break
            try:
                query, tables = origins.carry(sql, self.project, column, at, self.about)
                if set(tables) - self.graph.nodes.keys() or set(tables) & self.above:
                    step["restricted"] = True  # Not in dbt's files, so nobody said who may see it.
                    return
                rows = self.ask(self.for_rows(at, column, query, {k: named[k] for k in waiting}))
                if missed := {k: {} for k in waiting.keys() - {row[0] for row in rows}}:
                    rows += self.ask(self.for_rows(at, column, query, missed))
            except (origins.CannotFollow, SqlglotError, ValueError, CannotAsk) as error:
                reason = "failed" if isinstance(error, CannotAsk) else "unreadable"
                print(f"pipeops: {at}.{column}: {error}", file=sys.stderr)
                continue
            fewer, left = max(FEWEST, SHOWN // max(1, len(cells))), MOST_ADDED
            for key, value, size, found in rows:
                if cell := waiting.pop(key, None):
                    self.compare(cell, (at, column), values[key], read(value))
                    if size and found is None:
                        cell["too_many"] = True
                        self.partly.add((at, column))
                    else:
                        shown = max(FEWEST, left) if self.total else fewer
                        self.connect(cell, (at, column), read(value), read(found), tables, shown)
                        left -= len(cell["from"])
        if reason and len(waiting) == len(cells):
            step["ends"] = reason
        elif not self.project.versions(at):
            step["ends"] = "no_sql"
        else:
            for key, cell in waiting.items():
                cell["check"] = "gone"
                self.behind[at, column] -= self.scale[cell["id"]] * _amount(column, values[key])

    def for_rows(self, at: str, column: str, query: str, rows: dict[str, dict[str, Any]]) -> str:
        """The rows with these fingerprints, as the SQL makes them now, in the types of the stored table.

        Naming the values of the key as well lets the warehouse skip all other rows before it adds them up.
        """
        dialect, types = self.project.dialect, self.project.types.get(at, {})
        identity = self.about(at).identity
        typed = []
        for name in dict.fromkeys([*identity, *([] if column == ROWS else [column])]):
            quoted = origins.quoted(name, dialect)
            stored = origins.as_type(quoted, types[name], dialect) if name in types else quoted
            typed.append(f"{stored} as {quoted}")
        value = "'null'" if column == ROWS else self.json(f"t.{origins.quoted(column, dialect)}")
        key = origins.fingerprint("t", identity, dialect)
        only = [
            f"{self.json(f'made.{origins.quoted(name, dialect)}')} in ({', '.join(sorted(wanted))})"
            for name in self.key(at)
            if all(name in row for row in rows.values())
            and (wanted := {origins.literal(written(row[name]), dialect) for row in rows.values()})
        ]
        return f"""
            with made as ({query}),
            typed as (select {", ".join(typed)}, _from from made where {" and ".join(only) or "true"}),
            found as (select {key} as _key, {value} as _value, _from from typed as t)
            select _key, _value, length(_from), case when length(_from) <= {MOST_TEXT} then _from end
            from found where _key in ({", ".join(origins.literal(key, dialect) for key in rows)})"""

    def compare(self, cell: Cell, place: tuple[str, str], stored: Any, now: Any) -> None:
        """Does the SQL still give what is stored? If not, its sources or its code changed since."""
        same = stored == now or _close(stored, now)
        cell["check"] = "same" if same else "different"
        if not same:
            self.behind[place] += self.scale[cell["id"]] * (_amount("", now) - _amount("", stored))
            if place not in self.personal:
                cell["now"] = display(now)

    def connect(
        self, cell: Cell, here: tuple[str, str], value: Any, tree: Any, tables: list[str], shown: int
    ) -> None:
        column = here[1]
        found: dict[tuple[str, str, str], dict[str, Any]] = {}
        for origin, part in origins.flatten(tree):
            place = (tables[int(origin["t"])], origin["c"], origin["k"])
            entry = found.setdefault(place, {"origin": origin, "parts": []})
            entry["parts"].append(part)
        parts = {place: _sum(entry["parts"]) for place, entry in found.items()}
        adds_up = found and None not in parts.values() and _close(sum(parts.values()), value)
        if adds_up:
            found = dict(sorted(found.items(), key=lambda f: -abs(parts[f[0]])))
        elif not _product(parts, value):
            parts = {}
        links = []
        behind = Counter(place[:2] for place in found)
        for i, (place, entry) in enumerate(found.items()):
            origin, hidden = entry["origin"], place[:2] in self.personal
            adds = parts.get(place, _amount(column, value) if len(found) == 1 else UNKNOWN)
            hop, times = self.hops[here, place[:2]], len(entry["parts"])
            hop.rows[place[2]] = _amount(place[1], origin["v"])
            hop.most = max(hop.most, behind[place[:2]])
            hop.adds += self.scale[cell["id"]] * adds
            if times > 1:
                hop.again += 1
                hop.twice += self.scale[cell["id"]] * adds * (times - 1) / times
            if i >= shown:
                self.partly.add(place[:2])
                continue
            link = {"cell": self.cell(*place, origin["v"], origin["l"])["id"]}
            self.scale[link["cell"]] += (
                self.scale[cell["id"]] * adds / (_amount(place[1], origin["v"]) or UNKNOWN)
            )
            if adds_up and len(parts) > 1 and not hidden:
                link["part"] = str(parts[place])
            if times > 1:
                link["times"] = times
            links.append(link)
        cell["from"] = links
        if rest := list(found)[shown:]:
            cell["more"] = {"cells": len(rest)}
            if adds_up and not any(place[:2] in self.personal for place in rest):
                cell["more"]["part"] = str(sum(parts[place] for place in rest))

    def settle(self, value: Any) -> None:
        """Which of the rows loaded after the value was built are missing from it?

        A file that is loaded again brings back rows the value already had, and nothing in a row tells. The
        sums do: together, the missing rows add exactly what the value would gain if it were built now.
        """
        adds, rows = [added for _, added in self.late], range(len(self.late))
        missing = sum(self.behind.values(), Decimal(0))  # What it would gain if all were built again now.
        if sum(adds, missing).is_nan():
            return
        near = Decimal(5).scaleb(-_digits(value) - 1) if isinstance(value, Decimal) else 0

        def fits(mix: Iterable[int]) -> bool:
            return abs(sum(adds[i] for i in mix) - missing) <= near

        found = [mix for mix in ((), tuple(rows)) if fits(mix)][:1]
        if not found and len(rows) <= MOST_TRIED:
            found = [mix for size in rows[1:] for mix in combinations(rows, size) if fits(mix)]
        if len(found) == 1:
            for i, (cell, _) in enumerate(self.late):
                del cell["late"]
                cell["late" if i in found[0] else "again"] = True

    # The run and the code behind a table.

    def made_by(self, at: str) -> dict[str, Any]:
        item, out = self.project.items.get(at) or {}, {}
        stored = (item.get("config") or {}).get("materialized")
        writers = self.writers.get(at, [])
        if writers and (stored in ("table", "seed") or (stored in KEEPS_ROWS and len(writers) == 1)):
            out["run"] = {k: writers[-1][k] for k in ("trace", "span")}
            if not self.steps:
                self.built_at = writers[-1]["start"]
        if self.repo and item.get("raw_code"):
            code = history.version(self.repo, item["original_file_path"], item["raw_code"])
            newer = code and writers and "at" in code and parse_time(code["at"]) > writers[-1]["end"]
            out["code"] = None if newer else code  # The table was built before this version was there.
        return {k: v for k, v in out.items() if v}

    def arrival(self, at: str, loaded: dict[str, str]) -> dict[str, Any]:
        """The load that brought a raw row: its run's name is in the row, or the time it was loaded."""
        out: dict[str, Any] = {}
        writers = self.writers.get(at, [])
        times = [time for name, text in loaded.items() if LOADED.search(name) and (time := _time(text))]
        found = [w for w in writers if w["name"] in loaded.values()]
        found = found or [w for w in writers if any(w["start"] <= time <= w["end"] for time in times)]
        if len({w["trace"] for w in found}) == 1:
            out["run"] = {k: found[-1][k] for k in ("trace", "span")}
            times = times or [found[-1]["end"]]
        if self.built_at and times and max(times) > self.built_at:
            out["late"] = "maybe"
        return out


def personal_columns(graph: Graph) -> set[tuple[str, str]]:
    """Columns marked `pii` or named like it, those they were copied from, and all that are made from them."""
    marked = {
        (at, c["name"])
        for at, n in graph.nodes.items()
        for c in n["columns"]
        if c.get("pii")
        or any(
            PERSONAL.search(name) or (name == "name" and PEOPLE.search(n["name"]))
            for name in [c["name"], *FIELD.findall(c.get("type") or "")]
        )
    }
    types = {(at, c["name"]): c.get("type", "") for at, n in graph.nodes.items() for c in n["columns"]}
    up, copied, down = defaultdict(set), defaultdict(set), defaultdict(set)
    for source, name, to, column, how in graph.column_edges:
        if how == "identity":  # A union copies from several.
            copied[to, column].add((source, name))
        if how in ("identity", "transformation"):
            up[to, column].add((source, name))
        counts = how == "aggregation" and NUMBER.search(types.get((to, column), ""))
        if how in ("identity", "transformation") or (how == "aggregation" and not counts):
            down[source, name].add((to, column))
    behind = {place: found if len(found) == 1 else copied[place] for place, found in up.items()}
    return _reach(_reach(marked, behind), down)


def _reach(start: set[tuple[str, str]], links: dict[tuple[str, str], set[tuple[str, str]]]) -> set:
    found, stack = set(start), list(start)
    while stack:
        fresh = links.get(stack.pop(), set()) - found
        found |= fresh
        stack += fresh
    return found


def _writers(traces: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Every good run of the step that writes a table, the last one at the end."""
    found = defaultdict(list)
    for trace in traces:
        name = (trace["spans"][0].get("attributes") or {}).get("airflow.dag_run.run_id")
        for span in trace["spans"]:
            if span["status"] == "ok" and span.get("start") and span.get("end"):
                run = {"trace": trace["summary"]["id"], "span": span["id"], "name": name}
                run |= {k: parse_time(span[k]) for k in ("start", "end")}
                for at in span.get("writes", []):
                    found[at].append(run)
    return {at: sorted(spans, key=lambda s: s["end"]) for at, spans in found.items()}


def read(text: str | None) -> Any:
    return json.loads(text, parse_float=Decimal, parse_int=Decimal) if text else None


def written(value: Any) -> str:
    return str(value) if isinstance(value, Decimal) else json.dumps(value, ensure_ascii=False)


def display(value: Any) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    if isinstance(value, Decimal):
        text = f"{value:f}"
    return text if len(text) <= LONGEST_VALUE else text[:LONGEST_VALUE] + "…"


def _time(value: str) -> datetime | None:
    try:
        found = parse_time(value)
    except ValueError:
        return None
    return found if found.tzinfo else None


def _sum(parts: list[Any]) -> Decimal | None:
    return sum(parts, Decimal(0)) if all(isinstance(p, Decimal) for p in parts) else None


def _product(parts: dict[tuple[str, str, str], Decimal | None], value: Any) -> bool:
    """In sum(pieces * price), what a row adds counts once for each of the two columns."""
    whole: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for place, part in parts.items():
        if part is None:
            return False
        whole[place[:2]] += part
    return len(whole) > 1 and all(_close(total, value) for total in whole.values())


def _amount(column: str, value: Any) -> Decimal:
    if column == ROWS:
        return Decimal(1)
    return value if isinstance(value, Decimal) else UNKNOWN


def _digits(number: Decimal) -> int:
    return max(0, min(-number.as_tuple().exponent, 9))


def _close(one: Any, other: Any) -> bool:
    """The same number, give or take the last digit of the shorter one."""
    if not (isinstance(one, Decimal) and isinstance(other, Decimal)):
        return False
    return abs(one - other) <= Decimal(5).scaleb(-min(_digits(one), _digits(other)) - 1)
