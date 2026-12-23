"""Which columns may be added up over rows, as a chart does: amounts and counts, not rates or averages.

Only the SQL tells. A sum or a plain count can be added up further. What was loaded can when some model does
so already.
"""

from typing import TYPE_CHECKING

from sqlglot import exp
from sqlglot.optimizer.scope import Scope, find_all_in_scope

if TYPE_CHECKING:
    from .columns import Project, Query

Origin = tuple[str, str]  # table, column
Needs = frozenset[Origin] | None  # What has to add up too, or None when it can't be added up.
NOTHING: frozenset[Origin] = frozenset()


def adds_up(project: "Project", at: str, column: str) -> bool:
    place = at, column
    if place not in project.adds:
        return place in project.summed
    needs = project.adds[place]
    if not needs:
        return needs is not None
    return place in project.summed or all(o != place and adds_up(project, *o) for o in needs)


def needs_of(query: "Query") -> list[Needs]:
    """For each column of the query."""
    return [_column(query, query.scope, i, ()) for i in range(len(query.names))]


def summed_by(query: "Query") -> set[Origin]:
    """The columns of tables that the query itself adds up."""
    found: set[Origin] = set()
    for scope in query.scope.traverse():
        for total in find_all_in_scope(scope.expression, exp.Sum):
            found |= _needs(query, scope, total.this, ()) or NOTHING
    return found


def _column(query: "Query", scope: Scope, index: int, inside: tuple[int, ...]) -> Needs:
    if id(scope) in inside:  # A recursive CTE.
        return None
    inside = (*inside, id(scope))
    if scope.set_operation_scopes:
        return _all(_column(query, s, index, inside) for s in scope.set_operation_scopes)
    selects = scope.expression.selects
    return _needs(query, scope, selects[index].unalias(), inside) if index < len(selects) else None


def _needs(query: "Query", scope: Scope, e: exp.Expression, inside: tuple[int, ...]) -> Needs:
    def each(*parts: exp.Expression | None) -> Needs:
        return _all(_needs(query, scope, p, inside) for p in parts if p is not None)

    if isinstance(e, exp.Null) or (isinstance(e, exp.Literal) and not e.is_string and float(e.this) == 0):
        return NOTHING
    if isinstance(e, exp.Sum | exp.Count | exp.CountIf):
        return None if isinstance(e.this, exp.Distinct) or e.args.get("big_int_distinct") else NOTHING
    if isinstance(e, exp.Paren | exp.Cast | exp.Neg | exp.Round | exp.Filter):
        return each(e.this)
    if isinstance(e, exp.Coalesce):
        return each(e.this, *e.expressions)
    if isinstance(e, exp.Add | exp.Sub):
        return each(e.this, e.expression)
    if isinstance(e, exp.Mul | exp.Div) and e.expression.is_number:
        return each(e.this)
    if isinstance(e, exp.Case):
        return each(*(i.args["true"] for i in e.args["ifs"]), e.args.get("default"))
    if isinstance(e, exp.Column):
        return _source(query, scope, e, inside)
    return None


def _source(query: "Query", scope: Scope, column: exp.Column, inside: tuple[int, ...]) -> Needs:
    source, at, name = None, scope, column.name.lower()
    if not column.table and len(scope.selected_sources) == 1:
        [(_, source)] = scope.selected_sources.values()
    while source is None and at is not None:
        source, at = at.sources.get(column.table), at.parent
    if isinstance(source, Scope) and not query.ephemeral_model(source):
        if isinstance(source.expression, exp.UDTF):
            return None
        names = [s.alias_or_name.lower() for s in source.expression.selects]
        return _column(query, source, names.index(name), inside) if name in names else None
    try:
        found = query.origins(scope, column)
    except ValueError:
        return None
    return frozenset(found) or None


def _all(parts: object) -> Needs:
    found = NOTHING
    for part in parts:
        if part is None:
            return None
        found |= part
    return found
