"""Which columns of the loaded tables could stop holding values without any dbt test noticing, although a
dashboard or file is made from them.

Goes by what each test reads, so a test that nobody can read counts as noticing. Rows that never come are not
looked at here: `counts` and `gaps` see those.
"""

from dataclasses import dataclass
from typing import Any

from sqlglot import exp
from sqlglot.errors import SqlglotError

from .columns import Origin, Project, Query, table_of
from .dbt import tested, uncut
from .graph import ROWS, Graph
from .reach import Cell, cells, uses

PASS_NULLS = ("accepted_values", "relationships", "unique")  # Tests of dbt itself that skip missing values.
Read = tuple[set[Origin], set[str]]  # The columns a test looks at, and all tables in its query.
_READ: dict[tuple[str, str, frozenset[Origin]], Read] = {}  # Parsing is slow for `live`.


@dataclass
class Test:
    reads: set[Origin]
    before: dict[str, set[str]]  # By each table it reads, the others that this one is made of.

    def notices(self, missing: dict[Cell, int]) -> bool:
        """Whether missing values can make it fail. One that compares two tables, one made of the other, only
        sees what went wrong between them: what was wrong before is the same in both.
        """
        hit = {at for at, name in self.reads if (at, name) in missing or (at, ROWS) in missing}
        if not any(self.before.values()):
            return bool(hit)
        return any((before := self.before.get(at)) and not before & hit for at in hit)


def add(graph: Graph, project: Project) -> None:
    tests = _tests(graph, project)
    if not tests:
        return
    used = uses(graph)
    delivered = {at for at, node in graph.nodes.items() if node["stage"] == "output"}
    for at, item in project.items.items():
        if item["resource_type"] != "source" or at not in graph.nodes:
            continue
        for column in graph.nodes[at]["columns"]:
            missing = cells(used, {at: [column["name"]]})
            if delivered & {to for to, _ in missing} and not any(t.notices(missing) for t in tests):
                column["unwatched"] = True


def _tests(graph: Graph, project: Project) -> list[Test]:
    named = {item["unique_id"]: at for at, item in project.items.items()}
    found = []
    for item in project.tests:
        if (item.get("test_metadata") or {}).get("name") in PASS_NULLS:
            continue
        reads, tables = _reads(item, project, named)
        several = tables & graph.nodes.keys() if len(tables) > 1 else set()
        found.append(Test(reads, {at: graph.behind([at]) & several - {at} for at in several}))
    return found


def _reads(item: dict[str, Any], project: Project, named: dict[str, str]) -> Read:
    sql = next(iter(project.ran.get(item["unique_id"], [])), None) or uncut(item.get("compiled_code")) or ""
    # Where the query says nothing, dbt has the name of the column if the test is about one.
    own, column = named.get(tested(item)), (item.get("column_name") or "").lower()
    needs = {named[key] for key in item["depends_on"]["nodes"] if key in named}
    known = frozenset(
        (at, name)
        for at in needs for name in project.columns.get(at, [])
        if not column or at != own or name == column
    )  # fmt: skip
    if (key := (sql, project.dialect, known)) not in _READ:
        try:
            query = Query(sql.strip().rstrip(";"), project, "")
            reads = set(query.rows()).union(*(query.value(i) for i in range(len(query.names))))
            _READ[key] = reads, {table_of(t) for t in query.scope.expression.find_all(exp.Table) if t.db}
        except (SqlglotError, KeyError, ValueError, RecursionError):
            _READ[key] = set(known), set()
    return _READ[key]
