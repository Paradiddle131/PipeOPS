"""Columns that a data contract or BigQuery itself marks as personal, whatever dbt says of them.

Contracts follow the Open Data Contract Standard. BigQuery's tables are what `bq show --format=json` prints. A
mark is only ever added: where dbt says a column is not personal, or says nothing, the stricter one counts.
"""

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import yaml

from .graph import ConfigError, Graph, table_address

OPEN = (
    "public",
    "internal",
)  # The standard leaves the words free, so one that nobody knows counts as strict.
Marked = tuple[str, set[str], list[str]]  # table, the schemas it may be in, columns


def add(graph: Graph, files: Iterable[Path]) -> list[str]:
    """Put `pii` on every marked column. Returns the marked tables that the graph does not have."""
    missing = []
    for table, schemas, names in (found for file in files for found in _read(file)):
        places = _places(graph, table, schemas)
        for at in places:
            graph.mark(at, names)
        if not places:
            missing.append(table)
    return missing


def _places(graph: Graph, table: str, schemas: set[str]) -> list[str]:
    """A contract may name another database or schema than this copy of the platform has."""
    tables = [at for at in graph.nodes if not at.startswith("exposure.") and not {*":/"} & {*at}]
    named = [at for at in tables if f".{at}".endswith(f".{table}")]
    return [at for at in named if {*at.split(".")[:-1]} & schemas] or named


def _read(file: Path) -> Iterator[Marked]:
    docs = list(_documents(file))
    for doc in docs:
        if isinstance(doc, dict) and "tableReference" in doc:
            at = doc["tableReference"]
            fields = (doc.get("schema") or {}).get("fields") or []
            names = [f["name"].lower() for f in fields if _has_policy(f)]
            found = [(table_address(at["tableId"]), {at["datasetId"].lower()}, names)]
        elif isinstance(doc, dict) and doc.get("kind") == "DataContract":
            schemas = {
                str(s[k]).lower() for s in doc.get("servers") or [] for k in ("schema", "dataset") if s.get(k)
            }
            found = [
                (
                    table_address(*(table.get("physicalName") or table["name"]).split(".")),
                    schemas,
                    [_name(p) for p in table.get("properties") or [] if _is_strict(p)],
                )
                for table in doc.get("schema") or []
            ]
        else:
            raise ConfigError(f"{file} is neither a data contract (ODCS 3) nor from `bq show --format=json`")
        yield from (one for one in found if one[2])


def _documents(file: Path) -> Iterator[Any]:
    """`bq show` prints one table, so a file may hold several one after the other."""
    text = file.read_text().strip()
    try:
        if not text.startswith("{"):
            yield yaml.safe_load(text)
        while text.startswith("{"):
            doc, end = json.JSONDecoder().raw_decode(text)
            yield doc
            text = text[end:].strip()
    except (yaml.YAMLError, json.JSONDecodeError) as error:
        raise ConfigError(f"{file} can't be read: {error}") from None


def _name(column: dict[str, Any]) -> str:
    return (column.get("physicalName") or column["name"]).strip('"`').lower()


def _has_policy(field: dict[str, Any]) -> bool:
    """A field inside a column marks the whole column."""
    tagged = (field.get("policyTags") or {}).get("names")
    return bool(tagged) or any(_has_policy(f) for f in field.get("fields") or [])


def _is_strict(column: dict[str, Any]) -> bool:
    said = str(column.get("classification") or "public").strip().lower()
    inside = [*(column.get("properties") or []), *filter(None, [column.get("items")])]
    return said not in OPEN or any(_is_strict(c) for c in inside)
