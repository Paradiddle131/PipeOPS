"""What the well-known dbt tests refuse, as SQL about a row."""

from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

TIMES = "_pipeops_times"  # How often the values in `alike` are there.


@dataclass
class Rule:
    fails: str  # SQL that holds for a refused row of `t`.
    columns: list[str] = field(default_factory=list)
    alike: list[str] = field(default_factory=list)  # Rows with the same values in these are counted.
    free: list[str] = field(default_factory=list)  # SQL that somebody wrote.
    empty: bool = False  # There is no value to show.


def rule_of(test: dict[str, Any], dialect: str = "", other: str | None = None) -> Rule | None:
    """What it refuses. `other` is the table that a relationship points at."""
    about = test.get("test_metadata") or {}
    told, name = about.get("kwargs") or {}, about.get("name") or ""
    column = plain(told.get("column_name") or test.get("column_name"))
    there = f"t.{_quoted(column, dialect)}"
    if name == "not_null" and column:
        return Rule(f"{there} is null", [column], empty=True)
    if name == "unique" and column:
        return Rule(f"{there} is not null and t.{TIMES} > 1", [column], [column])
    if name == "accepted_values" and column and (values := told.get("values")):
        as_text = told.get("quote", True)
        listed = [exp.Literal.string(str(v)).sql(dialect=dialect) if as_text else str(v) for v in values]
        return Rule(f"{there} not in ({', '.join(listed)})", [column], free=[] if as_text else listed)
    if name == "relationships" and column and (points_at := plain(told.get("field"))):
        same = f"p.{_quoted(points_at, dialect)} = {there}"
        found = f"select 1 from {other} as p where {same}"
        return Rule(f"{there} is not null and not exists ({found})", [column])
    if name == "accepted_range" and column:
        same = "=" if told.get("inclusive", True) else ""
        limits = [(f">{same}", told.get("min_value")), (f"<{same}", told.get("max_value"))]
        kept = [f"{there} {sign} {limit}" for sign, limit in limits if limit is not None]
        free = [str(limit) for _, limit in limits if limit is not None]
        return Rule(f"not ({' and '.join(kept)})", [column], free=free) if kept else None
    if name == "expression_is_true" and (said := told.get("expression")):
        said = f"{there} {said}" if column else str(said)
        return Rule(f"not ({said})", [column] if column else [], free=[said])
    together = told.get("combination_of_columns") or told.get("columns")
    if "unique" in name and together and isinstance(together, list):
        names = [plain(c) for c in together]
        return Rule(f"t.{TIMES} > 1", names, names)
    return None


def plain(column: str | None) -> str:
    return (column or "").strip('"`').lower()


def can_tell(test: dict[str, Any]) -> bool:
    return bool(rule := rule_of(test)) and not any("{{" in sql for sql in [*rule.free, where_of(test)])


def where_of(test: dict[str, Any]) -> str:
    return str((test.get("config") or {}).get("where") or "")


def _quoted(name: str, dialect: str) -> str:
    return exp.to_identifier(name, quoted=True).sql(dialect=dialect)
