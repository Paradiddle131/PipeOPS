"""Compare what two versions of a query give: which columns, and whether the rows.

Every column is spelled out down to the tables it is read from, so names inside the query, comments, layout
and the order of conditions make no difference.
"""

from hashlib import sha256
from typing import Any

from sqlglot import exp
from sqlglot.optimizer.scope import Scope

from .columns import open_query, table_of
from .graph import ROWS

EITHER_WAY = (exp.And, exp.Or, exp.EQ, exp.NEQ, exp.Add, exp.Mul)

# The columns that a test says are unique, by the address of their table.
Unique = dict[str, list[str]]


class Meaning:
    def __init__(self, sql: str, dialect: str, columns: dict[str, list[str]], unique: Unique, at: str = ""):
        self.scope = open_query(sql, dialect, columns, at)
        self.dialect, self.unique = dialect, unique
        self.reads: set[tuple[str, str]] = set()
        self.known: dict[tuple[int, int], str] = {}
        self.decided: dict[int, str] = {}
        self.names = [s.alias_or_name.lower() for s in self.scope.expression.selects]
        self.columns = {name: self.value(i, self.scope) for i, name in enumerate(self.names)}
        self.rows = self.which(self.scope)

    def value(self, index: int, scope: Scope) -> str:
        """What one output column is made of."""
        key = (id(scope), index)
        if key not in self.known:
            self.known[key] = f"itself {index}"  # Ends a recursive CTE.
            if scope.set_operation_scopes:
                found = " or ".join(self.value(index, s) for s in scope.set_operation_scopes)
            else:
                selects = scope.expression.selects
                found = self.spell(selects[index].unalias(), scope) if index < len(selects) else "?"
            self.known[key] = found if len(found) < 200 else _short(found)
        return self.known[key]

    def which(self, scope: Scope) -> str:
        """What decides which rows there are."""
        if id(scope) in self.decided:
            return self.decided[id(scope)]
        self.decided[id(scope)] = "itself"
        query, parts = scope.expression, []
        if scope.set_operation_scopes:
            parts = [self.which(s) for s in scope.set_operation_scopes]
            parts += [type(query).__name__, str(query.args.get("distinct"))]
        elif isinstance(query, exp.Select):
            args = query.args
            optional = {j.alias_or_name for j in args.get("joins") or [] if self.adds_no_rows(j, scope)}
            for name, (_, source) in scope.selected_sources.items():
                if name not in optional:
                    parts.append(self.which(source) if isinstance(source, Scope) else _table(source))
            for join in args.get("joins") or []:
                if join.alias_or_name not in optional:
                    kind = join.kind.replace("OUTER", "")  # Says nothing that LEFT does not.
                    parts.append(f"{join.side} {kind} {self.spell(join.args.get('on'), scope)}")
            for part in ("where", "group", "having", "qualify", "distinct", "limit", "offset"):
                parts.append(f"{part} {self.spell(args.get(part), scope)}")
            if args.get("limit"):
                parts.append(self.spell(args.get("order"), scope))
            if args.get("distinct"):
                parts += [self.value(i, scope) for i in range(len(query.selects))]
        else:
            parts = [query.sql(dialect=self.dialect, comments=False)]
        self.decided[id(scope)] = _short("; ".join(parts))
        return self.decided[id(scope)]

    def adds_no_rows(self, join: exp.Join, scope: Scope) -> bool:
        """A left join on a unique key only brings columns."""
        on, name = join.args.get("on"), join.alias_or_name
        if join.side != "LEFT" or on is None:
            return False
        equal = [t for t in (on.flatten() if isinstance(on, exp.And) else [on]) if isinstance(t, exp.EQ)]
        keys = {c.name.lower() for t in equal for c in (t.left, t.right) if _of(c, name)}
        source = scope.sources.get(name)
        if isinstance(source, exp.Table):
            unique = self.unique.get(table_of(source))
        elif isinstance(source, Scope) and (group := source.expression.args.get("group")):
            unique = [
                s.alias_or_name.lower() for s in source.expression.selects if s.unalias() in group.expressions
            ]
            unique = unique if len(unique) == len(group.expressions) else None
        else:
            unique = None
        return bool(unique) and set(unique) <= keys

    def spell(self, part: exp.Expression | None, scope: Scope) -> str:
        """One expression, with every name inside the query replaced by what it stands for."""
        if part is None:
            return ""
        inner = {id(s.expression): s for s in scope.subquery_scopes}

        def swap(node: exp.Expression) -> exp.Expression:
            if isinstance(node, exp.Column):
                return exp.Var(this=self.origin(node, scope))
            return node

        def walk(node: Any) -> Any:
            if isinstance(node, list):
                return [walk(n) for n in node]
            if not isinstance(node, exp.Expression):
                return node
            if sub := inner.get(id(node)):
                values = ", ".join(self.value(i, sub) for i in range(len(node.selects)))
                return exp.Var(this=f"({values} from {self.which(sub)})")
            if isinstance(node, exp.Column):
                return swap(node)
            if isinstance(node, exp.Paren):
                return walk(node.this)
            done = type(node)(**{k: walk(v) for k, v in node.args.items()})
            if isinstance(node, EITHER_WAY):
                terms = sorted(_text(t, self.dialect) for t in done.flatten())
                return exp.Var(this=f"({f' {node.key} '.join(terms)})")
            return done

        return _text(walk(part), self.dialect)

    def origin(self, column: exp.Column, scope: Scope) -> str:
        source, at, name = None, scope, column.name.lower()
        if not column.table and len(scope.selected_sources) == 1:
            [(_, source)] = scope.selected_sources.values()
        while source is None and at is not None:
            source, at = at.sources.get(column.table), at.parent
        if source is None:
            return f"?.{name}"
        place = _place(column.table, source, scope)
        if isinstance(source, exp.Table):
            self.reads.add((_table(source), name))
            return f"{_table(source)}{place}.{name}{self.reached(column.table, scope)}"
        names = [s.alias_or_name.lower() for s in getattr(source.expression, "selects", [])]
        if name not in names:
            return f"{source.expression.sql(dialect=self.dialect, comments=False)}.{name}"
        return f"[{self.value(names.index(name), source)}{place}{self.reached(column.table, scope)}]"

    def reached(self, name: str, scope: Scope) -> str:
        """How a table joined only for its columns was found."""
        for join in scope.expression.args.get("joins") or []:
            if join.alias_or_name == name and self.adds_no_rows(join, scope):
                if (key := (id(join), -1)) not in self.known:
                    self.known[key] = ""  # Its own columns are in the condition too.
                    source = scope.sources[name]
                    rows = self.which(source) if isinstance(source, Scope) else ""
                    self.known[key] = " by " + _short(self.spell(join.args["on"], scope) + rows)
                return self.known[key]
        return ""


def difference(old: Meaning, new: Meaning) -> list[str]:
    """The columns that are new, gone or made in another way, and `*` when the rows are chosen differently."""
    names = [*new.names, *(n for n in old.names if n not in new.names)]
    changed = [n for n in names if old.columns.get(n) != new.columns.get(n)]
    return changed + ([ROWS] if old.rows != new.rows else [])


def _place(name: str, source: Any, scope: Scope) -> str:
    """Tells a table from itself when it is joined twice."""

    def same(other: Any) -> bool:
        if isinstance(source, exp.Table):
            return isinstance(other, exp.Table) and table_of(other) == table_of(source)
        return other is source

    twins = [n for n, (_, other) in scope.selected_sources.items() if same(other)]
    return f"#{twins.index(name)}" if len(twins) > 1 and name in twins else ""


def _of(node: exp.Expression, name: str) -> bool:
    return isinstance(node, exp.Column) and node.table == name


def _table(table: exp.Table) -> str:
    return table_of(table) or table.sql(comments=False)


def _text(node: Any, dialect: str) -> str:
    return node.sql(dialect=dialect, comments=False) if isinstance(node, exp.Expression) else str(node)


def _short(text: str) -> str:
    return sha256(text.encode()).hexdigest()[:16]
