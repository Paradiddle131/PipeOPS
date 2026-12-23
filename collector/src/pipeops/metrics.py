"""The metrics of dbt's semantic layer: what each is made of, and who asks for them.

A metric is a part of whoever asks for it, like a chart is of a dashboard, and `column_edges` say what it is
made of. An exposure names its metrics itself, a consumer in pipeops.yml reads `metrics` or the dbt id of one.
What nobody names stands on tiles of its own.
"""

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from .graph import ROWS, Graph

ALL = "metrics"
KIND = "metrics"
# What a filter asks for, such as {{ Dimension('order__status') }}.
ASKED = re.compile(r"""\{\{\s*(\w+)\(\s*['"]([^'"]+)['"].*?\}\}""", re.DOTALL)
Uses = dict[tuple[str, str], str]  # Table and column, and how it is used, as in `graph.ColumnEdge`.


@dataclass
class Metric:
    part: dict[str, Any]
    uses: Uses
    # What it can be grouped by, which breaks no figure when it is wrong, but does when it goes.
    groups: dict[str, Uses] = field(default_factory=dict)
    # The same for as long as it counts the same way, in all that it combines too.
    meaning: str = ""


def is_reference(reads: str) -> bool:
    return reads == ALL or reads.startswith("metric.")


def read(manifest: dict[str, Any], places: dict[str, str]) -> dict[str, Metric]:
    """By dbt id. `places` are the addresses of the tables, by theirs."""
    return _Layer(manifest, places).metrics()


def show(graph: Graph, at: str, metrics: Iterable[Metric], seen_by: str) -> None:
    """Make them parts of a node, and link it to all they are made of."""
    node = graph.nodes[at]
    known = {p["metric"] for p in node.get("parts") or [] if "metric" in p}
    new = sorted((m for m in metrics if m.part["metric"] not in known), key=lambda m: m.part["name"].lower())
    node["parts"] = [*(node.get("parts") or []), *(dict(m.part) for m in new)]
    for metric in new:
        for name, uses in ((metric.part["name"], metric.uses), *metric.groups.items()):
            graph.column_edges |= {(*origin, at, name, how) for origin, how in uses.items()}
    # In an order that says nothing of metrics that are closed to some.
    for table in sorted({table for metric in new for table in metric.part.get("tables", [])}):
        graph.link(table, at, [seen_by])


def add_unread(graph: Graph, metrics: dict[str, Metric]) -> None:
    """Metrics that nobody is known to ask for, together by the domain of what they are made of."""
    asked = {p["metric"] for n in graph.nodes.values() for p in n.get("parts") or [] if "metric" in p}
    by_domain: dict[str | None, list[Metric]] = defaultdict(list)
    for metric in metrics.values():
        if metric.part["metric"] not in asked:
            domains = [graph.nodes[t].get("domain") for t in metric.part.get("tables", [])]
            by_domain[next(filter(None, domains), None)].append(metric)
    for domain, some in by_domain.items():
        at = f"{KIND}:{domain or ''}"
        words = re.sub(r"[_-]+", " ", domain or "")
        graph.nodes[at] = {
            "id": at, "name": f"{words} metrics".strip().capitalize(), "kind": KIND, "stage": "output",
            "layer": "semantic layer", "domain": domain, "columns": [], "seen_by": ["dbt"],
            "reader_unknown": True,
        }  # fmt: skip
        show(graph, at, some, "dbt")


class _Layer:
    def __init__(self, manifest: dict[str, Any], places: dict[str, str]):
        self.dialect = manifest["metadata"].get("adapter_type") or ""
        self.items = manifest.get("metrics") or {}
        self.by_name = {m["name"]: key for key, m in self.items.items()}
        self.models = {}
        for key, model in (manifest.get("semantic_models") or {}).items():
            table = next((places[n] for n in model["depends_on"]["nodes"] if n in places), None)
            if table:
                self.models[key] = (table, model)
        spines = {places[k]: n["time_spine"] for k, n in manifest["nodes"].items()
                  if n.get("time_spine") and k in places}  # fmt: skip
        self.spine = {(t, s["standard_granularity_column"].lower()): "conditional"
                      for t, s in list(spines.items())[:1]}  # fmt: skip
        self.known: dict[str, tuple[Uses, set[str]]] = {}

    def metrics(self) -> dict[str, Metric]:
        labels = Counter(m.get("label") or m["name"] for m in self.items.values())
        found = {}
        for key, item in self.items.items():
            uses, models = self.uses(key)
            label = item.get("label") or item["name"]
            part = {
                "name": label if labels[label] == 1 else item["name"],
                "metric": item["name"],
                "description": item.get("description"),
                "formula": self.formula(item),
                "tables": sorted({table for table, _ in uses}),
            }
            groups = {name: uses for model in sorted(models) for name, uses in self.groups(model)}
            found[key] = Metric({k: v for k, v in part.items() if v}, uses, groups, self.meaning(key))
        return found

    def meaning(self, key: str, seen: tuple[str, ...] = ()) -> str:
        item = self.items[key]
        how = {k: v for k, v in item["type_params"].items() if k != "input_measures"}
        behind = [self.meaning(p, (*seen, key)) for p in item["depends_on"]["nodes"]
                  if p in self.items and p not in (*seen, key)]  # fmt: skip
        uses = sorted((*origin, used) for origin, used in self.uses(key)[0].items())
        said = [item["type"], _filled(how), _filled(item.get("filter")), self.formula(item), uses, behind]
        return hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()

    def uses(self, key: str) -> tuple[Uses, set[str]]:
        """What it is made of, through the metrics it combines, and the semantic models behind it."""
        if key in self.known:
            return self.known[key]
        self.known[key] = {}, set()  # Ends a loop.
        item, uses, models = self.items[key], {}, set()
        for parent in item["depends_on"]["nodes"]:
            if parent in self.models:
                uses |= self.own(parent, item)
                models.add(parent)
            elif parent in self.items:
                its, behind = self.uses(parent)
                uses |= its
                models |= behind
        more = [self.asked(kind, name) for text in _filters(item) for kind, name in ASKED.findall(text)]
        if _over_time(item):
            more.append(self.spine)
        for asked in more:
            uses = asked | uses
        self.known[key] = uses, models
        return uses, models

    def own(self, key: str, item: dict[str, Any]) -> Uses:
        """What it takes from one semantic model. Older projects have measures there, newer ones do not."""
        table, model = self.models[key]
        how = item["type_params"]
        sums = [m for m in model.get("measures") or [] if m["name"] in set(_measures(how))]
        if own := how.get("metric_aggregation_params"):
            sums = [{**own, "expr": how.get("expr") or own.get("expr") or item["name"]}]
        uses: Uses = {}
        usual = (model.get("defaults") or {}).get("agg_time_dimension")
        for part in sums:
            columns = self.columns(part.get("expr") or part["name"])
            uses |= dict.fromkeys(((table, c) for c in columns or [ROWS]), "aggregation")
            day = part.get("agg_time_dimension") or usual
            uses = self.element(key, day) | uses if day else uses
        return uses or {(table, ROWS): "aggregation"}

    def asked(self, kind: str, name: str) -> Uses:
        """A filter names a dimension by the entity it is about: `order__status`."""
        if kind == "Metric":
            return (
                dict.fromkeys(self.uses(self.by_name[name])[0], "conditional") if name in self.by_name else {}
            )
        *path, last = name.lower().split("__")
        for key, (_, model) in self.models.items():
            if path and path[-1] in _primary(model) and (found := self.element(key, last)):
                return found
        return {}

    def groups(self, key: str) -> Iterator[tuple[str, Uses]]:
        for name in self.elements(key):
            yield name, dict.fromkeys(self.element(key, name), "identity")

    def elements(self, key: str) -> dict[str, str]:
        """Its dimensions and entities, and what each is in the table."""
        _, model = self.models[key]
        parts = [*(model.get("entities") or []), *(model.get("dimensions") or [])]
        return {p["name"].lower(): p.get("expr") or p["name"] for p in parts}

    def element(self, key: str, name: str) -> Uses:
        table, made = self.models[key][0], self.elements(key).get(name.lower())
        return {(table, column): "conditional" for column in self.columns(made)} if made else {}

    def columns(self, sql: str) -> list[str]:
        try:
            tree = parse_one(str(sql), dialect=self.dialect)
        except SqlglotError:
            return []
        return sorted({c.name.lower() for c in tree.find_all(exp.Column)})

    def formula(self, item: dict[str, Any]) -> str | None:
        how, kind = item["type_params"], item["type"]
        if kind in ("cumulative", "conversion"):
            return None  # Its description says more than the names of what is behind it.
        said = how.get("expr")
        if kind == "ratio":
            said = f"{how['numerator']['name']} / {how['denominator']['name']}"
        elif kind == "simple":
            name = (how.get("measure") or {}).get("name")
            models = [self.models[n][1] for n in item["depends_on"]["nodes"] if n in self.models]
            measures = {m["name"]: m for model in models for m in model.get("measures") or []}
            own = how.get("metric_aggregation_params") or measures.get(name)
            made = said or (own or {}).get("expr") or name or item["name"]
            said = f"{own['agg']}({made})" if own else None
        said = " ".join(said.split()) if said else None
        texts = [ASKED.sub(r"\2", t).strip() for t in _filters(item.get("filter"))] if said else []
        return " where ".join([said, " and ".join(texts)]) if texts else said


def _primary(model: dict[str, Any]) -> set[str]:
    found = {e["name"].lower() for e in model.get("entities") or [] if e["type"] in ("primary", "unique")}
    return found | {(model.get("primary_entity") or "").lower()} - {""}


def _measures(how: dict[str, Any]) -> Iterator[str]:
    turned = how.get("conversion_type_params") or {}
    for one in (how.get("measure"), turned.get("base_measure"), turned.get("conversion_measure")):
        if one:
            yield one["name"]


def _filters(value: Any) -> Iterator[str]:
    """dbt keeps one on the metric, and one on each that it combines."""
    if isinstance(value, dict):
        if text := value.get("where_sql_template"):
            yield text
        for inner in value.values():
            yield from _filters(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _filters(inner)


def _filled(value: Any) -> Any:
    """Without what is empty, which differs from one version of dbt to the next."""
    if isinstance(value, dict):
        return {k: left for k, v in value.items() if (left := _filled(v)) not in (None, "", [], {}, False)}
    return [_filled(v) for v in value] if isinstance(value, list) else value


def _over_time(item: dict[str, Any]) -> bool:
    """dbt joins these to its table of days."""
    how = item["type_params"]
    inputs = [i for i in [*(how.get("metrics") or []), how.get("numerator"), how.get("denominator")] if i]
    moved = any(i.get("offset_window") or i.get("offset_to_grain") for i in inputs)
    filled = how.get("join_to_timespine") or (how.get("measure") or {}).get("join_to_timespine")
    return bool(item["type"] == "cumulative" or moved or filled)
