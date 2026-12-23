"""Rewrite a query so that each result carries the source rows its value was made from.

Every table in the query gets a fingerprint per row. The rewrite passes those along next to the asked column:
through joins and unions as they are, through a sum as the list of what was added up. What comes out is JSON:

- `{"t": 0, "k": fingerprint, "c": column, "v": value, "l": [label values]}` is one cell of table 0
- `{"f": "sum", "a": [{"p": what this row added, "s": its origins}]}` is an aggregate
- `{"n": origins}` is what was subtracted
- a list holds the origins of an expression with several inputs, and null means no table is behind it

A value the query looks at but does not use is left out: the losing side of a CASE or COALESCE, a NULL in a
sum, an older version of a row. Only read-only SELECTs come out of here.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlglot import exp, parse_one
from sqlglot.optimizer.scope import Scope, find_all_in_scope

from .columns import EPHEMERAL, Project, open_query, table_of
from .graph import ROWS

PICKS = (exp.Lag, exp.Lead, exp.FirstValue, exp.LastValue, exp.NthValue)
RANKS = (exp.RowNumber, exp.Rank, exp.DenseRank, exp.PercentRank, exp.CumeDist, exp.Ntile)

# How each warehouse writes a value as JSON, and joins texts over many rows. By itself, BigQuery's
# TO_JSON_STRING would make a text of every amount with cents.
JSON = {
    "postgres": "CAST(TO_JSON({}) AS TEXT)",
    "duckdb": "CAST(TO_JSON({}) AS TEXT)",
    "bigquery": "TO_JSON_STRING(TO_JSON({}, stringify_wide_numbers => TRUE))",
}
JSON_LIST = {
    "postgres": "CAST(JSON_BUILD_ARRAY({}) AS TEXT)",
    "duckdb": "CAST(JSON_ARRAY({}) AS TEXT)",
    "bigquery": "TO_JSON_STRING(STRUCT({}))",
}
MD5 = {"bigquery": "TO_HEX(MD5({}))"}


class CannotFollow(Exception):
    """The query uses something whose origins this cannot work out."""


@dataclass
class Table:
    """What to know about a source table: the columns that tell its rows apart, and those that name a row."""

    identity: list[str]
    label: list[str]


def fingerprint(alias: str, names: list[str], dialect: str) -> str:
    """SQL for a text that is the same for the same row, in the table and in the query that built it."""
    lists = [
        JSON_LIST[dialect].format(", ".join(f"{alias}.{quoted(n, dialect)}" for n in names[i : i + 50]))
        for i in range(0, len(names), 50)
    ]
    return MD5.get(dialect, "MD5({})").format(" || ".join(lists))


def quoted(name: str, dialect: str) -> str:
    return exp.to_identifier(name, quoted=True).sql(dialect=dialect)


def literal(text: str, dialect: str) -> str:
    return exp.Literal.string(text).sql(dialect=dialect)


def as_text(value: str, dialect: str) -> str:
    return f"cast({value} as {'string' if dialect == 'bigquery' else 'text'})"


def as_type(value: str, kind: str, dialect: str) -> str:
    """As it is stored. BigQuery casts to NUMERIC, but not to NUMERIC(12, 2)."""
    if dialect != "bigquery":
        return f"cast({value} as {kind})"
    cast = f"cast({value} as {re.sub(r'[(][^)]*[)]', '', kind)})"
    digits = re.fullmatch(r"(?:BIG)?NUMERIC[(]\d+(?:, *(\d+))?[)]", kind, re.IGNORECASE)
    return f"round({cast}, {digits[1] or 0})" if digits else cast


def carry(
    sql: str, project: Project, column: str, itself: str, about: Callable[[str], Table]
) -> tuple[str, list[str]]:
    """The query with one more column, `_from`, and the tables its numbers stand for.

    `column` is an output column, or `*` to ask where the rows themselves come from.
    """
    scope = open_query(sql, project.dialect, project.columns, itself)
    names = [s.alias_or_name.lower() for s in scope.expression.selects]
    rewrite = _Rewrite(project.dialect, project.ephemeral, about)
    alias = rewrite.ask(scope, column if column == ROWS else names.index(column))
    root = rewrite.regroup(scope.expression)
    for query in _branches(root):
        last = next(s for s in query.selects if s.alias_or_name == alias)
        last.set("alias", exp.to_identifier("_from"))
    return root.sql(dialect=project.dialect), rewrite.tables


def _branches(query: exp.Expression) -> list[exp.Select]:
    query = query.unnest()
    if isinstance(query, exp.SetOperation):
        return _branches(query.left) + _branches(query.right)
    return [query]


class _Rewrite:
    def __init__(self, dialect: str, ephemeral: dict[str, str], about: Callable[[str], Table]):
        self.dialect, self.ephemeral, self.about = dialect, ephemeral, about
        self.tables: list[str] = []
        self.asked: dict[tuple[int, int | str], str] = {}
        self.wrapped: dict[int, str] = {}
        self.distinct: list[exp.Expression] = []

    # Small pieces of SQL text.

    def sql(self, template: str, **parts: exp.Expression) -> exp.Expression:
        """Parse a snippet and put the given expressions in the places named `:part`."""
        tree = parse_one(template, dialect=self.dialect)
        for spot in list(tree.find_all(exp.Placeholder)):
            fresh = exp.paren(parts[spot.name].copy())
            if spot is tree:
                return fresh
            spot.replace(fresh)
        return tree

    def json(self, value: exp.Expression) -> exp.Expression:
        text = JSON[self.dialect].format(":value")
        return self.sql(f"COALESCE({text}, 'null')", value=value)

    def listed(self, parts: list[exp.Expression]) -> exp.Expression:
        if not parts:
            return parse_one("CAST(NULL AS TEXT)")
        if len(parts) == 1:
            return parts[0]
        out: exp.Expression = exp.Literal.string("[")
        for i, part in enumerate(parts):
            comma = "," if i else ""
            out = self.sql(f":out || '{comma}' || COALESCE(:part, 'null')", out=out, part=part)
        return self.sql(":out || ']'", out=out)

    # Asking a SELECT for the origins of one of its columns.

    def ask(self, scope: Scope, column: int | str) -> str:
        """Add the origins of an output column, or of the rows, to a SELECT. Returns their name."""
        key = (id(scope), column)
        if key not in self.asked:
            self.asked[key] = alias = f"_from_{len(self.asked)}"
            self.add(scope, column, alias)
        return self.asked[key]

    def add(self, scope: Scope, column: int | str, alias: str) -> None:
        query = scope.expression
        if scope.set_operation_scopes:
            if not isinstance(query, exp.Union):
                raise CannotFollow(type(query).__name__.upper())
            for branch in scope.set_operation_scopes:
                self.add(branch, column, alias)
        elif isinstance(query, exp.Select):
            grouped = is_grouped(query)
            if column == ROWS:
                found = self.row(scope, grouped)
            else:
                found = self.origins(scope, query.selects[column].unalias(), grouped)
            query.select(exp.alias_(found, alias), copy=False)
        else:
            raise CannotFollow(type(query).__name__.upper())
        distinct = query.args.get("distinct")
        if distinct and not (isinstance(distinct, exp.Distinct) and distinct.args.get("on")):
            if not any(query is d for d in self.distinct):
                self.distinct.append(query)

    def regroup(self, root: exp.Query) -> exp.Query:
        """The added text would make equal rows different, so DISTINCT becomes GROUP BY."""
        for query in self.distinct:
            if query.args.get("limit"):
                raise CannotFollow("DISTINCT with LIMIT")
            inner = query.copy()
            inner.set("distinct", False if isinstance(query, exp.Union) else None)
            names = [s.alias_or_name for s in query.selects]
            added = [n for n in names if n in self.asked.values()]
            kept = [exp.column(n, quoted=True) for n in names if n not in added]
            outer = exp.select(
                *kept, *[exp.alias_(self.alike(exp.column(n)), n) for n in added], dialect=self.dialect
            )
            outer = outer.from_(inner.subquery("_d")).group_by(*[k.copy() for k in kept])
            if query is root:
                root = outer
            else:
                query.replace(outer)
        return root

    def joined(self, text: exp.Expression, condition: exp.Expression | None = None) -> exp.Expression:
        if condition is not None:
            text = self.sql("CASE WHEN :condition THEN :text END", condition=condition, text=text)
        return self.sql("'[' || COALESCE(STRING_AGG(:text, ','), '') || ']'", text=text)

    def alike(self, text: exp.Expression) -> exp.Expression:
        """The origins of rows that became one because they are equal, however many there were."""
        return self.sql("'[' || COALESCE(STRING_AGG(DISTINCT :text, ','), '') || ']'", text=text)

    # The origins of an expression, as SQL that makes JSON. `grouped`: one row here stands for many.

    def origins(self, scope: Scope, e: exp.Expression, grouped: bool) -> exp.Expression:
        return self.listed(self.parts(scope, e, grouped))

    def parts(self, scope: Scope, e: exp.Expression, grouped: bool) -> list[exp.Expression]:
        if grouped and (group := scope.expression.args.get("group")) and e in group.expressions:
            found = self.parts(scope, e, grouped=False)
            return [self.alike(self.listed(found))] if found else []
        if isinstance(e, exp.Window):
            return [self.window(scope, e, grouped)]
        if isinstance(e, exp.Filter):
            return [self.aggregate(scope, e.this, e.expression.this)]
        if isinstance(e, exp.AggFunc):
            return [self.aggregate(scope, e)]
        if isinstance(e, exp.Subquery | exp.Select):
            return [self.scalar(scope, e.unnest())]
        if isinstance(e, exp.Exists):
            return []
        if isinstance(e, exp.Sub | exp.Neg):
            away = self.parts(scope, e.this if isinstance(e, exp.Neg) else e.expression, grouped)
            less = [self.sql("'{\"n\":' || COALESCE(:part, 'null') || '}'", part=part) for part in away]
            return less if isinstance(e, exp.Neg) else [*self.parts(scope, e.this, grouped), *less]
        if isinstance(e, exp.Column):
            found = self.column(scope, e)
            return [] if found is None else [self.alike(found) if grouped else found]
        if isinstance(e, exp.Coalesce):  # The first value that is there, and nothing of the others.
            values = [e.this, *e.expressions]
            ifs = [(v.copy().is_(exp.null()).not_(), v) for v in values[:-1]]
            return self.branches(scope, None, ifs, values[-1], grouped)
        if isinstance(e, exp.Case):
            ifs = [(i.this, i.args["true"]) for i in e.args["ifs"]]
            return self.branches(scope, e.this, ifs, e.args.get("default"), grouped)
        if isinstance(e, exp.If):
            return self.branches(scope, None, [(e.this, e.args["true"])], e.args.get("false"), grouped)
        return [part for child in e.iter_expressions() for part in self.parts(scope, child, grouped)]

    def branches(
        self,
        scope: Scope,
        operand: exp.Expression | None,
        ifs: list[tuple[exp.Expression, exp.Expression]],
        default: exp.Expression | None,
        grouped: bool,
    ) -> list[exp.Expression]:
        """The same CASE, with the origins of each result in place of the result."""
        results = [self.parts(scope, result, grouped) for _, result in ifs]
        otherwise = self.parts(scope, default, grouped) if default is not None else []
        if not any(results) and not otherwise:
            return []
        case = exp.Case(this=operand.copy() if operand is not None else None, ifs=[])
        for (condition, _), found in zip(ifs, results, strict=True):
            case.append("ifs", exp.If(this=condition.copy(), true=self.listed(found)))
        if otherwise:
            case.set("default", self.listed(otherwise))
        return [case]

    def column(self, scope: Scope, column: exp.Column) -> exp.Expression | None:
        source, at, alias = None, scope, column.table
        if not alias and len(scope.selected_sources) == 1:
            [alias] = scope.selected_sources
        while source is None and at is not None:
            source, home, at = at.sources.get(alias), at, at.parent
        if source is None:
            raise CannotFollow(f"column {column.name}")
        if table := self.base(home, alias):
            return self.cell(table, alias, column.name)
        if isinstance(source, exp.Table) or isinstance(source.expression, exp.UDTF):
            return None  # Generated rows, such as a calendar.
        names = [s.alias_or_name.lower() for s in source.expression.selects]
        if column.name.lower() not in names:
            raise CannotFollow(f"column {column.name}")
        return exp.column(self.ask(source, names.index(column.name.lower())), table=alias)

    def cell(self, table: str, alias: str, name: str) -> exp.Expression:
        if table not in self.tables:
            self.tables.append(table)
        at = {"alias": exp.to_identifier(alias)}
        label = [exp.column(n, table=alias, quoted=True) for n in self.about(table).label]
        labels: exp.Expression = exp.Literal.string("[")
        for i, value in enumerate(label):
            labels = self.sql(f":out || '{',' if i else ''}' || :value", out=labels, value=self.json(value))
        value = exp.Literal.string("null")
        if name != ROWS:
            value = self.json(exp.column(name, table=alias, quoted=True))
        head = f'{{"t":{self.tables.index(table)},"c":"{name.lower()}","k":"'
        return self.sql(
            ":head || :key || '\",\"l\":' || :labels || '],\"v\":' || :value || '}'",
            head=exp.Literal.string(head),
            key=exp.column("_row", table=at["alias"]),
            labels=labels,
            value=value,
        )

    def base(self, scope: Scope, alias: str) -> str | None:
        """The table behind a name in FROM, now with a fingerprint on every row. None for a subquery."""
        node, source = scope.selected_sources.get(alias) or (None, None)
        if node is None or id(node) in self.wrapped:
            return self.wrapped.get(id(node)) if node is not None else None
        if isinstance(source, exp.Table):
            if not source.name:
                return None
            table = table_of(source)
        elif node.name.startswith(EPHEMERAL) and node.name.removeprefix(EPHEMERAL) in self.ephemeral:
            table = self.ephemeral[node.name.removeprefix(EPHEMERAL)]
        else:
            return None
        self.wrapped[id(node)] = table
        inner = node.copy()
        inner.set("alias", exp.TableAlias(this=exp.to_identifier("_t")))
        inner.set("joins", None)
        key = parse_one(fingerprint("_t", self.about(table).identity, self.dialect), dialect=self.dialect)
        rows = exp.select("_t.*", exp.alias_(key, "_row")).from_(inner)
        node.replace(rows.subquery(alias))
        return table

    def row(self, scope: Scope, grouped: bool) -> exp.Expression:
        """The origins of the rows themselves, for count(*). A LEFT JOIN only adds to rows that are there."""
        optional = {
            j.alias_or_name for j in scope.expression.args.get("joins") or [] if j.args.get("side") == "LEFT"
        }
        found = []
        for alias, (_, source) in scope.selected_sources.items():
            if alias in optional:
                continue
            if table := self.base(scope, alias):
                found.append(self.cell(table, alias, ROWS))
            elif isinstance(source, Scope) and not isinstance(source.expression, exp.UDTF):
                found.append(exp.column(self.ask(source, ROWS), table=alias))
        return self.joined(self.listed(found)) if grouped else self.listed(found)

    def aggregate(
        self, scope: Scope, e: exp.Expression, condition: exp.Expression | None = None
    ) -> exp.Expression:
        value, found = self.argument(scope, e)
        # Aggregates skip NULLs, so a row with one had no part in the result.
        given = [value.copy().is_(exp.null()).not_()] if value is not None else []
        given += [condition.copy()] if condition is not None else []
        return self.wrapper(e, self.joined(self.entry(e, value, found), exp.and_(*given) if given else None))

    def argument(self, scope: Scope, e: exp.Expression) -> tuple[exp.Expression | None, exp.Expression]:
        value = e.this
        if isinstance(value, exp.Distinct):
            value = value.expressions[0]
        if isinstance(value, exp.Order):
            value = value.this
        if value is None or isinstance(value, exp.Star):
            return None, self.row(scope, grouped=False)
        found = self.parts(scope, value, grouped=False)
        if not found:  # count(case when status = 'x' then 1 end): the condition is all there is.
            looked_at = [self.column(scope, c) for c in find_all_in_scope(value, exp.Column)]
            found = [f for f in looked_at if f is not None]
        return value, self.listed(found) if found else self.row(scope, grouped=False)

    def entry(self, e: exp.Expression, value: exp.Expression | None, found: exp.Expression) -> exp.Expression:
        part = exp.Literal.string("1") if isinstance(e, exp.Count | exp.CountIf) else self.json(value)
        return self.sql(
            "'{\"p\":' || :part || ',\"s\":' || COALESCE(:found, 'null') || '}'", part=part, found=found
        )

    def wrapper(
        self, e: exp.Expression, entries: exp.Expression, over: exp.Window | None = None
    ) -> exp.Expression:
        """Name the aggregate. For min and max also say which value won, since only its rows matter."""
        head = f'{{"f":"{e.key}"'
        if isinstance(e, exp.Min | exp.Max):
            won = e.copy()
            if over is not None:
                won = over.copy()
            return self.sql(
                ":head || ',\"m\":' || :won || ',\"a\":' || :entries || '}'",
                head=exp.Literal.string(head), won=self.json(won), entries=entries,
            )  # fmt: skip
        return self.sql(
            ":head || ',\"a\":' || :entries || '}'", head=exp.Literal.string(head), entries=entries
        )

    def window(self, scope: Scope, e: exp.Window, grouped: bool) -> exp.Expression:
        function = e.this
        if isinstance(function, exp.IgnoreNulls | exp.RespectNulls):
            function = function.this
        if isinstance(function, RANKS):
            return self.row(scope, grouped)
        over = e.copy()
        if isinstance(function, PICKS):
            picked = function.copy()
            picked.set("this", self.origins(scope, function.this, grouped))
            picked.set("default", None)
            over.set("this", picked)
            return over
        condition = None
        if isinstance(function, exp.Filter):
            function, condition = function.this, function.expression.this
        if not isinstance(function, exp.AggFunc):
            raise CannotFollow(f"{function.key} over a window")
        value = function.this.expressions[0] if isinstance(function.this, exp.Distinct) else function.this
        if value is None or isinstance(value, exp.Star):
            value, found = None, self.row(scope, grouped)
        else:
            found = self.origins(scope, value, grouped)
        given = [value.copy().is_(exp.null()).not_()] if value is not None else []
        given += [condition.copy()] if condition is not None else []
        text = self.entry(function, value, found)
        if given:
            text = self.sql("CASE WHEN :given THEN :text END", given=exp.and_(*given), text=text)
        over.set("this", self.sql("STRING_AGG(:text, ',')", text=text))
        entries = self.sql("'[' || COALESCE(:over, '') || ']'", over=over)
        return self.wrapper(function, entries, over=e)

    def scalar(self, scope: Scope, query: exp.Expression) -> exp.Expression:
        inner = next((s for s in scope.subquery_scopes if s.expression is query), None)
        if inner is None or not isinstance(query, exp.Select):
            raise CannotFollow("a subquery of an unknown shape")
        found = self.origins(inner, query.selects[0].unalias(), is_grouped(query))
        copy = query.copy()
        copy.set("expressions", [found])
        return exp.Subquery(this=copy)


def is_grouped(query: exp.Select) -> bool:
    return bool(query.args.get("group")) or any(_aggregates(s) for s in query.selects)


def _aggregates(e: exp.Expression) -> bool:
    """An aggregate that is not itself a window function. In sum(sum(x)) over () the inner one counts."""
    windowed = set()
    for window in find_all_in_scope(e, exp.Window):
        function = window.this
        while isinstance(function, exp.Filter | exp.IgnoreNulls | exp.RespectNulls):
            function = function.this
        windowed.add(id(function))
    return any(id(a) not in windowed for a in find_all_in_scope(e, exp.AggFunc))


def flatten(tree: object) -> Iterable[tuple[dict, Decimal | None]]:
    """Every cell in the JSON, with what it adds if the value is a sum of its parts. Numbers are Decimals."""
    if isinstance(tree, list):
        for item in tree:
            yield from flatten(item)
    elif isinstance(tree, dict) and "n" in tree:
        for cell, part in flatten(tree["n"]):
            yield cell, None if part is None else -part
    elif isinstance(tree, dict) and "a" in tree:
        for entry in tree["a"]:
            if "m" in tree and entry["p"] != tree["m"]:
                continue
            for cell, _ in flatten(entry["s"]):
                yield cell, _number(entry["p"]) if tree["f"] in ("sum", "count", "countif") else None
    elif isinstance(tree, dict) and tree.get("k"):
        yield tree, _number(tree["v"]) if tree["c"] != ROWS else None


def _number(value: object) -> Decimal | None:
    return value if isinstance(value, Decimal) else None
