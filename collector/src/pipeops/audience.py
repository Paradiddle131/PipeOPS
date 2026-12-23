"""Cut a graph down to what one audience may see.

Confidential: the table stays, with its owner and state; its contents go.
Secret: the table and its name go. Paths through it stay as links marked `restricted`, which don't say
how many steps they hide.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from .analysis import only_machines
from .graph import ROWS, SENSITIVITY, Graph
from .status import tests_failed
from .text import Names
from .traces import summarise

CONFIDENTIAL_FIELDS = (
    "id", "name", "kind", "stage", "layer", "domain", "owner", "sensitivity", "sensitivity_inherited",
    "status", "upstream_status", "last_run_at", "knowledge", "little_known", "stand_in",
)  # fmt: skip
CONFIDENTIAL_SPAN_FIELDS = (
    "id", "parent", "name", "step", "kind", "tool", "worker", "status", "queued_at", "start", "end", "reads",
    "writes", "checks", "after", "seen_by",
)  # fmt: skip
SPAN_WORDS = ("id", "parent", "kind", "tool", "status", "why", "seen_by")  # Our own words, and ids.
TRY = re.compile(r"/try \d+$")
SIDES = ("reads", "writes", "checks")
IDS = (*SIDES, "tables")  # Those of hidden tables are taken out before the text is cut.


def level(node: dict[str, Any]) -> str:
    """A label someone gave is their decision. Without one, a table is as strict as what it is built from."""
    label = node["sensitivity"]
    return label if label in SENSITIVITY else node["sensitivity_inherited"]


def for_audience(graph: Graph, clearance: str) -> Graph:
    above, secret, names = _withheld(graph, clearance)
    people = _people(graph, clearance)

    out = Graph()
    withheld = _metrics_withheld(graph, above, names)
    for at, node in graph.nodes.items():
        if at in secret | people:
            continue
        if at in above:
            node = {k: node.get(k) for k in CONFIDENTIAL_FIELDS} | {"restricted": True, "columns": []}
        elif node.get("system") in secret:
            node = {k: v for k, v in node.items() if k != "system"}
        if "parts" in node:
            open_ = [p for p in node["parts"] if (at, p["name"]) not in withheld]
            node = node | {"parts": _parts(open_, secret, names)}
        if carries := [c for c in node.get("carries", []) if above.isdisjoint((c["table"], c["from"][0]))]:
            node = node | {"carries": carries}
        else:
            node = {k: v for k, v in node.items() if k != "carries"}
        if secret:  # The guess at its loader may rest on a hidden table.
            node = {k: v for k, v in node.items() if k != "loader"}
        node = _without_secret_tests(node, secret, above)
        out.nodes[at] = dict(_scrub(node, names, own=("id", "name", "dbt_id")))

    children: dict[str, list[str]] = {}
    for source, target in graph.edges:
        children.setdefault(source, []).append(target)
    for (source, target), edge in graph.edges.items():
        if source in secret or target in people:
            continue
        if target not in secret:
            out.link(
                source,
                target,
                edge["seen_by"],
                job=_scrub(edge.get("job"), names),
                queries=edge.get("queries"),
            )
            continue
        for end in sorted(_first_visible(target, children, secret)):
            if (source, end) not in graph.edges:
                out.link(source, end, [], restricted=True)
    layers = {at for at, node in graph.nodes.items() if _has_metrics(node)}
    into = {
        e for e in graph.column_edges
        if e[2] not in above | people and e[2:4] not in withheld and not (e[2] in layers and e[0] in above)
    }  # fmt: skip
    out.column_edges = {e for e in into if e[0] not in above}
    # A figure that is left out may use an open table too. Said of every table, whether there is one or not.
    unsure = {(source, ROWS, at) for source, at in graph.edges if at in layers and clearance != "secret"}
    out.column_unsure = {
        u for u in graph.column_unsure | unsure if u[0] not in above and u[2] not in above | people
    }
    out.joins = {j for j in graph.joins if above.isdisjoint((*j.tables, j.seen_in))}
    out.column_gaps = {e[2:4] for e in into - out.column_edges}
    for at, name in out.column_gaps:  # A formula names the columns it is made of.
        out.nodes[at]["columns"] = [
            {k: v for k, v in c.items() if k != "formula" or c["name"] != name}
            for c in out.nodes[at]["columns"]
        ]
    shown = out.behind(at for at, n in out.nodes.items() if n["stage"] == "output")
    for at in out.nodes.keys() - shown:  # What it says is about a dashboard that is not shown.
        out.nodes[at]["columns"] = [
            {k: v for k, v in c.items() if k != "unwatched"} for c in out.nodes[at]["columns"]
        ]
    return out


def _people(graph: Graph, clearance: str) -> set[str]:
    """An account often is a colleague's name."""
    accounts = {at for at, n in graph.nodes.items() if n.get("kind") == "account"}
    return accounts if clearance != "secret" else set()


def _without_secret_tests(node: dict[str, Any], secret: set[str], above: set[str]) -> dict[str, Any]:
    """Its tests that ask no secret table, counted as if there were no others."""
    gone: list[dict[str, Any]] = []

    def known(tested: dict[str, Any]) -> dict[str, Any]:
        if "tests" not in tested:
            return tested
        left = []
        for test in tested["tests"]:
            asks = {test.get("to"), *test.get("asks", [])}
            hide = {"asks", "test"} if asks & above else {"asks"}  # Which rows it refuses tells about both.
            (gone if asks & secret else left).append({k: v for k, v in test.items() if k not in hide})
        return {k: v for k, v in tested.items() if k != "tests"} | ({"tests": left} if left else {})

    node = known(node) | {"columns": [known(c) for c in node["columns"]]}
    counts = {
        "tests_run": sum("state" in t for t in gone),
        "tests_failed": sum(t.get("state") == "fail" for t in gone),
        "tests_warned": sum(t.get("state") == "warn" for t in gone),
    }
    said = tests_failed(node)
    node |= {k: node[k] - n for k, n in counts.items() if n and k in node}
    if node.get("status_reason") == said:
        node["status_reason"] = tests_failed(node)
    return node


def _has_metrics(node: dict[str, Any]) -> bool:
    return any("metric" in part for part in node.get("parts") or [])


def _metrics_withheld(graph: Graph, above: set[str], names: Names | None) -> set[tuple[str, str]]:
    """Those made of a closed table, even in part: a metric says what is in it, as a column does."""
    return {
        (at, part["name"])
        for at, node in graph.nodes.items()
        for part in node.get("parts") or []
        if "metric" in part
        and (above & {*part.get("tables", [])} or names and names.cut(part["name"]) != part["name"])
    }


def _parts(parts: list[dict[str, Any]], secret: set[str], names: Names | None) -> list[dict[str, Any]]:
    """A chart may be called after the table it shows, and a source table after the one it fills."""
    out = []
    for part in parts:
        tables = [t for t in part.get("tables", []) if t not in secret]
        if tables or not part.get("tables"):
            name = names.cut(part["name"]) if names else part["name"]
            out.append({**part, "name": name, **({"tables": tables} if tables else {})})
    return out


def above_clearance(graph: Graph, clearance: str) -> set[str]:
    """The tables this audience may not open."""
    return {at for at, n in graph.nodes.items() if SENSITIVITY[level(n)] > SENSITIVITY[clearance]}


def closed(graph: Graph) -> dict[str, dict[str, list[str]]]:
    """What each narrower audience can't open, and which of those tables it doesn't know about."""
    out = {}
    for clearance in list(SENSITIVITY)[:-1]:
        above = above_clearance(graph, clearance)
        hidden = [at for at in above if level(graph.nodes[at]) == "secret"]
        if above:
            out[clearance] = {"tables": sorted(above), "hidden": sorted(hidden)}
    return out


def _withheld(graph: Graph, clearance: str) -> tuple[set[str], set[str], Names | None]:
    """The tables this audience may not open, those it may not know about, and the names to cut from text."""
    above = above_clearance(graph, clearance)
    secret = {at for at in above if level(graph.nodes[at]) == "secret"}
    if not secret:
        return above, secret, None
    seen = [n for at, n in graph.nodes.items() if at not in secret]
    return above, secret, Names([graph.nodes[at] for at in secret], seen)


def names_to_cut(graph: Graph, clearance: str) -> Names | None:
    """What `for_audience` cuts from every text."""
    return _withheld(graph, clearance)[2]


def traces_for_audience(traces: list[dict[str, Any]], graph: Graph, clearance: str) -> list[dict[str, Any]]:
    """Cut the runs like the graph they belong to. `graph` is the full one."""
    above, secret, names = _withheld(graph, clearance)
    if not above:
        return traces
    known = _known_runs(traces, secret)[1]
    mixed = {t["summary"]["name"] for t in traces if _touched(t) & above}
    kept = [(t, _visible_spans(t["spans"], above, secret)) for t in traces if t["summary"]["id"] in known]
    for spans in (spans for t, spans in kept if t["summary"]["name"] in mixed):
        _keep_quiet(spans)
    shown = {(t["summary"]["id"], s["id"]) for t, spans in kept for s in spans}
    steps = _tell_apart((s["step"] for _, spans in kept for s in spans), names) if names else {}
    out = []
    for trace, spans in kept:
        about = {k: v for k, v in trace["summary"].items() if k in ("id", "data_from", "data_to", "trigger")}
        for span in spans:
            links = [x for x in span.get("after", []) if (x.get("trace", about["id"]), x["span"]) in shown]
            if len(links) < len(span.get("after", [])):
                links.append({"why": "data", "restricted": True})
            if links:
                span["after"] = links
        if not spans:
            continue
        cut = summarise(about, [_scrub_span(s, names, steps) for s in spans] if names else spans)
        if len(spans) < len(trace["spans"]):
            cut["summary"]["restricted"] = True
        out.append(cut)
    return out


def changes_for_audience(
    changes: list[dict[str, Any]], traces: list[dict[str, Any]], graph: Graph, clearance: str
) -> list[dict[str, Any]]:
    """A title can say what a table holds, so it goes when the change touches one that is withheld."""
    above, secret, names = _withheld(graph, clearance)
    pipelines, runs = _known_runs(traces, secret)
    # The line from a table to a closed one is there for all to see, but not which columns that one reads.
    closed_to, people = defaultdict(set), _people(graph, clearance)
    for source, target in graph.edges:
        if target in above - secret - people:
            closed_to[source].add(target)
    asked = {at: {p["name"] for p in n["parts"]} for at, n in graph.nodes.items() if _has_metrics(n)}
    withheld = _metrics_withheld(graph, above, names)
    open_ones = {name for at, some in asked.items() if at not in above for name in some
                 if (at, name) not in withheld}  # fmt: skip

    def too_strict(label: str) -> bool:
        return SENSITIVITY[label] > SENSITIVITY[clearance]

    out = []
    for change in changes:
        change = dict(change)
        elsewhere = change.pop("elsewhere", None)
        about = {t["node"] for t in change.get("touches", []) if t.get("how") != "metric"}
        hidden = bool(about & above) or bool(secret and {*change.get("runs", [])} - pipelines)
        hidden |= bool(elsewhere) and too_strict(elsewhere)
        if hidden:
            change = {k: v for k, v in change.items() if k not in ("title", "url", "number")}
            change["restricted"] = True

        def shows(at: str, name: str, hidden: bool = hidden) -> bool:
            """A metric that is not on the map may be made of anything, once something is hidden."""
            if at not in asked or name in open_ones:
                return True
            cut = names and names.cut(name) != name
            return name not in asked[at] and not hidden and not cut

        change["touches"] = [
            {k: v for k, v in touch.items() if k in ("node", "how", "sure") or touch["node"] not in above}
            for touch in _metric_touches(change, shows) if touch["node"] not in secret
        ]  # fmt: skip
        added = [new for new in change.get("adds", []) if not too_strict(new["sensitivity"])]
        shown = {new["name"] for new in added}
        change["adds"] = [
            {k: v for k, v in new.items() if k not in ("sensitivity", "after")}
            | {"reads": [at for at in new["reads"] if at not in secret]}
            | ({"after": after} if (after := [n for n in new.get("after", []) if n in shown]) else {})
            for new in added
        ]
        change["runs"] = [name for name in change.get("runs", []) if not secret or name in pipelines]
        if "first_run" in change and change["first_run"]["trace"] not in runs:
            del change["first_run"]
        change["breaks"] = [
            b for b in change.get("breaks", []) if not {b["node"], b["from"]} & (above | people)
        ]
        change["columns"] = [
            c | {
                "readers": [at for at in c.get("readers", []) if at not in above | people],
                "unsure": sorted({*c.get("unsure", []), *closed_to[c["node"]]} - secret - people)
                if c["is"] != "new" else [],
                "metrics": [name for name in c.get("metrics", []) if name in open_ones],
            }
            for c in change.get("columns", []) if c["node"] not in above and shows(c["node"], c["column"])
        ]  # fmt: skip
        change["columns"] = [{k: v for k, v in c.items() if v} for c in change["columns"]]
        change["reaches"] = [at for at in change.get("reaches", []) if at not in secret]
        ids = (
            "id",
            "commit",
            "node",
            "from",
            "column",
            "columns",
            "to",
            "readers",
            "unsure",
            "metrics",
            "reaches",
        )
        change = {k: v for k, v in _scrub(change, names, own=ids).items() if v not in ([], None)}
        if any(k in change for k in ("touches", "runs", "adds")):
            out.append(change)
    return out


def _metric_touches(change: dict[str, Any], shows: Callable[[str, str], bool]) -> Iterator[dict[str, Any]]:
    turned = {c["node"] for c in change.get("columns", []) if shows(c["node"], c["column"])}
    for touch in change.get("touches", []):
        if touch.get("how") != "metric":
            yield touch
        elif (left := [c for c in touch.get("columns", []) if shows(touch["node"], c)]) or (
            touch["node"] in turned
        ):
            yield {k: v for k, v in (touch | {"columns": left}).items() if v}


def _known_runs(traces: list[dict[str, Any]], secret: set[str]) -> tuple[set[str], set[str]]:
    """The pipelines, by name, and the runs that are about more than tables this audience may not know of.

    A run that stopped before it came to a table is about those of its pipeline's other runs.
    """
    about: dict[str, set[str]] = defaultdict(set)
    for trace in traces:
        about[trace["summary"]["name"]] |= _touched(trace)
    names = {name for name, touched in about.items() if not touched or touched - secret}
    runs = [t for t in traces if not _touched(t) or _touched(t) - secret]
    return names, {t["summary"]["id"] for t in runs if t["summary"]["name"] in names}


def _touched(trace: dict[str, Any]) -> set[str]:
    return {at for span in trace["spans"] for side in SIDES for at in span.get(side, [])}


def _tell_apart(steps: Iterable[str], names: Names) -> dict[str, str]:
    """Steps are followed by name. Two that are cut to the same one would answer for each other."""
    out, taken = {}, defaultdict(int)
    for step in dict.fromkeys(TRY.sub("", s) for s in steps):
        cut = names.cut(step)
        if cut != step:
            taken[cut] += 1
            cut += f" {taken[cut]}" if taken[cut] > 1 else ""
        out[step] = cut
    return out


def _scrub_span(span: dict[str, Any], names: Names, steps: dict[str, str]) -> dict[str, Any]:
    step = TRY.sub("", span["step"])
    out = _scrub(span, names, own=SPAN_WORDS) | {"step": steps[step] + span["step"][len(step) :]}
    if span["kind"] == "attempt":
        out["name"] = span["name"]
    elif not span.get("parent"):  # Pipelines are followed by name as well.
        out["name"] = out["step"]
    return out


def _visible_spans(spans: list[dict[str, Any]], above: set[str], secret: set[str]) -> list[dict[str, Any]]:
    gone, inside, out = set(), set(), []
    for span in spans:  # Parents come first, so a span also gets the rules of the one it is in.
        reads, writes, checks = (set(span.get(side, [])) for side in SIDES)
        if span.get("parent") in gone or (writes or reads | checks) & secret:
            gone.add(span["id"])
            continue
        if (reads | writes | checks) & above or span.get("parent") in inside:
            inside.add(span["id"])
            span = {k: v for k, v in span.items() if k in CONFIDENTIAL_SPAN_FIELDS} | {"restricted": True}
            if left := sorted(reads - secret):
                span["reads"] = left
            else:
                span.pop("reads", None)
            if span["kind"] in ("test", "query"):  # Named after the column it checks, or after its SQL.
                span |= _unnamed(span)
        if "tail" in span.get("log", {}):  # A log can hold any value the step came across.
            span = span | {"log": {k: v for k, v in span["log"].items() if k == "url"}}
        out.append(dict(span))
    return out


def _unnamed(span: dict[str, Any]) -> dict[str, str]:
    return {"name": span["kind"], "step": f"{span['step'].rsplit('/', 1)[0]}/{span['kind']}"}


def _keep_quiet(spans: list[dict[str, Any]]) -> None:
    """A step that names no table may quote one that is closed, such as a task that repeats what dbt said."""
    for span in spans:
        if any(span.get(side) for side in SIDES):
            continue
        if said := span.pop("status_reason", None):
            span |= {"status_reason": left} if (left := only_machines(said)) else {}
        # A test of which only the trace was seen, and a step of GitHub that is called after its command.
        if span["kind"] == "test" or span["name"].startswith("Run "):
            span |= _unnamed(span)
        if "db.query.text" in span.get("attributes", {}):
            span["attributes"] = {k: v for k, v in span["attributes"].items() if k != "db.query.text"}


def _first_visible(start: str, children: dict[str, list[str]], secret: set[str]) -> set[str]:
    found, seen, stack = set(), {start}, [start]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in secret:
                found.add(child)
            elif child not in seen:
                seen.add(child)
                stack.append(child)
    return found


def _scrub(value: Any, names: Names | None, field: str = "", own: tuple[str, ...] = ("id",)) -> Any:
    """`own` are fields that hold the names of what is shown itself."""
    if names is None or field in own or field in IDS:
        return value
    if isinstance(value, str):
        return names.cut(value)
    if isinstance(value, dict):
        return {k: _scrub(v, names, k, own) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, names, "", own) for v in value]
    return value
