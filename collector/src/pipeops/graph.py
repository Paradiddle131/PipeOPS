"""The graph every collector returns and the merge combines."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, NamedTuple

SENSITIVITY = {"public": 0, "internal": 1, "confidential": 2, "secret": 3}


class ConfigError(Exception):
    """pipeops.yml says something that cannot be right."""


# From table, from column, to table, to column, and how it is used, in OpenLineage's words. A value travels by
# identity (copied), transformation or aggregation. Conditional and window columns steer one column without
# being in it. Filter, join, group_by, window and sort columns decide which rows the table has: they lead to
# the column `*`, which stands for the rows themselves. From `*` means the rows were counted, and from `*` to
# `*` that rows of the one are made of rows of the other.
ColumnEdge = tuple[str, str, str, str, str]
CARRIES = ("identity", "transformation", "aggregation")
ROWS = "*"
NUMBER = re.compile(r"int|numeric|decimal|double|float|real|number", re.IGNORECASE)  # Types of columns.


class Join(NamedTuple):
    """Two tables, and the pairs of columns that are the same in rows that belong together."""

    tables: tuple[str, str]
    columns: tuple[tuple[str, str], ...]
    more: bool  # Its condition says more than that.
    seen_in: str | None  # The table whose SQL joins them. None when dbt declares it.


@dataclass
class Graph:
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    edges: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    column_edges: set[ColumnEdge] = field(default_factory=set)
    # Columns, or `*` for the rows, that partly come from something the audience may not open.
    column_gaps: set[tuple[str, str]] = field(default_factory=set)
    # From table, a column or `*` for any, to table: it may use that, and nobody could tell. Where an
    # edge has no column edges at all, nothing is known either.
    column_unsure: set[tuple[str, str, str]] = field(default_factory=set)
    joins: set[Join] = field(default_factory=set)
    access: dict[str, Any] = field(default_factory=dict)  # Who read what, as in access.json.
    replies: dict[str, list[Any]] = field(
        default_factory=dict
    )  # What agents answered, only on the full graph.
    metrics: dict[str, Any] = field(default_factory=dict)  # dbt's, by their dbt id, from `metrics.read`.

    def link(self, source: str, target: str, seen_by: list[str], **extra: Any) -> None:
        """Add an edge, or add to what is known about it. A table that reads itself is not lineage."""
        if source == target:
            return
        edge = self.edges.setdefault((source, target), {"from": source, "to": target, "seen_by": []})
        edge.update({k: v for k, v in extra.items() if v is not None})
        edge["seen_by"] += [s for s in seen_by if s not in edge["seen_by"]]

    def mark(self, at: str, names: Iterable[str]) -> None:
        """Say that these columns are personal. One the warehouse does not have, or not yet, counts too."""
        columns = {c["name"]: c for c in self.nodes[at]["columns"]}
        for name in names:
            if name not in columns:
                self.nodes[at]["columns"].append(columns.setdefault(name, {"name": name}))
            columns[name]["pii"] = columns[name].get("pii") or True

    def parents(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {n: [] for n in self.nodes}
        for source, target in self.edges:
            found[target].append(source)
        return found

    def behind(self, tables: Iterable[str]) -> set[str]:
        """These, and everything they are made from, near or far."""
        parents, found, left = self.parents(), set(), list(tables)
        while left:
            if (at := left.pop()) not in found:
                found.add(at)
                left += parents[at]
        return found


DATE = re.compile(r"([-_=]?)(?<!\d)20\d\d([-_]?)(?:0[1-9]|1[0-2])\2(?:0[1-9]|[12]\d|3[01])(?!\d)")


def table_address(*parts: str | None) -> str:
    """The id of a table: database.schema.table, the same in every tool."""
    return ".".join(p.strip('"`').lower() for p in parts if p)


def uri_address(uri: str) -> str:
    """One address for a file that is written again every day under a new date."""
    return DATE.sub(r"\1<date>", uri.rstrip("/").lower())


def file_name(path: str) -> str:
    """The last part of a path without its date, or the folder's name when the date is all there is."""
    *folders, last = DATE.sub("", path.rstrip("/")).split("/")
    return last if not folders or re.match(r"[^.]", last) else f"{folders[-1]}{last}"


def day_in(name: str) -> str | None:
    """The start of the one day a name is about. A date with a time only says when something was started."""
    days = {re.sub(r"\D", "", m[0]) for m in DATE.finditer(name) if name[m.end() :][:1] != "T"}
    try:
        return f"{datetime.strptime(days.pop(), '%Y%m%d').isoformat()}Z" if len(days) == 1 else None
    except ValueError:  # The 31st of February.
        return None


def parse_time(value: str) -> datetime:
    """One without a zone is in UTC, as scripts write that ask Python for it."""
    time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return time if time.tzinfo else time.replace(tzinfo=UTC)


def find(reference: str, known: set[str], wanted_by: str) -> str:
    """The id behind a reference in pipeops.yml. `ds:schema.table` names a table without its database."""
    at = reference if reference in known else uri_address(reference)
    if reference.startswith("ds:"):
        at = table_address(*reference[3:].split("."))
        matches = [k for k in known if k == at or k.split(".", 1)[-1] == at]
        if len(matches) > 1:
            found = ", ".join(sorted(matches))
            raise ConfigError(f"{wanted_by}: {reference} matches several tables: {found}")
        at = matches[0] if matches else at
    if at not in known:
        raise ConfigError(f"{wanted_by}: nothing in the platform is called {reference}")
    return at


def spell(seconds: float) -> str:
    """How long that is, as short as it can be said: 40 s, 14 min, 3 h, 5 days."""
    if seconds < 90:
        return f"{seconds:.0f} s"
    hours = seconds / 3600
    if hours < 1.5:
        return f"{seconds / 60:.0f} min"
    return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.0f} days"


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds")
