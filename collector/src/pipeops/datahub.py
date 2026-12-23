"""Read what DataHub's ingestion saved to a file: dashboards at one end, source systems at the other.

`datahub ingest` reads Power BI, Tableau, Superset, Fivetran and many others without a server, and writes one
format. A dashboard becomes one node with its charts as `parts`; so does a source system with its tables.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .config import Config
from .graph import ROWS, Graph, table_address, uri_address

DATASET = re.compile(r"urn:li:dataset:\(urn:li:dataPlatform:([^,]+),(.*),\w+\)")
FIELD = re.compile(r"urn:li:schemaField:\((urn:li:.*\)),([^()]*(?:\([^()]*\)[^()]*)*)\)")
FILES = {"file", "folder", "web", "sharepoint", "s3", "gcs", "abs"}
# How a tool's sync is usually called differs from how the platform is.
PLACES = {"file": "Files on a computer", "folder": "Folders on a computer", "web": "Web pages"}
WORDS = re.compile(r"\w+")
COUNTS = ("count", "count(*)")  # What tools call the number of rows.
WAREHOUSES = {"postgres": {"postgres", "redshift"}, "databricks": {"databricks", "unity-catalog", "hive"}}


def _name(urn: str) -> str:
    """`urn:li:dashboard:(superset,1)` and `urn:li:corpuser:jane` by their last part."""
    return urn.rstrip(")").rsplit("," if "," in urn else ":", 1)[-1]


def _urns(items: Any) -> list[str]:
    """Links come as text, as {"string": …}, or as edges."""
    found = [i if isinstance(i, str) else i.get("destinationUrn") or i.get("string") for i in items or []]
    return [f for f in found if f]


class Records:
    """Every fact in the files, by the thing it is about and by its kind."""

    def __init__(self, files: Iterable[Path]):
        self.about: dict[str, dict[str, Any]] = defaultdict(dict)
        for path in files:
            for record in json.loads(path.read_text()):
                if snapshot := record.get("proposedSnapshot"):
                    snapshot = next(iter(snapshot.values()))
                    for aspect in snapshot["aspects"]:
                        for kind, value in aspect.items():
                            kind = kind.rsplit(".", 1)[-1]
                            self.about[snapshot["urn"]][kind[0].lower() + kind[1:]] = value
                elif value := (record.get("aspect") or {}).get("json"):
                    self._add(record, value)

    def _add(self, record: dict[str, Any], value: Any) -> None:
        facts = self.about[record["entityUrn"]]
        if record.get("changeType") != "PATCH":
            facts[record["aspectName"]] = value
            return
        for change in value if isinstance(value, list) else value.get("patch", []):
            if change["op"] == "add":
                field, *key = change["path"].strip("/").split("/", 1)
                into = facts.setdefault(record["aspectName"], {})
                if not key:
                    into[field] = change["value"]
                elif isinstance(into.setdefault(field, []), list):
                    into[field].append(change["value"])

    def of(self, kind: str) -> list[str]:
        gone = {u for u, facts in self.about.items() if (facts.get("status") or {}).get("removed")}
        return [u for u in self.about if u.startswith(f"urn:li:{kind}:") and u not in gone]

    def get(self, urn: str, kind: str) -> dict[str, Any]:
        return self.about.get(urn, {}).get(kind) or {}


class Reader:
    def __init__(
        self, records: Records, tables: Graph, warehouse: str, config: Config, graph: Graph, by: str
    ):
        self.records, self.tables, self.config = records, tables, config
        self.graph, self.by = graph, [by]
        self.home = WAREHOUSES.get(warehouse, {warehouse})
        self.up: dict[str, set[str]] = defaultdict(set)
        self.job: dict[str, str] = {}
        self.field_up: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        self.by_short: dict[str, list[str]] = defaultdict(list)
        for at in tables.nodes:
            self.by_short[at.split(".", 1)[-1]].append(at)
        self._read_lineage()

    def _read_lineage(self) -> None:
        for urn in self.records.of("dataset"):
            found = self.records.get(urn, "upstreamLineage")
            self.up[urn] |= {u["dataset"] for u in found.get("upstreams", [])}
            self._read_fields(found)
        for urn in self.records.of("dataJob"):
            found = self.records.get(urn, "dataJobInputOutput")
            inputs = _urns(found.get("inputDatasets")) + _urns(found.get("inputDatasetEdges"))
            flow = urn[len("urn:li:dataJob:(") :].split(")", 1)[0] + ")"
            name = self.records.get(flow, "dataFlowInfo").get("name") or _name(urn)
            for output in _urns(found.get("outputDatasets")) + _urns(found.get("outputDatasetEdges")):
                self.up[output] |= set(inputs)
                self.job[output] = name
            self._read_fields(found)

    def _read_fields(self, lineage: dict[str, Any]) -> None:
        for link in lineage.get("fineGrainedLineages") or []:
            for to in filter(None, map(_field, link.get("downstreams") or [])):
                self.field_up[to] |= set(filter(None, map(_field, link.get("upstreams") or [])))

    def table(self, urn: str) -> str | None:
        """Its address, when it is in the warehouse. A tool may know the database by a name of its own."""
        match = DATASET.fullmatch(urn)
        if not match or match[1] not in self.home:
            return None
        parts = match[2].split(".")
        at = table_address(*parts[-3:])
        if at in self.tables.nodes:
            return at
        same = self.by_short.get(table_address(*parts[-2:]), [])
        return same[0] if len(same) == 1 else at

    def origins(self, urn: str) -> set[str]:
        """The datasets it is made from: the nearest ones in the warehouse, and elsewhere the furthest."""
        found, seen, stack = set(), {urn}, [urn]
        while stack:
            at = stack.pop()
            above = self.up.get(at, set()) - {at}
            if self.table(at) or not above:
                found.add(at)
            stack += above - seen if not self.table(at) else ()
            seen |= above
        return found

    def field_origins(self, field: tuple[str, str]) -> set[tuple[str, str]]:
        found, seen, stack = set(), {field}, [field]
        while stack:
            urn, name = at = stack.pop()
            if table := self.table(urn):
                known = {c["name"] for c in self.tables.nodes.get(table, {}).get("columns", [])}
                if table in self.tables.nodes and (not known or name in known):
                    found.add((table, name))
                continue
            above = self.field_up.get(at, set()) - seen
            seen |= above
            stack += above
        return found

    def place(self, urn: str) -> str | None:
        """The node a dataset is shown as. None for one that lives inside the dashboard tool."""
        if at := self.table(urn):
            if at not in self.tables.nodes:
                *_, schema, name = ["", *at.split(".")]
                stage = self.config.stages.get(schema, "mart")
                self._add(at, name=name, kind="table", stage=stage, layer=schema or "undeclared")
            return at
        if not (match := DATASET.fullmatch(urn)):
            return None
        platform = match[1].lower()
        group, name = _split(platform, match[2])
        at = uri_address(f"{platform}://{group}")
        system = self._add(
            at, name=group or PLACES.get(platform, platform), kind=platform, stage="source", layer="system"
        )
        parts = system.setdefault("parts", [])
        if name not in [p["name"] for p in parts]:
            parts.append({"name": name})
        return at

    def _add(self, at: str, **details: Any) -> dict[str, Any]:
        known = {k: v for k, v in details.items() if v}
        start = {"id": at, "columns": [], "seen_by": [], **known}
        node = self.graph.nodes.setdefault(at, start)
        node["seen_by"] += [b for b in self.by if b not in node["seen_by"]]
        node.setdefault("knowledge", "unknown")
        return node

    def read_loads(self) -> None:
        """What fills a table that dbt only reads."""
        for urn in list(self.up):
            if not (at := self.table(urn)):
                continue
            for origin in self.up[urn] and set().union(*map(self.origins, self.up[urn] - {urn})):
                # Between two tables of the warehouse, dbt knows better.
                if self.table(origin) or not (system := self.place(origin)):
                    continue
                self.place(urn)
                self.graph.link(system, at, self.by, job=self.job.get(urn))
                name = _split(*DATASET.fullmatch(origin).groups())[1]
                part = next(p for p in self.graph.nodes[system]["parts"] if p["name"] == name)
                part["tables"] = sorted({*part.get("tables", []), at})

    def read_dashboards(self) -> list[str]:
        """Returns the names of the ones that only show data from elsewhere."""
        shown, elsewhere = set(), []
        for urn in self.records.of("dashboard"):
            info = self.records.get(urn, "dashboardInfo")
            charts = dict.fromkeys(_urns(info.get("charts")) + _urns(info.get("chartEdges")))
            shown |= set(charts)
            datasets = _urns(info.get("datasets")) + _urns(info.get("datasetEdges"))
            if not self._output(urn, info, list(charts), datasets):
                elsewhere.append(info.get("title") or _name(urn))
        for urn in self.records.of("chart"):
            info = self.records.get(urn, "chartInfo")
            if urn not in shown and not self._output(urn, info, [urn], []):
                elsewhere.append(info.get("title") or _name(urn))
        for urn in self.records.of("dashboard"):  # An app that bundles reports, or a dashboard in another.
            info = self.records.get(urn, "dashboardInfo")
            for inner in _urns(info.get("dashboards")):
                if {_place(urn), _place(inner)} <= set(self.graph.nodes):
                    self.graph.link(_place(inner), _place(urn), self.by)
        return elsewhere

    def _output(self, urn: str, info: dict[str, Any], charts: list[str], datasets: list[str]) -> bool:
        tool, kind = _tool(urn), "chart" if urn.startswith("urn:li:chart:") else "dashboard"
        parts, origins, columns = [], set(), defaultdict(set)
        filters, unsure = set(), set()
        for chart in charts:
            about = self.records.get(chart, "chartInfo")
            reads = set()
            for source in _urns(about.get("inputs")) + _urns(about.get("inputEdges")):
                reads |= self.origins(source)
                if not self._as_it_is(source):
                    unsure |= {(table, ROWS) for table in self._tables(source)}
            parts.append((about.get("title") or _name(chart), about, reads))
            origins |= reads
            for used in self.records.get(chart, "inputFields").get("fields") or []:
                if field := _field(used["schemaFieldUrn"]):
                    columns[field[1]] |= (found := self.field_origins(field))
                    if not found and self.field_up.get(field) != set() and field[1] not in COUNTS:
                        unsure |= {(table, ROWS) for table in self._tables(field[0])}
            # In words, such as `WHERE country == NL`.
            words = WORDS.findall((about.get("customProperties") or {}).get("Filters", "").lower())
            for source in _urns(about.get("inputs")) + _urns(about.get("inputEdges")):
                filters |= set().union(*(self.field_origins((source, word)) for word in words))
        for source in datasets:
            origins |= self.origins(source)
        # What lives inside the tool itself, such as an uploaded sheet, has no known source.
        told = {o for o in origins if _platform(o) != tool}
        if told and not any(self.table(o) for o in told) and told == origins:
            return False

        names = self.records.get(urn, "subTypes").get("typeNames") or [kind]
        node = self._add(
            _place(urn),
            name=info.get("title") or _name(urn),
            kind="report" if "report" in names[0].lower() else kind,
            stage="output", layer=tool, tool=tool, owner=self._owner(urn),
            description=info.get("description"),
            url=info.get("dashboardUrl") or info.get("chartUrl") or info.get("externalUrl"),
        )  # fmt: skip
        for origin in sorted(told):
            self.graph.link(self.place(origin), node["id"], self.by)
        gaps = told != origins or not origins
        if kind == "dashboard":
            node["parts"] = [self._part(name, about, reads, tool) for name, about, reads in parts]
            gaps = gaps or any(p.get("source_unknown") for p in node["parts"])
        node["knowledge"] = "partial" if told else "unknown"
        if gaps:
            node["source_unknown"] = True
        self._link_columns(node, columns)
        self.graph.column_edges |= {(*origin, node["id"], ROWS, "filter") for origin in filters}
        self.graph.column_unsure |= {(*place, node["id"]) for place in unsure}
        return True

    def _tables(self, urn: str) -> set[str]:
        return {table for origin in self.origins(urn) if (table := self.table(origin))}

    def _as_it_is(self, urn: str) -> bool:
        """The tool reads this table without SQL of its own, which can use columns that it doesn't show."""
        if self.table(urn) or self.records.about[urn].get("asItIs"):
            return True
        match, tables = DATASET.fullmatch(urn), self._tables(urn)
        named = table_address(*match[2].split(".")[-2:]) if match else ""
        return any(at.split(".", 1)[-1] == named for at in tables) and len(tables) == 1

    def _part(self, name: str, about: dict[str, Any], reads: set[str], tool: str) -> dict[str, Any]:
        part: dict[str, Any] = {"name": name}
        if url := about.get("chartUrl") or about.get("externalUrl"):
            part["url"] = url
        if tables := sorted({self.place(o) for o in reads if _platform(o) != tool}):
            part["tables"] = tables
        # A text box reads nothing, and says so with an empty list of inputs in some tools only.
        if not reads and not about.get("readsNothing") or any(_platform(o) == tool for o in reads):
            part["source_unknown"] = True
        return part

    def _link_columns(self, node: dict[str, Any], columns: dict[str, set[tuple[str, str]]]) -> None:
        for name, origins in sorted(columns.items()):
            for table, column in origins:
                if not any(c["name"] == name for c in node["columns"]):
                    node["columns"].append({"name": name})
                self.graph.column_edges.add((table, column, node["id"], name, "transformation"))

    def _owner(self, urn: str) -> str | None:
        for owner in self.records.get(urn, "ownership").get("owners") or []:
            info = self.records.get(owner["owner"], "corpUserInfo")
            return info.get("displayName") or _name(owner["owner"]).split("@")[0]
        return None


def _split(platform: str, path: str) -> tuple[str, str]:
    """The system and what is in it: `shop.public` and `orders`, or a bucket and a file."""
    if platform.lower() in FILES:
        group, slash, name = path.partition("/")
        return (group, name) if slash else ("", path)
    group, _, name = path.rpartition(".")
    return group, name


def _platform(urn: str) -> str | None:
    match = DATASET.fullmatch(urn)
    return match[1].lower() if match else None


def _tool(urn: str) -> str:
    return urn.split("(", 1)[1].split(",", 1)[0].lower()


def _place(urn: str) -> str:
    kind = urn.split(":")[2]
    return f"{kind}:{_tool(urn)}:{_name(urn)}"


def _field(urn: str) -> tuple[str, str] | None:
    if not (match := FIELD.fullmatch(urn)):
        return None
    # Power BI writes a name as people see it, such as `Avg. price`; the others write a path of types.
    name = match[2] if "dataPlatform:powerbi," in match[1] else match[2].rsplit(".", 1)[-1]
    return match[1], name.lower()


def collect(
    sources: dict[str, Records], tables: Graph, warehouse: str, config: Config
) -> tuple[Graph, list[str]]:
    """The graph, and the dashboards left out because they read nothing of this platform."""
    graph, left_out = Graph(), []
    for by, records in sources.items():
        reader = Reader(records, tables, warehouse, config, graph, by)
        reader.read_loads()
        left_out += reader.read_dashboards()
    return graph, left_out
