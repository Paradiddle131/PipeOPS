"""How tables join: what dbt declares, and what the SQL of the tables it builds does.

Only a comparison of two columns that come unchanged from their tables counts. Where a condition is made of
anything else, it says that there is more to it, and without such a comparison nothing at all.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from itertools import product
from typing import TYPE_CHECKING, Any

from sqlglot import exp
from sqlglot.optimizer.scope import Scope

from . import dbt
from .graph import Graph, Join, table_address

if TYPE_CHECKING:
    from .columns import Project, Query

Pair = tuple[str, str]
Found = set[tuple[Pair, tuple[Pair, ...], bool]]  # Two tables, their columns, and if there is more to it.
NAME = re.compile(r"\w+")


def add(graph: Graph, project: "Project", seen: dict[str, Found]) -> None:
    """`seen` is by the table whose SQL joins them."""
    found = {Join(*join, None) for join in _declared(project)}
    found |= {Join(*join, at) for at, joins in seen.items() for join in joins}
    graph.joins = {j for j in found if j.tables[0] in graph.nodes and j.tables[1] in graph.nodes}


def by_table(graph: Graph) -> dict[str, list[dict[str, Any]]]:
    """What each table joins, the most used first."""
    alike: dict[tuple[Pair, tuple[Pair, ...]], list[Join]] = defaultdict(list)
    for join in graph.joins:
        alike[join.tables, join.columns].append(join)
    out = defaultdict(list)
    for (tables, columns), joins in alike.items():
        used = len({j.seen_in for j in joins} - {None})
        about = {"used": used, "declared": any(j.seen_in is None for j in joins)}
        about = {k: v for k, v in (about | {"more": all(j.more for j in joins)}).items() if v}
        for mine in (0, 1) if tables[0] != tables[1] else (0,):
            on = [[pair[mine], pair[1 - mine]] for pair in columns]
            out[tables[mine]].append({"to": tables[1 - mine], "on": on, **about})
    for joins in out.values():
        joins.sort(key=lambda j: (-j.get("used", 0), "declared" not in j, j["to"], j["on"]))
    return out


def _declared(project: "Project") -> Found:
    """By a relationships test, a foreign key, or the entities of the semantic layer."""
    at = {item["unique_id"]: address for address, item in project.items.items()}
    found = []
    for test in project.tests:
        about = test.get("test_metadata") or {}
        told, table = about.get("kwargs") or {}, dbt.tested(test)
        others = [k for k in test["depends_on"]["nodes"] if k != table] or [table]
        if (about.get("name") or "").startswith("relationships") and len(others) == 1:
            some = any("condition" in k for k in told) or bool((test.get("config") or {}).get("where"))
            pair = (told.get("column_name") or test.get("column_name"), told.get("field"))
            found.append((at.get(table), at.get(others[0]), [pair], some))
    for table, item in project.items.items():
        columns = (item.get("columns") or {}).values()
        keys = [(c, [column["name"]]) for column in columns for c in column.get("constraints") or []]
        for key, own in [*keys, *((c, c.get("columns") or []) for c in item.get("constraints") or [])]:
            if key["type"] == "foreign_key" and key.get("to"):
                other = table_address(*key["to"].split("."))
                found.append((table, other, list(zip(own, key.get("to_columns") or [], strict=False)), False))
    entities = defaultdict(list)
    for model in project.semantic:
        table = next((at[n] for n in model["depends_on"]["nodes"] if n in at), None)
        for entity in model.get("entities") or []:
            column = entity.get("expr") or entity["name"]
            entities[entity["name"]].append((table, column, entity["type"] in ("primary", "unique")))
    for places in entities.values():
        found += [
            (table, other, [(column, key)], False)
            for (table, column, _), (other, key, is_key) in product(places, places)
            if is_key and table != other
        ]
    out = set()
    for table, other, pairs, more in found:
        named = [tuple(str(column or "").strip('"`').lower() for column in pair) for pair in pairs]
        if table and other and named and all(NAME.fullmatch(column) for pair in named for column in pair):
            out.add((*_in_order(table, other, named), more))
    return out


def _in_order(one: str, other: str, columns: list[Pair]) -> tuple[Pair, tuple[Pair, ...]]:
    """The same whichever table is named first."""
    turned = (other, one), tuple(sorted({(b, a) for a, b in columns}))
    return min(((one, other), tuple(sorted({*columns}))), turned)


def seen(query: "Query") -> Found:
    """The joins in one query."""
    found = set()
    for scope in query.scope.traverse():
        joins = scope.expression.args.get("joins") or []
        if not joins or not isinstance(scope.expression, exp.Select) or _of_another(scope):
            continue
        # `from a, b where a.id = b.id` is a join too.
        where = scope.expression.args.get("where")
        loose = where and any(not j.args.get("on") and not j.args.get("using") for j in joins)
        for join in joins:
            if on := join.args.get("on"):
                found |= _joined(
                    query, scope, on, {join.alias_or_name}, bool(join.args.get("match_condition"))
                )
        if loose:
            names = {j.alias_or_name for j in joins if not j.args.get("on")}
            found |= _joined(query, scope, where.this, names, more=None)
    return found


def _joined(
    query: "Query", scope: Scope, condition: exp.Expression, names: set[str], more: bool | None
) -> Found:
    """`more` is None for a WHERE, which filters as well, so what else it says is not about the join."""
    by_pair: dict[Pair, dict[tuple[str, str], int]] = defaultdict(dict)
    parts = [p.unnest() for p in condition.unnest().flatten()] if _is_and(condition) else [condition.unnest()]
    for i, part in enumerate(parts):
        if isinstance(part, exp.EQ):
            for one, other in product(_sides(part.this), _sides(part.expression)):
                if one.table == other.table or not {one.table, other.table} & names:
                    continue
                mine, theirs = _plain(query, scope, one), _plain(query, scope, other)
                if min(len(mine), len(theirs)) > 1:  # Nobody can tell which of them belong together.
                    continue
                for (table, a), (to, b) in product(mine, theirs):
                    # Sums by day of two tables meet on the day, but their rows do not belong together.
                    summed = _summed(query, scope, one, table) and _summed(query, scope, other, to)
                    if (table, a) == (to, b) or summed:
                        continue
                    # A table joined with itself has the columns of one side in front, all of them.
                    if (table, one.table) < (to, other.table):
                        by_pair[table, to][a, b] = i
                    else:
                        by_pair[to, table][b, a] = i
    return {
        (*_in_order(*pair, list(keys)), more is not None and (more or len({*keys.values()}) < len(parts)))
        for pair, keys in by_pair.items()
    }


def _is_and(condition: exp.Expression) -> bool:
    return isinstance(condition.unnest(), exp.And)


def _sides(side: exp.Expression) -> list[exp.Column]:
    """After two tables are joined with USING, their column is written as a coalesce of both."""
    side = side.unnest()
    if isinstance(side, exp.Coalesce):
        parts = [side.this, *side.expressions]
        if all(isinstance(p, exp.Column) for p in parts) and len({p.table for p in parts}) == len(parts):
            return parts
    return [side] if isinstance(side, exp.Column) else []


def _plain(query: "Query", scope: Scope, column: exp.Column) -> list[tuple[str, str]]:
    """The columns of tables that this one is a copy of, one for each table that a UNION puts together."""
    try:
        origins = query.origins(scope, column)
    except (ValueError, RecursionError):
        return []
    tables = {table for table, _ in origins}
    copied = all(how == "identity" for how in origins.values()) and len(tables) == len(origins)
    return list(origins) if copied else []


def _summed(query: "Query", scope: Scope, column: exp.Column, table: str) -> bool:
    """If the rows of the table were grouped before they came here."""

    def grouped(source: Any, already: bool, inside: tuple[int, ...] = ()) -> bool:
        if source is None:
            return False
        if not isinstance(source, Scope) or query.ephemeral_model(source):
            named = isinstance(source, exp.Table) and table_address(source.catalog, source.db, source.name)
            return already and table == (named or query.ephemeral_model(source))
        if id(source) in inside:  # A recursive CTE.
            return False
        args = source.expression.args
        already = already or bool(args.get("group") or args.get("distinct"))
        parts: Iterable[Any] = source.set_operation_scopes or (s for _, s in source.selected_sources.values())
        return any(grouped(part, already, (*inside, id(source))) for part in parts)

    return grouped(scope.sources.get(column.table), False)


def _of_another(scope: Scope) -> bool:
    """An ephemeral model is written into the query of whoever reads it."""
    cte = scope.expression.find_ancestor(exp.CTE)
    while cte:
        if cte.alias.startswith("__dbt__cte__"):
            return True
        cte = cte.find_ancestor(exp.CTE)
    return False
