"""Read Power BI from its files, which needs no Power BI account.

A report is a `.pbix` or `.pbit` file. As a project, or in a workspace that Fabric syncs to git, it is two
folders: a `.SemanticModel` with the tables it loads and a `.Report` with what each page shows. All become the
records that DataHub's own Power BI reader would write, so `datahub.py` places them. Only names are read,
never data.
"""

import io
import json
import re
import sys
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from . import mquery
from .datahub import Records

HEAD = re.compile(r"(\w+)(?:\s+('(?:[^']|'')*'|[^\s=:']+))?\s*(?:([=:])\s*(.*))?$", re.DOTALL)
FENCE = "```"
DAX_NOISE = re.compile(r'"(?:[^"]|"")*"|/\*.*?\*/|(?://|--)[^\n]*', re.DOTALL)
DAX_FIELD = re.compile(r"(?:'((?:[^']|'')+)'|([^\W\d][\w.]*))?\s*\[((?:[^\]]|\]\])+)\]")
DAX_TABLE = re.compile(r"'((?:[^']|'')+)'|([^\W\d][\w.]*)(?!\s*[(\w.])")
DAX_PLACE = re.compile(r"('(?:[^']|'')+'|[^'.]+)\.('(?:[^']|'')+'|[^'.]+)")
CATALOG = re.compile(r"(?:initial catalog|semanticmodelname)\s*=\s*\"?([^;\"]+)", re.IGNORECASE)

Place = Path | zipfile.Path
Field = tuple[str, str]  # A table of the model, and a column or measure in it.


@dataclass
class Table:
    name: str
    columns: dict[str, str] = field(default_factory=dict)  # With the name each has in the source.
    formulas: dict[str, str] = field(default_factory=dict)  # Calculated columns, in DAX.
    measures: dict[str, str] = field(default_factory=dict)
    queries: list[str] = field(default_factory=list)  # In Power Query.
    made_of: str = ""  # The DAX of a calculated table.


@dataclass
class Model:
    name: str
    tables: dict[str, Table] = field(default_factory=dict)
    shared: dict[str, str] = field(default_factory=dict)
    joined: list[list[Field]] = field(default_factory=list)  # The two columns of every relationship.

    def origins(self, table: Table) -> tuple[list[mquery.Found], bool]:
        """What each of its queries reads, and whether all of that is known."""
        shared = self.shared | {t.name: t.queries[0] for t in self.tables.values() if t.queries}
        found = [mquery.read(query, shared) for query in table.queries]
        # A table without a query is a group of calculations, unless no query of this model could be read.
        told = shared or table.made_of or not table.columns
        return found, bool(told) and not any(f.unclear for f in found)

    def refer(self, dax: str, home: str) -> tuple[set[str], set[Field]]:
        """The tables and fields a formula in table `home` names."""
        dax = DAX_NOISE.sub(" ", dax)
        named, fields = set(), set()
        for quoted, plain, name in DAX_FIELD.findall(dax):
            table, name = quoted.replace("''", "'") or plain, name.replace("]]", "]")
            if table in self.tables:
                fields.add((table, name))
            elif at := next((t for t in self.tables.values() if name in t.measures), None):
                fields.add((at.name, name))
            elif not table and home in self.tables and name in self._names(home):
                fields.add((home, name))
        for quoted, plain in DAX_TABLE.findall(DAX_FIELD.sub(" ", dax)):
            if (table := quoted.replace("''", "'") or plain) in self.tables:
                named.add(table)
        return named, fields

    def _names(self, table: str) -> set[str]:
        return {*self.tables[table].columns, *self.tables[table].formulas}

    def behind(self, fields: set[Field], tables: set[str]) -> set[str]:
        """The tables that give rows, once every formula is followed."""
        out, seen = set(), set()
        todo: list[tuple[str, str | None]] = [*fields, *((t, None) for t in tables)]
        while todo:
            at = todo.pop()
            table, name = self.tables.get(at[0]), at[1]
            if at in seen or not table:
                continue
            seen.add(at)
            formula = table.measures.get(name) if name else None
            if formula is None:
                out.add(table.name)
                formula = table.formulas.get(name) if name else None
            if formula:
                named, used = self.refer(formula, table.name)
                todo += [*used, *((t, None) for t in named)]
        return out


def _objects(text: str) -> Iterator[tuple[int, str, str, str]]:
    """Every line of a TMDL file as depth, keyword, name and value, a formula of many lines as one."""
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].expandtabs(4)
        depth, said = (len(line) - len(line.lstrip())) // 4, line.strip()
        i += 1
        if said.startswith("///") or not (match := HEAD.match(said)):
            continue
        word, name, sign, value = (part or "" for part in match.groups())
        if sign == "=":
            block = []
            if value.startswith(FENCE):
                while i < len(lines) and lines[i].strip() != FENCE:
                    block.append(lines[i])
                    i += 1
                value, i = "", i + 1
            # A formula stands two steps in from what it belongs to, and a property one.
            while i < len(lines) and (not lines[i].strip() or _depth(lines[i]) > depth + 1):
                block.append(lines[i])
                i += 1
            value = "\n".join([value.strip("`"), *block]).strip()
        yield depth, word, _unquote(name), value


def _depth(line: str) -> int:
    line = line.expandtabs(4)
    return (len(line) - len(line.lstrip())) // 4


def _unquote(name: str) -> str:
    return name[1:-1].replace("''", "'") if name[:1] == "'" else name


def _read_tmdl(model: Model, text: str) -> None:
    table: Table | None = None
    column, kind, entity = "", "", {}
    for depth, word, name, value in _objects(text):
        if depth == 0:
            _load_entity(table, entity)
            table, column, kind, entity = None, "", "", {}
            if word == "table":
                table = model.tables.setdefault(name, Table(name))
            elif word == "expression":
                model.shared[name] = value
            elif word == "relationship":
                model.joined.append([])
        elif depth == 1 and word in ("fromColumn", "toColumn") and model.joined:
            if match := DAX_PLACE.fullmatch(value):
                model.joined[-1].append((_unquote(match[1]), _unquote(match[2])))
        elif table and depth == 1:
            _load_entity(table, entity)
            column, kind, entity = "", "", {}
            if word == "column" and value:
                table.formulas[name] = value
            elif word == "column":
                column = name
                table.columns[name] = name
            elif word == "measure":
                table.measures[name] = value
            elif word == "partition":
                kind = value
        elif table and depth == 2 and column and word == "sourceColumn":
            table.columns[column] = _unquote(value)
        elif table and kind and word == "source" and value:
            if kind == "calculated":
                table.made_of = value
            else:
                table.queries.append(value)
        elif table and kind == "entity" and word in ("entityName", "schemaName", "expressionSource"):
            entity[word] = _unquote(value)
    _load_entity(table, entity)


def _load_entity(table: Table | None, entity: dict[str, str]) -> None:
    """A table that Direct Lake reads in place, written as the query that would load it."""
    if table and entity.get("entityName"):
        steps = {"Schema": entity.get("schemaName"), "Item": entity["entityName"]}
        chosen = ", ".join(f'{key}="{value}"' for key, value in steps.items() if value)
        source = entity.get("expressionSource", "").replace('"', '""')
        table.queries.append(f'#"{source}"{{[{chosen}]}}[Data]')


def _read_bim(model: Model, text: str) -> None:
    """The same model as one JSON file."""

    def lines(said: Any) -> str:
        return "\n".join(said) if isinstance(said, list) else said

    said = json.loads(text)["model"]
    for shared in said.get("expressions", []):
        model.shared[shared["name"]] = lines(shared.get("expression"))
    for pair in said.get("relationships", []):
        sides = [(pair.get(f"{side}Table"), pair.get(f"{side}Column")) for side in ("from", "to")]
        model.joined.append([side for side in sides if all(side)])
    for entry in said.get("tables", []):
        table = model.tables[entry["name"]] = Table(entry["name"])
        for column in entry.get("columns", []):
            if formula := lines(column.get("expression")):
                table.formulas[column["name"]] = formula
            elif name := column.get("name"):
                table.columns[name] = column.get("sourceColumn") or name
        for measure in entry.get("measures", []):
            table.measures[measure["name"]] = lines(measure.get("expression"))
        for partition in entry.get("partitions", []):
            source = partition.get("source", {})
            if source.get("type") == "calculated":
                table.made_of = lines(source.get("expression"))
            elif source.get("type") == "entity":
                _load_entity(table, source)
            elif query := lines(source.get("expression") or source.get("query")):
                table.queries.append(query)


def read_model(folder: Path) -> Model:
    model = Model(folder.stem)
    for path in sorted(folder.rglob("*.tmdl")):
        _read_tmdl(model, path.read_text("utf-8-sig"))
    if (bim := folder / "model.bim").exists():
        _read_bim(model, bim.read_text("utf-8-sig"))
    return model


def _read_archive(path: Path, inside: Place) -> Model | None:
    """The model inside a `.pbit` as JSON, or inside a `.pbix` in a format that `pbixray` opens."""
    model = Model(path.stem)
    if (template := inside / "DataModelSchema").exists():
        _read_bim(model, template.read_text("utf-16-le").lstrip("\ufeff"))
    elif not (inside / "DataModel").exists():
        return None  # It shows a model that is published elsewhere.
    else:
        try:
            from pbixray import PBIXRay
        except ImportError:
            print(
                f"pipeops: {path.name} needs `pip install pipeops[pbix]` to say its sources", file=sys.stderr
            )
            return None
        found = PBIXRay(str(path))

        def rows(facts: Any) -> list[dict[str, Any]]:
            return [
                {k: v if isinstance(v, str) else "" for k, v in r.items()} for r in facts.to_dict("records")
            ]

        def table(name: str) -> Table:
            return model.tables.setdefault(name, Table(name))

        for at in rows(found.schema):
            table(at["TableName"]).columns[at["ColumnName"]] = at["ColumnName"]
        for at in rows(found.dax_columns):
            table(at["TableName"]).columns.pop(at["ColumnName"], None)
            table(at["TableName"]).formulas[at["ColumnName"]] = at["Expression"]
        for at in rows(found.dax_measures):
            table(at["TableName"]).measures[at["Name"]] = at["Expression"]
        for at in rows(found.dax_tables):
            table(at["TableName"]).made_of = at["Expression"]
        for at in rows(found.power_query):
            table(at["TableName"]).queries.append(at["Expression"] or "")
        for at in rows(found.m_parameters):
            model.shared[at["ParameterName"]] = at["Expression"]
        if (mashup := inside / "DataMashup").exists():  # Older files keep their queries apart.
            raw = mashup.read_bytes()
            size = int.from_bytes(raw[4:8], "little")
            with zipfile.ZipFile(io.BytesIO(raw[8 : 8 + size])) as parts:
                model.shared |= mquery.section(parts.read("Formulas/Section1.m").decode("utf-8-sig"))
            for at in model.tables.values():
                if not at.queries and not at.made_of and at.name in model.shared:
                    at.queries.append(model.shared[at.name])
    return model


@dataclass
class Page:
    name: str
    tables: set[str] = field(default_factory=set)
    fields: set[Field] = field(default_factory=set)

    def look(self, said: Any, aliases: dict[str, str]) -> None:
        """Collect every field that a visual, a filter or a title names, however deep."""
        if isinstance(said, str) and said[:1] in ("{", "["):  # Older reports keep JSON inside JSON.
            try:
                said = json.loads(said)
            except ValueError:
                return
        if isinstance(said, list):
            for item in said:
                self.look(item, aliases)
        elif isinstance(said, dict):
            if isinstance(given := said.get("From"), list):
                aliases = aliases | {f["Name"]: f["Entity"] for f in given if f.get("Entity")}
            if table := self._table(said, aliases):
                self.tables.add(table)
            inner = said.get("Expression")
            if (name := said.get("Property")) and isinstance(inner, dict):
                if table := self._table(inner.get("SourceRef"), aliases):
                    self.fields.add((table, name))
                    return
            for value in said.values():
                self.look(value, aliases)

    @staticmethod
    def _table(said: Any, aliases: dict[str, str]) -> str | None:
        if not isinstance(said, dict):
            return None
        source = said.get("Source")
        return said.get("Entity") or (aliases.get(source) if isinstance(source, str) else None)


def _json(path: Place, encoding: str = "utf-8-sig") -> dict[str, Any]:
    return json.loads(path.read_text(encoding)) if path.exists() else {}


def _inside(folder: Place) -> list[Place]:
    return sorted(folder.iterdir(), key=str) if folder.exists() else []


def read_pages(folder: Place) -> list[Page]:
    pages = []
    if legacy := _json(folder / "report.json") or _json(folder / "Layout", "utf-16-le"):
        for section in sorted(legacy.get("sections", []), key=lambda s: s.get("ordinal", 0)):
            pages.append(page := Page(section.get("displayName") or section["name"]))
            page.look({k: section.get(k) for k in ("visualContainers", "filters")}, {})
        return pages
    home = folder / "definition" / "pages"
    order = _json(home / "pages.json").get("pageOrder", [])
    found = {at.name: at for at in _inside(home) if (at / "page.json").exists()}
    for name in [*(n for n in order if n in found), *(n for n in found if n not in order)]:
        about = _json(found[name] / "page.json")
        pages.append(page := Page(about.get("displayName") or name))
        page.look(about, {})
        for visual in _inside(found[name] / "visuals"):
            page.look(_json(visual / "visual.json"), {})
    return pages


def _with_own_measures(model: Model, folder: Place) -> Model:
    """A report can add measures of its own to a model it shares."""
    tables = dict(model.tables)
    for entry in _json(folder / "definition" / "reportExtensions.json").get("entities", []):
        known = tables.get(entry["name"], Table(entry["name"]))
        own = {m["name"]: m.get("expression", "") for m in entry.get("measures", [])}
        tables[entry["name"]] = replace(known, measures=known.measures | own)
    return replace(model, tables=tables)


class _Writer:
    def __init__(self, records: Records):
        self.records = records

    @staticmethod
    def dataset(platform: str, *path: str) -> str:
        return f"urn:li:dataset:(urn:li:dataPlatform:{platform},{'.'.join(path)},PROD)"

    def model(self, key: str, model: Model) -> None:
        for table in model.tables.values():
            above, fields = set(), []
            here = self.dataset("powerbi", key, table.name)
            read, known = model.origins(table)
            if not known:
                above.add(self.dataset("powerbi", key, table.name, "?"))
            for query, found in zip(table.queries, read, strict=True):
                origins = {self.dataset(o.platform, *o.path) for o in found.origins}
                above |= origins
                if len(origins) == 1:
                    old = mquery.renamed(query)
                    for name, source in table.columns.items():
                        fields.append(_copied(*origins, old.get(source, source), here, name))
            if table.made_of:
                named, used = model.refer(table.made_of, table.name)
                named |= {t for t, _ in used} - {table.name}
                above |= {self.dataset("powerbi", key, t) for t in named if self._sourced(model, t)}
                for name, source in table.columns.items():
                    if match := DAX_FIELD.fullmatch(source):
                        origin = self.dataset("powerbi", key, _unquote(match[1] or match[2] or ""))
                        fields.append(_copied(origin, match[3], here, name))
            fields += self._formulas(key, model, table)
            lineage = {"upstreams": [{"dataset": a} for a in sorted(above)], "fineGrainedLineages": fields}
            self.records.about[here]["upstreamLineage"] = lineage
            self.records.about[here]["asItIs"] = all(mquery.as_it_is(q) for q in table.queries)

    def _formulas(self, key: str, model: Model, table: Table) -> list[dict[str, Any]]:
        out = []
        for name, formula in {**table.formulas, **table.measures}.items():
            _, used = model.refer(formula, table.name)
            above = [_field(self.dataset("powerbi", key, t), c) for t, c in sorted(used)]
            to = _field(self.dataset("powerbi", key, table.name), name)
            out.append({"upstreams": above, "downstreams": [to]})
        return out

    def _sourced(self, model: Model, name: str, seen: frozenset[str] = frozenset()) -> bool:
        """False for a table with its rows typed in or calculated, such as a calendar."""
        table = model.tables.get(name)
        if not table or name in seen:
            return False
        read, known = model.origins(table)
        if not known or any(found.origins for found in read):
            return True
        named, used = model.refer(table.made_of, name)
        return any(self._sourced(model, t, seen | {name}) for t in named | {t for t, _ in used})

    def report(self, key: str, name: str, home: str, model: Model | None, pages: list[Page]) -> None:
        charts = []
        for table in model.tables.values() if model else ():
            lineage = self.records.about[self.dataset("powerbi", home, table.name)]
            known = lineage.setdefault("upstreamLineage", {}).setdefault("fineGrainedLineages", [])
            known += [f for f in self._formulas(home, model, table) if f not in known]
        for i, page in enumerate(pages):
            info: dict[str, Any] = {"title": page.name, "inputs": []}
            urn = f"urn:li:chart:(powerbi,{key}.{i})"
            if model:
                tables = model.behind(page.fields, page.tables)
                info["inputs"] = [
                    self.dataset("powerbi", home, t) for t in sorted(tables) if self._sourced(model, t)
                ]
                joined = [pair for pair in model.joined if len(pair) == 2 and {t for t, _ in pair} <= tables]
                used = [
                    {"schemaFieldUrn": _field(self.dataset("powerbi", home, t), c)}
                    for t, c in sorted(page.fields.union(*joined))
                ]
                self.records.about[urn]["inputFields"] = {"fields": used}
                info["readsNothing"] = not info["inputs"] and all(t in model.tables for t in page.tables)
            elif page.fields or page.tables:
                info["inputs"] = [self.dataset("powerbi", home, "?")]
            else:
                info["readsNothing"] = True
            self.records.about[urn]["chartInfo"] = info
            charts.append(urn)
        loaded = [t for t in model.tables if self._sourced(model, t)] if model else ["?"]
        urn = f"urn:li:dashboard:(powerbi,{key})"
        self.records.about[urn]["subTypes"] = {"typeNames": ["Report"]}
        self.records.about[urn]["dashboardInfo"] = {
            "title": name, "charts": charts, "datasets": [self.dataset("powerbi", home, t) for t in loaded],
        }  # fmt: skip


def _field(dataset: str, name: str) -> str:
    return f"urn:li:schemaField:({dataset},{name})"


def _copied(origin: str, source: str, to: str, name: str) -> dict[str, Any]:
    return {"upstreams": [_field(origin, source)], "downstreams": [_field(to, name)]}


def collect(places: list[Path]) -> Records:
    """Every report in these folders and files. One whose model is not there is kept, its source unknown."""
    writer = _Writer(Records([]))
    models: dict[Path, tuple[str, Model]] = {}
    reports = []
    for place in places:
        if not place.exists():
            raise FileNotFoundError(f"no Power BI files at {place}")
        for path in sorted(p.resolve() for p in (place.rglob("*") if place.is_dir() else [place])):
            if path.suffix in (".SemanticModel", ".Dataset") and path not in models:
                models[path] = (_key(path, [key for key, _ in models.values()]), read_model(path))
                writer.model(*models[path])
            elif path.suffix in (".Report", ".pbix", ".pbit") and path not in reports:
                reports.append(path)
    taken: list[str] = []
    for path in reports:
        taken.append(key := _key(path, taken))
        if path.suffix == ".Report":
            said = _json(path / "definition.pbir").get("datasetReference", {})
            home, model = _model_of(path, said, models)
            pages = read_pages(path)
            if model:
                model = _with_own_measures(model, path)
        else:
            with zipfile.ZipFile(path) as archive:
                inside = zipfile.Path(archive)
                home, model = f"{key}.file", _read_archive(path, inside)
                if model:
                    writer.model(home, model)
                elif live := _json(inside / "Connections").get("Connections"):
                    said = {"byConnection": {"connectionString": live[0].get("ConnectionString")}}
                    home, model = _model_of(path, said, models)
                pages = read_pages(inside / "Report")
        writer.report(key, path.stem, home, model, pages)
    return writer.records


def _key(path: Path, taken: list[str]) -> str:
    """Its name, and with its folder when another has the same name."""
    return path.stem if path.stem not in taken else f"{path.parent.name}/{path.stem}"


def _model_of(
    report: Path, said: dict[str, Any], models: dict[Path, tuple[str, Model]]
) -> tuple[str, Model | None]:
    if at := (said.get("byPath") or {}).get("path"):
        found = models.get((report / unquote(at)).resolve())
    else:
        catalog = CATALOG.search((said.get("byConnection") or {}).get("connectionString") or "")
        named = [m for m in models.values() if catalog and m[1].name.casefold() == catalog[1].casefold()]
        found = named[0] if len(named) == 1 else None
    return found or (f"{report.stem}/elsewhere", None)
