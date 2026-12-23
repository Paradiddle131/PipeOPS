"""Follow columns through the SQL dbt compiled: what each is made of, and what decides which rows there are.

sqlglot parses the query and works out which table every name belongs to. `graph.ColumnEdge` says what comes
out. OpenLineage's own column links stay for tables whose SQL is not in dbt.
"""

import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope, find_all_in_scope

from . import dbt, joins
from .adding import Needs, needs_of, summed_by
from .files import settled
from .graph import CARRIES, ROWS, ColumnEdge, Graph, table_address

Origin = tuple[str, str]  # table, column
Uses = dict[Origin, str]  # how each origin is used

EPHEMERAL = "__dbt__cte__"  # dbt writes an ephemeral model into the query of whoever reads it.
SNAPSHOT = """select q.*, q.{stamp} as dbt_updated_at, q.{stamp} as dbt_valid_from, q.{stamp} as dbt_valid_to
from ({sql}) as q"""
LONGEST_FORMULA = 400
FILE = re.compile(r"read_\w+|\w+_scan", re.IGNORECASE)  # What DuckDB and Databricks call such functions.
WORKED = ("success", "pass", "warn", "fail")  # A test that fails did ask its question.


class Project:
    """The SQL behind every table of a dbt project, as it last ran, and the columns of every table."""

    def __init__(self, target: Path, runs: list[Path] = ()):
        manifest = json.loads((target / "manifest.json").read_text())
        catalog = settled(target / "catalog.json")
        described = {**catalog.get("nodes", {}), **catalog.get("sources", {})}
        self.dialect: str = manifest["metadata"].get("adapter_type") or ""
        self.target = target
        self.ran = _compiled(dbt.in_order(runs))
        self.items: dict[str, dict[str, Any]] = {}
        self.columns: dict[str, list[str]] = {}
        self.types: dict[str, dict[str, str]] = {}
        self.built: dict[str, list[str]] = {}  # The columns its SQL gives, once `follow` has read it.
        self.adds: dict[Origin, Needs] = {}  # See `adding`. Also known once `follow` has read it,
        self.summed: set[Origin] = set()  # as are these.
        self.ephemeral: dict[str, str] = {}
        self.tests = [n for n in manifest["nodes"].values() if n["resource_type"] == "test"]
        self.semantic = list((manifest.get("semantic_models") or {}).values())
        self.unique = unique_columns(self.tests)
        self.files = _files(manifest["sources"].values(), self.dialect)
        tables = {k: n for k, n in manifest["nodes"].items() if n["resource_type"] in dbt.TABLES}
        for item in parents_first({**manifest["sources"], **tables}):
            at = dbt.address(item)
            found = dbt.whole(described.get(item["unique_id"], {}).get("columns", {}))
            if at not in self.items or item["resource_type"] != "source":
                self.items[at] = item
            if found:
                self.columns[at] = list(found)
                self.types[at] = {n: c["type"] for n, c in found.items() if c.get("type")}
            if (item.get("config") or {}).get("materialized") == "ephemeral":
                self.ephemeral[item["name"]] = at

    def versions(self, at: str) -> list[str]:
        """Its SQL, the last to run first. An incremental table can hold rows of more than one."""
        item = self.items.get(at, {})
        config = item.get("config") or {}
        code = dbt.uncut(item.get("compiled_code"))
        found = self.ran.get(item.get("unique_id")) or [code or self._left(item)]
        if config.get("materialized") != "incremental":
            found = found[:1]
        found = [sql for text in found if (sql := text.strip().rstrip(";"))]
        if item.get("resource_type") == "snapshot" and (stamp := config.get("updated_at")):
            return [SNAPSHOT.format(sql=sql, stamp=stamp) for sql in found]
        return found

    def _left(self, item: dict[str, Any]) -> str:
        """What dbt compiled earlier: a run of a few tables leaves the SQL of others out of the manifest."""
        if not (package := item.get("package_name")) or item["resource_type"] not in ("model", "snapshot"):
            return ""
        path = self.target / "compiled" / package / item["original_file_path"]
        return path.read_text() if path.is_file() else ""


def _files(sources: Iterable[dict[str, Any]], dialect: str) -> dict[str, exp.Table]:
    """The tables dbt reads straight from files, by what it writes into the SQL in place of their name."""
    found: dict[str, exp.Table | None] = {}
    for item in sources:
        try:
            tree = parse_one(f"select * from {item.get('relation_name')}", dialect=dialect)
        except SqlglotError:
            continue
        if (read := tree.find(exp.Table)) and _is_file(read):
            name = [item["identifier"], item["schema"], item["database"]]
            table = exp.table_(*(exp.to_identifier(n, quoted=True) for n in name))
            place = read.this.sql(dialect=dialect)
            # Two tables from one file: either could be meant.
            found[place] = None if place in found else table
    return {place: table for place, table in found.items() if table}


def _is_file(table: exp.Table) -> bool:
    read = table.this
    if isinstance(read, exp.Identifier):
        return "/" in read.name or not table.db and "." in read.name
    called = read.name if isinstance(read, exp.Anonymous) else ""
    return isinstance(read, (exp.ReadCSV, exp.ReadParquet)) or bool(FILE.fullmatch(called))


def _compiled(runs: list[dict[str, Any]]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for doc in reversed(runs):
        for result in doc["results"]:
            if result["status"] in WORKED and (sql := result.get("compiled_code")):
                known = found.setdefault(result["unique_id"], [])
                if sql not in known:
                    known.append(sql)
    return found


def unique_columns(nodes: Iterable[dict[str, Any]]) -> dict[str, list[str]]:
    """The fewest columns that a test says are unique, by the dbt id of the table."""
    found: dict[str, list[str]] = {}
    for node in nodes:
        test = node.get("test_metadata") or {}
        if node["resource_type"] == "test" and "unique" in test.get("name", ""):
            told = test.get("kwargs") or {}
            names = told.get("combination_of_columns") or told.get("columns") or [told.get("column_name")]
            table = dbt.tested(node)
            if all(names) and (table not in found or len(names) < len(found[table])):
                found[table] = names
    return found


def parents_first(items: dict[str, dict[str, Any]]) -> Iterator[dict[str, Any]]:
    done: set[str] = set()

    def visit(key: str) -> Iterator[dict[str, Any]]:
        if key in done or key not in items:
            return
        done.add(key)
        for parent in (items[key].get("depends_on") or {}).get("nodes", []):
            yield from visit(parent)
        yield items[key]

    for key in items:
        yield from visit(key)


Read = tuple[list[str], dict[str, str], set[ColumnEdge], list[Needs], set[Origin], joins.Found]
_READ: dict[tuple[str, str | None, str], tuple[Any, Read]] = {}


def _read(at: str, project: Project) -> Read:
    """The columns its SQL gives, their formulas and links, what may be added up, and its joins.

    Remembered, because parsing is slow for `live`.
    """
    sql = next(iter(project.versions(at)), None)
    key = at, sql, project.dialect
    if key in _READ:
        (*named, tables), read = _READ[key]
        if named == [project.ephemeral, project.files] and all(
            project.columns.get(t) == c for t, c in tables.items()
        ):
            return read
    query = Query(sql, project, at)
    links = {(*o, at, ROWS, how) for o, how in query.rows().items()}
    links |= {(table, ROWS, at, ROWS, "identity") for table in query.made_of() - {at}}
    for i, name in enumerate(query.names):
        if not name.startswith("_"):  # What a loader adds.
            links |= {(*o, at, name, how) for o, how in query.value(i).items()}
    formulas = {name: formula for i, name in enumerate(query.names) if (formula := query.formula(i))}
    tables = {table_of(t) for t in query.scope.expression.find_all(exp.Table)}
    read = query.names, formulas, links, needs_of(query), summed_by(query), joins.seen(query)
    _READ[key] = (project.ephemeral, project.files, {t: project.columns.get(t) for t in tables}), read
    return read


def follow(graph: Graph, project: Project) -> dict[str, str]:
    """Add the column links, formulas and joins of all that dbt builds. Returns why it could not for some."""
    found: dict[str, set[ColumnEdge]] = {}
    joined: dict[str, joins.Found] = {}
    failed: dict[str, str] = {}
    for at, item in project.items.items():
        node = graph.nodes.get(at)
        if node is None or item["resource_type"] in ("source", "seed"):
            continue
        try:
            names, formulas, links, needs, summed, joined[at] = _read(at, project)
        except (SqlglotError, KeyError, ValueError, RecursionError) as error:
            node["columns_unknown"] = True
            failed[at] = " ".join(re.sub(r"\x1b\[\d*m", "", str(error)).split())
            continue
        found[at] = links
        project.built[at] = names
        project.adds |= {(at, name): need for name, need in zip(names, needs, strict=True)}
        project.summed |= summed
        project.columns.setdefault(at, names)  # The catalog may be older than the project.
        told = {c["name"]: c for c in node["columns"]}
        for name in names:  # Without a catalog the project names only what someone described.
            if name not in told and not name.startswith("_"):
                node["columns"].append(told.setdefault(name, {"name": name}))
        for name in formulas.keys() & told.keys():
            told[name]["formula"] = formulas[name]
    seen = {e for e in graph.column_edges if e[2] not in found}
    graph.column_edges = {e for e in seen.union(*found.values()) if e[0] in graph.nodes}
    joins.add(graph, project, joined)
    return failed


def open_query(
    sql: str, dialect: str, columns: dict[str, list[str]], itself: str = "",
    files: dict[str, exp.Table] | None = None,
) -> Scope:  # fmt: skip
    """Parse a query, spell out every `*` and which table each column belongs to, and find its SELECTs.

    With `files`, a file it reads gets the name of its table, and one that has none is an error.
    """
    tree = _from_scratch(parse_one(sql, dialect=dialect), itself)
    for read in [t for t in tree.find_all(exp.Table) if files is not None and _is_file(t)]:
        if (table := files.get(place := read.this.sql(dialect=dialect))) is None:
            raise ValueError(f"it reads {place}, and not exactly one source of the project is that file")
        for part in ("this", "db", "catalog"):
            read.set(part, table.copy().args.get(part))
    known: dict[str, Any] = {}
    for at in {table_of(t) for t in tree.find_all(exp.Table)} & columns.keys():
        if len(parts := at.split(".")) == 3:
            names = dict.fromkeys(columns[at], "text")
            known.setdefault(parts[0], {}).setdefault(parts[1], {})[parts[2]] = names
    query = qualify(  # Partial, because the catalog can be older than the query.
        tree, dialect=dialect, schema=known, allow_partial_qualification=True, identify=False,
        validate_qualify_columns=False,
    )  # fmt: skip
    scope = build_scope(query)
    if scope is None:
        raise ValueError("not a query")
    return scope


def _from_scratch(query: exp.Expression, itself: str) -> exp.Expression:
    """An incremental model asks its own table what it already has. Read it as if the table were empty."""
    for table in [t for t in query.find_all(exp.Table) if table_of(t) == itself]:
        where = table.find_ancestor(exp.Where)
        if where is None:
            nothing = exp.select("*").from_(table.copy()).where(exp.false())
            table.replace(nothing.subquery(table.alias_or_name))
            continue
        tests = list(where.this.flatten()) if isinstance(where.this, exp.And) else [where.this]
        kept = [t for t in tests if not any(x is table for x in t.find_all(exp.Table))]
        if kept:
            where.set("this", exp.and_(*kept))
        else:
            where.pop()
    return query


def table_of(table: exp.Table) -> str:
    return table_address(table.catalog, table.db, table.name)


class Query:
    """Walks the scopes sqlglot found. A scope is one SELECT; its sources are tables or other scopes."""

    def __init__(self, sql: str | None, project: Project, at: str):
        if not sql:
            raise ValueError("dbt saved no compiled SQL for it (`dbt compile` does)")
        self.dialect, self.ephemeral = project.dialect, project.ephemeral
        self.scope = open_query(sql, project.dialect, project.columns, at, project.files)
        self.names = [s.alias_or_name.lower() for s in self.scope.expression.selects]
        if ROWS in self.names:
            raise ValueError(
                "it selects *, and only catalog.json says what that is"
                " (`dbt docs generate`, in dbt 2 `dbt compile --write-catalog`)"
            )
        self.known: dict[tuple[int, int], Uses] = {}
        self.decided: dict[int, Uses] = {}
        self.asked: set[int] = set()

    def value(self, index: int, scope: Scope | None = None) -> Uses:
        """What one output column is made of, and what steers it."""
        scope = scope or self.scope
        key = (id(scope), index)
        if key not in self.known:
            self.known[key] = {}  # Ends a recursive CTE.
            if scope.set_operation_scopes:
                self.known[key] = _merge(self.value(index, s) for s in scope.set_operation_scopes)
            elif index < len(selects := scope.expression.selects):
                self.known[key] = self.uses(scope, selects[index].unalias())
            else:
                raise ValueError("a part of its UNION selects *, and nothing says what that is")
        return self.known[key]

    def rows(self, scope: Scope | None = None) -> Uses:
        """What decides which rows there are, all the way down to the tables."""
        scope = scope or self.scope
        if id(scope) in self.decided:
            return self.decided[id(scope)]
        self.decided[id(scope)] = {}
        found = [self.rows(s) for s in scope.set_operation_scopes]
        query = scope.expression
        if isinstance(query, exp.SetOperation) and query.args.get("distinct"):
            found += [_through("group_by", self.value(i, scope)) for i in range(len(query.selects))]
        if isinstance(query, exp.Select):
            args = query.args
            parts = [(args.get("where"), "filter"), (args.get("having"), "filter")]
            parts += [(args.get("qualify"), "filter"), (args.get("group"), "group_by")]
            parts += [(join.args.get("on"), "join") for join in args.get("joins") or []]
            if args.get("limit"):
                parts.append((args.get("order"), "sort"))
            if args.get("distinct"):
                parts += [(e, "group_by") for e in query.expressions]
            found += [self.uses(scope, part, role) for part, role in parts if part]
            for _, source in scope.selected_sources.values():
                if isinstance(source, Scope) and not self.ephemeral_model(source):
                    found.append(self.rows(source))
        self.decided[id(scope)] = _merge(found)
        return self.decided[id(scope)]

    def made_of(self, scope: Scope | None = None, grouped: bool = False) -> set[str]:
        """The tables without whose rows it would have fewer rows, or more. A table that is only looked up,
        with a left join, takes none away, and nor does one of several that name the same groups.
        """
        scope = scope or self.scope
        if id(scope) in self.asked:  # A recursive CTE.
            return set()
        self.asked.add(id(scope))
        args = scope.expression.args
        grouped = grouped or bool(args.get("group") or args.get("distinct"))
        if scope.set_operation_scopes:
            parts = [self.made_of(s, grouped) for s in scope.set_operation_scopes]
            found = set.intersection(*parts) if grouped else set.union(*parts)
        else:
            found, joins = set(), args.get("joins") or []
            sides = [j.side for j in joins]
            first = (args.get("from_") or args.get("from")) if not {"RIGHT", "FULL"} & {*sides} else None
            names = [first.this.alias_or_name] if first else []
            for i, join in enumerate(joins):
                if join.side in ("", "RIGHT") and not {"RIGHT", "FULL"} & {*sides[i + 1 :]}:
                    names.append(join.alias_or_name)
            asked = [args[part] for part in ("where", "having", "qualify") if args.get(part)]
            inner = {id(s.expression): s for s in scope.subquery_scopes}
            queries = [q for part in asked for q in find_all_in_scope(part, *exp.UNWRAPPED_QUERIES)]
            sources = [scope.sources.get(n) for n in names] + [inner.get(id(q)) for q in queries]
            for source in filter(None, sources):
                if isinstance(source, exp.Table):
                    found |= {table_of(source)} if source.name else set()
                elif ephemeral := self.ephemeral_model(source):
                    found.add(ephemeral)
                elif not isinstance(source.expression, exp.UDTF):
                    found |= self.made_of(source, grouped)
        self.asked.remove(id(scope))
        return found

    def formula(self, index: int) -> str | None:
        """How a column is calculated, where that happens. None for a copy."""
        found = self.spelled(index, self.scope)
        if found is None or isinstance(found, exp.Column):
            return None
        text = found.sql(dialect=self.dialect, comments=False)
        return text if len(text) <= LONGEST_FORMULA else text[:LONGEST_FORMULA] + "…"

    def spelled(self, index: int, scope: Scope, inside: tuple[int, ...] = ()) -> exp.Expression | None:
        """The names inside a query say more than their formulas, unless a column is made of its namesake.

        None where the parts of a UNION differ.
        """
        if id(scope) in inside:  # A recursive CTE.
            return None
        inside = (*inside, id(scope))
        if scope.set_operation_scopes:
            ways = [self.spelled(index, s, inside) for s in scope.set_operation_scopes]
            return ways[0] if all(way == ways[0] for way in ways) else None
        select = scope.expression.selects[index]
        whole = select.unalias()

        def spell(part: exp.Expression) -> exp.Expression:
            if not isinstance(part, exp.Column):
                return part
            source, inner = scope.sources.get(part.table), None
            same = part is whole or part.name == select.alias_or_name
            if same and isinstance(source, Scope) and not self.ephemeral_model(source):
                names = [s.alias_or_name for s in source.expression.selects]
                inner = self.spelled(names.index(part.name), source, inside) if part.name in names else None
            if inner is None:
                return exp.column(part.this.copy())
            return exp.paren(inner) if isinstance(inner, exp.Binary) and part is not whole else inner

        return spell(whole) if isinstance(whole, exp.Column) else whole.transform(spell)

    def uses(self, scope: Scope, expression: exp.Expression, role: str | None = None) -> Uses:
        """The origins of one expression. `role` overrides how they are used."""
        found = []
        for column in find_all_in_scope(expression, exp.Column):
            found.append(_through(role or _role(column, expression), self.origins(scope, column)))
        for star in find_all_in_scope(expression, exp.Star):
            if isinstance(star.parent, exp.Count):
                found.append(_through(role or "aggregation", self.counted(scope)))
        inner = {id(s.expression): s for s in scope.subquery_scopes}
        for query in find_all_in_scope(expression, *exp.UNWRAPPED_QUERIES):
            if sub := inner.get(id(query)):
                how = role or _role(query, expression)
                found += [_through(how, self.value(i, sub)) for i in range(len(query.selects))]
                found.append(dict.fromkeys(self.rows(sub), role or "conditional"))
        return _merge(found)

    def origins(self, scope: Scope, column: exp.Column) -> Uses:
        source, at = None, scope
        if not column.table:
            # ORDER BY may use the name of an output column.
            named = [s.alias_or_name.lower() for s in scope.expression.selects]
            if column.name.lower() in named and column.find_ancestor(exp.Order, exp.Select).key == "order":
                return self.value(named.index(column.name.lower()), scope)
            if len(scope.selected_sources) == 1:
                [(_, source)] = scope.selected_sources.values()
        while source is None and at is not None:  # A subquery may name a table of the query around it.
            source, at = at.sources.get(column.table), at.parent
        name = column.name.lower()
        if isinstance(source, exp.Table):
            return {(table_of(source), name): "identity"} if source.name else {}
        if source is None:
            raise ValueError(f"cannot tell which table has the column {column.name}")
        if ephemeral := self.ephemeral_model(source):
            return {(ephemeral, name): "identity"}
        if isinstance(source.expression, exp.UDTF):
            return _through("transformation", self.uses(source.parent or source, source.expression))
        names = [s.alias_or_name.lower() for s in source.expression.selects]
        if name not in names and (whole := _whole(source)):
            return self.origins(source, exp.column(name, table=whole))
        if name not in names:
            raise ValueError(f"cannot tell where the column {column.name} comes from")
        return self.value(names.index(name), source)

    def counted(self, scope: Scope) -> Uses:
        """The tables whose rows a count(*) counts."""
        if scope.set_operation_scopes:
            return _merge(self.counted(s) for s in scope.set_operation_scopes)
        found: list[Uses] = []
        for _, source in scope.selected_sources.values():
            if isinstance(source, exp.Table):
                found.append({(table_of(source), ROWS): "identity"} if source.name else {})
            elif ephemeral := self.ephemeral_model(source):
                found.append({(ephemeral, ROWS): "identity"})
            elif not isinstance(source.expression, exp.UDTF):
                found.append(self.counted(source))
        return _merge(found)

    def ephemeral_model(self, source: Scope) -> str | None:
        parent = source.expression.parent
        name = parent.alias if isinstance(parent, exp.CTE) else ""
        return self.ephemeral.get(name.removeprefix(EPHEMERAL)) if name.startswith(EPHEMERAL) else None


def _whole(scope: Scope) -> str | None:
    """The one table a query hands on with `select *`, so that every column it lacks must come from there."""
    if scope.set_operation_scopes or len(scope.selected_sources) != 1:
        return None
    stars = [s for s in scope.expression.selects if s.is_star]
    if len(stars) != 1 or any(
        s.args.get("replace") or s.args.get("rename") for s in stars[0].find_all(exp.Star)
    ):
        return None
    return next(iter(scope.selected_sources))


def _merge(many: Iterable[Uses]) -> Uses:
    """An origin used in more than one way keeps the one that says most about the value."""
    out: Uses = {}
    for uses in many:
        for origin, how in uses.items():
            if origin not in out or _weight(how) > _weight(out[origin]):
                out[origin] = how
    return out


def _weight(how: str) -> int:
    return CARRIES.index(how) if how in CARRIES else -1


def _through(outer: str, inner: Uses) -> Uses:
    """How the origins of a column are used when the column itself is used as `outer`."""

    def both(how: str) -> str:
        if how not in CARRIES or outer == "identity":
            return how
        return outer if outer not in CARRIES or how != "aggregation" else how

    return {origin: both(how) for origin, how in inner.items()}


def _role(part: exp.Expression, whole: exp.Expression) -> str:
    """How a column is used inside an expression, from what stands around it."""
    if part is whole:
        return "identity"
    how, child = "transformation", part
    while child is not whole:
        parent, place = child.parent, child.arg_key
        if isinstance(parent, exp.If | exp.Case) and place == "this":
            return "conditional"
        if isinstance(parent, exp.Filter) and place == "expression":
            return "conditional"
        if isinstance(parent, exp.Window) and place != "this":
            return "window"
        if isinstance(parent, exp.AggFunc):
            how = "aggregation"
        child = parent
    return how
