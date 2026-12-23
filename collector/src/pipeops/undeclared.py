"""Tables that a model names in its SQL without `source()` or `ref()`, so that dbt doesn't know about them.

Without this, the model looks as if it starts from nothing.
"""

import re
from functools import cache

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from .columns import Project, table_of
from .graph import Graph, table_address
from .sql import CATALOGS

BLANK = "jinja_blank"
STEERS = re.compile(r"{%.*?%}|{#.*?#}|{{-?\s*config\(.*?}}", re.DOTALL)
TOLD = re.compile(r"{{.*?}}", re.DOTALL)


def add(graph: Graph, project: Project) -> list[str]:
    """Put them on the map as raw tables. Returns the new ones."""
    new = []
    parents = graph.parents()
    for at, item in project.items.items():
        if at not in graph.nodes or item["resource_type"] in ("source", "seed"):
            continue
        # Compiled for another target, a declared table has the same name in another schema.
        declared = {p.rsplit(".", 1)[-1] for p in parents[at]}
        for parts in _named(at, project):
            table = table_address(*(parts if len(parts) == 3 else (item.get("database"), *parts)))
            if parts[-1] in declared and table not in graph.nodes:
                continue
            if table not in graph.nodes:
                new.append(table)
                graph.nodes[table] = {
                    "id": table, "name": parts[-1], "kind": "table", "stage": "raw", "layer": "raw",
                    "description": "Named in SQL, but not declared in dbt", "knowledge": "unknown",
                    "columns": [], "seen_by": ["dbt"],
                }  # fmt: skip
            graph.link(table, at, ["dbt"])
    return new


def _named(at: str, project: Project) -> list[tuple[str, ...]]:
    """The tables in its SQL that have at least a schema: a bare name could be anything."""
    sql = next(iter(project.versions(at)), None)
    sql = sql or TOLD.sub(BLANK, STEERS.sub(" ", project.items[at].get("raw_code") or ""))
    return _tables(sql, project.dialect)


@cache
def _tables(sql: str, dialect: str) -> list[tuple[str, ...]]:
    try:
        tree = parse_one(sql, dialect=dialect)
    except (SqlglotError, RecursionError):
        return []
    tables = list(tree.find_all(exp.Table))
    here = {t.alias_or_name.lower() for t in tables} | {c.alias.lower() for c in tree.find_all(exp.CTE)}
    found = []
    for table in tables:
        parts = tuple(table_of(table).split("."))
        unnested = len(parts) == 2 and parts[0] in here  # BigQuery: `from orders, orders.lines`
        if len(parts) > 1 and BLANK not in "".join(parts) and not unnested and not {*parts} & {*CATALOGS}:
            found.append(parts)
    return list(dict.fromkeys(found))
