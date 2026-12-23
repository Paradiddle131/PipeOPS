"""Read a dbt target folder: manifest.json, and catalog.json, sources.json and run results when present."""

import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import dbtlog, metrics
from .config import Config
from .files import damaged, settled
from .graph import ConfigError, Graph, parse_time, table_address, uri_address
from .rules import can_tell

TABLES = ("model", "seed", "snapshot")
STAGE_NAMES = ("raw", "staging", "intermediate", "mart")
# They have results as well, though no table was built or tested.
NOT_BUILT = ("compile", "generate", "show", "freshness")
# Tags that say how or when dbt builds a table, and not what it is about.
HOW = {
    "table", "view", "incremental", "ephemeral", "snapshot", "seed", "full_refresh",
    "hourly", "daily", "nightly", "weekly", "monthly", "dq", "data_quality", "tests",
}  # fmt: skip
# What dbt says about a table or a test. `reused` is still good, so dbt left it as it was.
WORDS = {w: w for w in ("success", "error", "fail", "pass", "warn", "skipped", "no-op", "reused")}
WORDS |= {"partial success": "error", "runtime error": "error", None: None}  # None while it runs.
# What --empty and --sample put around each table that a model reads. dbt 2 writes it down nowhere else.
CUT = {
    how: re.compile(rf"\(select \* from (\S+) where {left}\)(?: _dbt_\w+_subq_\w+)?")
    for how, left in {
        "empty": "false limit 0",
        "sample": r".{1,200}? >= '[^']+\+00:00' and .{1,200}? < '[^']+\+00:00'",
    }.items()
}
STOPPED = "dbt stopped. Its results do not say why, or what it had built by then"
MOST_VALUES = 20  # Of a list that a column takes its values from.
PREFIXES = {"stg": "staging", "int": "intermediate", "fct": "marts", "dim": "marts"}


def target_folder(given: Path) -> Path:
    """The folder with manifest.json. Someone may name the project instead."""
    for folder in (given, given / "target"):
        if (folder / "manifest.json").exists():
            return folder
    raise ConfigError(f"no manifest.json in {given}. `dbt parse` writes one to the project's target folder")


def meta_of(item: dict[str, Any]) -> dict[str, Any]:
    """dbt moved meta into config; older files still have it at the top."""
    return {**(item.get("meta") or {}), **((item.get("config") or {}).get("meta") or {})}


def usual_runs(target: Path) -> list[Path]:
    """Where dbt leaves its last results and, unless told otherwise, its log."""
    return [target / "run_results.json", target.parent / "logs" / "dbt.log"]


def in_order(run_files: list[Path | dict[str, Any]]) -> list[dict[str, Any]]:
    """Results, the oldest first. What dbt saved at the end of a run counts more than its log.

    Another reader may have found results elsewhere, and gives them as they are.
    """
    found: dict[str, dict[str, Any]] = {}
    for doc in (d for f in run_files for d in ([_plain(f)] if isinstance(f, dict) else documents(f))):
        known = found.setdefault(doc["metadata"]["invocation_id"], doc)
        worse, best = sorted((doc, known), key=_worth)
        error = next((d["error"] for d in (worse, best) if "running" in d and d["error"]), best.get("error"))
        pod = known["pod"] or doc["pod"]
        found[doc["metadata"]["invocation_id"]] = {**best, "pod": pod, "error": error}
    saved = [
        (*_times(d), {r["unique_id"] for r in d["results"]}) for d in found.values() if "printed" not in d
    ]

    def told_again(doc: dict[str, Any]) -> bool:
        """What dbt prints names no run, so it is the one that did the same at that time."""
        start, end = _times(doc)
        did = {r["unique_id"] for r in doc["results"]}
        return any(began <= end and start <= ended and did & known for began, ended, known in saved)

    docs = [d for d in found.values() if "printed" not in d or not told_again(d)]
    return sorted(docs, key=lambda d: parse_time(d["metadata"]["generated_at"]))


def here(target: Path, files: list[Path]) -> tuple[list[dict[str, Any]], list[str]]:
    """The results that are about the tables of this manifest, and when the others were made.

    The same project also runs for a test or on somebody's own account, into other tables. When no run fits,
    it is the manifest that was made for other tables, and all of them count.
    """
    nodes, docs = json.loads((target / "manifest.json").read_text())["nodes"], in_order(files)

    def fits(doc: dict[str, Any]) -> bool | None:
        same = []
        for result in doc["results"]:
            node, name = nodes.get(result["unique_id"]), result.get("relation_name") or result.get("called")
            if name and node and node["resource_type"] in TABLES:
                pairs = zip(address(node).split(".")[::-1], table_address(*name.split(".")).split(".")[::-1],
                            strict=False)  # fmt: skip
                same.append(all(a == b for a, b in pairs))
        return sum(same) * 2 >= len(same) if same else None

    found = [(doc, fits(doc)) for doc in docs]
    if not any(fit for _, fit in found):
        return docs, []
    others = [doc["metadata"]["generated_at"] for doc, fit in found if fit is False]
    return [doc for doc, fit in found if fit is not False], others


def _worth(doc: dict[str, Any]) -> int:
    """Saved results are the most exact. Where they are empty, the log still says when it began, and why."""
    saved = "running" not in doc
    return 2 + saved if doc["results"] else 1 - saved


def _times(doc: dict[str, Any]) -> tuple[datetime, datetime]:
    about = doc["metadata"]
    end = parse_time(about["generated_at"])
    return parse_time(about["invocation_started_at"]) if about.get("invocation_started_at") else end, end


def documents(file: Path) -> list[dict[str, Any]]:
    """The results in a file that dbt saved, or in its log, with the pod that the file is named after."""
    text = file.read_text()
    try:
        first = json.JSONDecoder().raw_decode(text)[0] if text.startswith("{") else {}
    except json.JSONDecodeError:
        first = {}
        if file.suffix == ".json":  # Else it is a log, whose first line may be cut.
            damaged.add(file)
            return []
    found = [first] if "results" in first else _from_log(file, file.stat().st_mtime_ns)
    pod = re.sub(r"\.?(run_results\.json|dbt\.log|log)$", "", file.name)
    return [_plain({**doc, "pod": pod}) for doc in found]


def _plain(doc: dict[str, Any]) -> dict[str, Any]:
    """In the words that PipeOPS knows, whichever version of dbt wrote it."""
    out, results, args = [], doc["results"], doc.get("args") or {}
    if args.get("which") == "test":  # dbt 2 adds the models whose tests it left out.
        results = [r for r in results if not r["unique_id"].startswith(tuple(f"{t}." for t in TABLES))]
    if results and all(r.get("message") == "Compilation Error" for r in results):
        # When dbt 2 stops, it says this of all it was asked for, built or not, for `dbt retry` to find.
        doc, results = {**doc, "error": doc.get("error") or STOPPED}, []
    cut, said = _cut(args, results), f"{args.get('invocation_command')} "
    anew = bool(args.get("full_refresh")) or "--full-refresh " in said or " -f " in said
    for result in results:
        said = result.get("status")
        result = {**result, "status": WORDS.get(said, "unknown")}
        result |= {"timing": result.get("timing") or [], "execution_time": result.get("execution_time") or 0}
        if result["status"] == "unknown" and said != "unknown":
            given_up = said in ("cancelled", "canceled")
            what = f"dbt says “{said}”, which PipeOPS does not know"
            result["message"] = "dbt cancelled it before it was done" if given_up else what
        if "cut" not in result:
            code = result.get("compiled_code")
            result |= {
                "cut": cut if cut == "empty" or not code or uncut(code) != code else None,
                "anew": anew,
            }
            result |= {"compiled_code": uncut(code)} if code else {}
        out.append(result)
    if not doc.get("error") and not any(r["status"] in ("error", "fail") for r in out):
        for result in out:
            if result["status"] == "skipped":  # Behind no failure: dbt 2 had nothing to do for it.
                result["status"] = "no-op"
    return {**doc, "results": out}


def _cut(args: dict[str, Any], results: list[dict[str, Any]]) -> str | None:
    """Whether dbt was told to leave out all rows, for a quick try of the SQL, or all but the latest."""
    called = f"{args.get('invocation_command')} ".replace("=", " ")
    codes = [r.get("compiled_code") or "" for r in results]
    asked = (h for h in CUT if args.get(h) or f" --{h} " in called or any(map(CUT[h].search, codes)))
    return next(asked, None)


def uncut(sql: str | None) -> str | None:
    """The SQL as it is without --empty or --sample."""
    for code in CUT.values():
        sql = code.sub(r"\1", sql) if sql else sql
    return sql


def told(run_files: list[Path | dict[str, Any]], nodes: dict[str, Any]) -> list[dict[str, Any]]:
    """The runs that built or tested something, the oldest first, with `cut` only where that did something."""
    docs = filter(did_build, in_order(run_files))
    return [
        {**d, "results": [_touched(r, nodes.get(r["unique_id"], {})) for r in d["results"]]} for d in docs
    ]


def _touched(result: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """What reads nothing is whole. A table that only takes new rows got none, so it is as it was."""
    kind, settings = result["unique_id"].split(".")[0], item.get("config") or {}
    sees_all = kind == "seed" and result["cut"] == "sample"
    reads = kind == "seed" or not item or item["depends_on"]["nodes"]
    if kind not in TABLES or result["status"] != "success" or not reads or sees_all:
        return {**result, "cut": None}
    grows = kind == "snapshot" or (settings.get("materialized") == "incremental" and not result["anew"])
    # Some take away what they do not find.
    takes = settings.get("incremental_strategy") == "microbatch" or settings.get("invalidate_hard_deletes")
    if result["cut"] == "empty" and grows and not takes and settings.get("hard_deletes") in (None, "ignore"):
        return {**result, "cut": None, "status": "no-op"}
    return result


@lru_cache
def _from_log(file: Path, written: int) -> list[dict[str, Any]]:
    with file.open() as lines:
        return dbtlog.documents(lines)


def rows_written(result: dict[str, Any]) -> int | None:
    """If it is known. Some warehouses say 0 for all they build, or 1 as Snowflake does with SUCCESS."""
    said = result.get("adapter_response") or {}
    rows, what = said.get("rows_affected"), said.get("code") or "SUCCESS"
    counts = what != "SUCCESS" and "VIEW" not in what
    return rows if isinstance(rows, int) and rows >= (0 if counts else 2) else None


def did_build(document: dict[str, Any]) -> bool:
    return (document.get("args") or {}).get("which") not in NOT_BUILT


def _told(document: dict[str, Any]) -> list[dict[str, Any]]:
    """What a run said about its nodes. A test that did not run found nothing new, so the last holds."""
    said = [r for r in document["results"] if r["status"] not in (None, "no-op")]
    return [
        r
        for r in said
        if r["status"] not in ("skipped", "reused") or not r["unique_id"].startswith(("test.", "unit_test."))
    ]


class Runs:
    """The latest result of every model and test, over any number of run_results.json files."""

    def __init__(self, files: list[Path], nodes: dict[str, Any] | None = None):
        self.last: dict[str, dict] = {}
        self.last_success: dict[str, dict] = {}
        self.kept: dict[str, str] = {}  # When dbt last found a table still good and left it.
        self.history: dict[str, list[dict]] = defaultdict(list)
        self.cost: dict[str, Counter[str]] = defaultdict(Counter)
        for doc in told(files, nodes or {}):
            for result in _told(doc):
                self._add(result, doc["metadata"]["generated_at"])

    def _add(self, result: dict[str, Any], generated_at: str) -> None:
        node = result["unique_id"]
        if result["status"] == "reused":
            self.kept[node] = generated_at
            if self.last.pop(node, None) and node in self.last_success:
                self.last[node] = self.last_success[node]
            return
        finished = (t["completed_at"] for t in reversed(result["timing"]) if t.get("completed_at"))
        run = {
            "state": result["status"],
            "at": next(finished, generated_at),
            "duration_s": round(result["execution_time"], 2),
            "rows": rows_written(result),
            "message": result.get("message"),
        }
        self.last[node] = run
        if run["state"] in ("success", "warn"):
            self.last_success[node] = run
        billed = (result.get("adapter_response") or {}).get("bytes_billed") or 0  # BigQuery
        self.cost[node].update(runs=1, seconds=result["execution_time"], bytes=billed)
        self.history[node].append({"at": run["at"], "state": run["state"], "duration_s": run["duration_s"]})

    def spent(self, table: str, tests: list[str]) -> dict[str, float] | None:
        """What building and testing it took, over all these runs."""
        if not (built := self.cost.get(table)):
            return None
        total = sum((self.cost[t] for t in tests if t in self.cost), built.copy())
        found = {"runs": built["runs"], "seconds": round(total["seconds"], 2)}
        return found | ({"bytes": total["bytes"]} if total["bytes"] else {})


class Latest:
    """Which run results matter: the recent ones, and older ones that hold the last word on some table."""

    def __init__(self) -> None:
        self.known: dict[Path, tuple[int, str, set[str]]] = {}

    def needed(self, files: list[Path], since: float) -> list[Path]:
        for file in files:
            written = file.stat().st_mtime_ns
            if file not in self.known or self.known[file][0] != written:
                docs = documents(file)
                told = (r for d in docs if did_build(d) for r in _told(d))
                nodes = {r["unique_id"] for r in told if r["status"] != "reused"}
                at = max((d["metadata"]["generated_at"] for d in docs), default="")
                self.known[file] = written, at, nodes
        last = {}
        for file in sorted(files, key=lambda f: self.known[f][1]):
            last |= dict.fromkeys(self.known[file][2], file)
        keep = set(last.values())
        return [f for f in files if f in keep or f.stat().st_mtime > since]


def _columns(item: dict[str, Any], catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """Names and types from the warehouse, descriptions from the project."""
    real = whole(catalog.get("columns", {}))
    columns = {
        name: {"name": name, "type": c["type"]} for name, c in real.items() if not name.startswith("_")
    }
    for name, declared in item.get("columns", {}).items():
        around = name.lower().partition(".")[0]
        if around != name.lower() and around in columns:
            declared = {"meta": {"pii": _personal(declared)}}  # A field describes only itself.
            name = around
        elif real and name.lower() not in real and not _personal(declared):
            continue  # Described, but the warehouse does not have it: gone, or not built yet.
        column = columns.setdefault(name.lower(), {"name": name.lower()})
        for key, value in (
            ("description", declared.get("description")),
            ("pii", _personal(declared)),
        ):
            if value:
                column[key] = value
    return list(columns.values())


def _personal(declared: dict[str, Any]) -> Any:
    """Its own mark, or a policy tag of BigQuery. On another warehouse a project may leave that tag empty."""
    tags = declared.get("policy_tags") or (declared.get("config") or {}).get("policy_tags")
    return meta_of(declared).get("pii") or bool(tags)


def whole(columns: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """By name, without the fields inside a column, which dbt lists for BigQuery as `address.city`."""
    found = {name.lower(): c for name, c in columns.items() if name != "<unknown>"}
    return {name: c for name, c in found.items() if name.partition(".")[0] not in found.keys() - {name}}


def _promise(item: dict[str, Any], items: dict[str, Any], state: str | None) -> dict[str, Any]:
    """What a test says is always so, in the few words that someone who looks the table up needs."""
    about = item.get("test_metadata") or {}
    told, name = about.get("kwargs") or {}, about.get("name") or item["name"]
    others = [address(items[n]) for n in item["depends_on"]["nodes"] if n in items and n != tested(item)]
    # `asks` is only for the access levels, which take it out.
    refuses = state in ("fail", "warn")  # One that could not run says nothing about any row.
    state = {"error": "fail", "unknown": None}.get(state, state)
    said: dict[str, Any] = {"is": name, "state": state, "asks": others}
    if name == "accepted_values":
        said["values"] = [str(v) for v in told.get("values") or []][:MOST_VALUES]
    elif name == "relationships":
        said["to"] = others[0] if others else None
    elif together := told.get("combination_of_columns") or told.get("columns"):
        said["columns"] = [str(c).lower() for c in together] if isinstance(together, list) else None
    if refuses and can_tell(item):
        said["test"] = item["name"]
    return {k: v for k, v in said.items() if v}


def _add_tests(node: dict[str, Any], promises: list[tuple[str | None, dict[str, Any]]]) -> None:
    """To the column that each is about, else to the table."""
    columns = {c["name"]: c for c in node["columns"]}
    for name, promise in promises:
        name = (name or "").strip('"`').lower()
        if name and name not in columns:
            promise["columns"] = [name]
        columns.get(name, node).setdefault("tests", []).append(promise)


def address(item: dict[str, Any]) -> str:
    """Where a table lives, or where an exposure is delivered."""
    if "schema" not in item or item["resource_type"] == "exposure":
        uri = (meta_of(item).get("target") or {}).get("uri")
        return uri_address(uri) if uri else item["unique_id"]
    name = item["identifier"] if item["resource_type"] == "source" else item["alias"]
    return table_address(item["database"], item["schema"], name)


def tested(item: dict[str, Any]) -> str | None:
    """The dbt id of the table a test is about."""
    parents = item["depends_on"]["nodes"]
    return item.get("attached_node") or (parents[-1] if parents else None)


def _place(item: dict[str, Any], config: Config) -> tuple[str, str | None]:
    """The layer and the domain its folders name, in either order: staging/sales or sales/staging."""
    path = Path(item["original_file_path"]).parent.parts
    folders = [f for f in item["fqn"][1:-1] if f in path]  # Snapshots and versions repeat their file's name.
    known = [f for f in folders if f in config.stages]
    domain = next((f for f in folders if f not in config.stages), None)
    if item["resource_type"] == "snapshot":
        return "snapshots", domain
    if known:
        return known[0], domain
    if item["resource_type"] == "seed":
        return "seeds", domain
    return PREFIXES.get(item["name"].partition("_")[0]) or (folders[0] if folders else "models"), domain


def _subject(item: dict[str, Any], config: Config) -> str | None:
    return next((t for t in item.get("tags") or [] if t not in config.stages and t.lower() not in HOW), None)


def _table(
    key: str, item: dict[str, Any], config: Config, groups: int, subjects: set[str | None]
) -> dict[str, Any]:
    source = item["resource_type"] == "source"
    meta, settings, tags = meta_of(item), item.get("config") or {}, item.get("tags") or []
    layer, folder = ("raw", None) if source else _place(item, config)
    file = None if source else item["original_file_path"]
    team, subject = settings.get("group"), _subject(item, config)
    return {
        "dbt_id": key,
        "name": item["name"],
        "kind": "table" if source else item["resource_type"],
        "stage": meta.get("stage") if meta.get("stage") in STAGE_NAMES else config.stages.get(layer),
        "layer": layer,
        "domain": meta.get("domain")
        or config.domain_of(file)
        or (team if groups > 1 else None)  # a project's only group or tag tells no domains apart
        or folder
        or (subject if len(subjects - {None}) > 1 else None)
        or team,
        "source_name": item.get("source_name"),
        "owner": meta.get("owner") or team,
        "sensitivity": meta.get("sensitivity"),
        "description": item.get("description") or None,
        "materialized": settings.get("materialized") or ("seed" if item["resource_type"] == "seed" else None),
        "tags": tags,
        "file": file,
        "seen_by": ["dbt"],
    }


def collect(target: Path, run_files: list[Path], config: Config) -> Graph:
    manifest = json.loads((target / "manifest.json").read_text())
    catalog = settled(target / "catalog.json")
    described = {**catalog.get("nodes", {}), **catalog.get("sources", {})}
    checks = [settled(target / "sources.json")]
    given = in_order([f for f in run_files if isinstance(f, dict)])
    checks += [doc for doc in given if (doc.get("args") or {}).get("which") == "freshness"]
    freshness = {
        r["unique_id"]: {"checked_at": doc["metadata"].get("generated_at"), **r}
        for doc in checks for r in doc.get("results", [])
    }  # fmt: skip
    runs = Runs(run_files, manifest["nodes"])

    tests = defaultdict(list)
    for key, item in manifest["nodes"].items():
        if item["resource_type"] == "test":
            tests[tested(item)].append(key)

    graph, places, groups = Graph(), {}, len(manifest.get("groups") or {})
    subjects = {_subject(n, config) for n in manifest["nodes"].values() if n["resource_type"] in TABLES}
    tables = {k: n for k, n in manifest["nodes"].items() if n["resource_type"] in TABLES}
    items = {**tables, **manifest["sources"]}
    for key, item in items.items():
        source = item["resource_type"] == "source"
        at = places[key] = address(item)
        if at in graph.nodes:  # A model read back as a source is one table, and the model knows more.
            graph.mark(at, [c["name"] for c in _columns(item, described.get(key, {})) if c.get("pii")])
            continue
        node = {
            "id": at,
            **_table(key, item, config, groups, subjects),
            "columns": _columns(item, described.get(key, {})),
        }
        checked = [r for t in tests[key] if (r := runs.last.get(t)) and r["state"] != "unknown"]
        promises = [(manifest["nodes"][t], runs.last.get(t, {}).get("state")) for t in tests[key]]
        _add_tests(node, [(t.get("column_name"), _promise(t, items, state)) for t, state in promises])
        if node["materialized"] != "ephemeral":  # Never a table.
            node |= {
                "run": runs.last.get(key),
                "kept_at": runs.kept.get(key),
                "last_success": runs.last_success.get(key),
                "history": runs.history.get(key),
                "built": runs.spent(key, tests[key]),
            }
        node |= {
            "tests_run": len(checked),
            "tests_failed": sum(t["state"] in ("fail", "error") for t in checked),
            "tests_warned": sum(t["state"] == "warn" for t in checked),
        }
        if key in freshness:
            result = freshness[key]
            loaded = result.get("max_loaded_at")
            if loaded and loaded.startswith("0001-"):  # dbt's date for a table without rows
                loaded = None
            node["freshness"] = {"state": result["status"].lower()}  # dbt 2 says Warn
            node["checked_at"] = result.get("snapshotted_at") or result["checked_at"]
            if "max_loaded_at" in result:  # dbt prints only whether it is recent enough.
                node["freshness"]["loaded_at"] = loaded
        if source:
            documented = any(c.get("description") for c in node["columns"])
            node["knowledge"] = "unknown" if not node["description"] else "full" if documented else "partial"
        graph.nodes[at] = node

    for key, item in manifest.get("exposures", {}).items():
        meta = meta_of(item)
        at = places[key] = address(item)
        graph.nodes[at] = {
            "id": at,
            "dbt_id": key,
            "name": item.get("label") or item["name"],
            "kind": meta.get("kind") or item["type"],
            "stage": "output",
            "layer": "exposure",
            "domain": meta.get("domain"),
            "owner": item["owner"].get("name"),
            "sensitivity": meta.get("sensitivity"),
            "url": item.get("url"),
            "description": item.get("description") or None,
            "tool": meta.get("tool"),
            "target": meta.get("target"),
            "schedule": meta.get("schedule"),
            "columns": [],
            "seen_by": ["dbt"],
        }

    for key, item in {**tables, **manifest.get("exposures", {})}.items():
        for parent in item.get("depends_on", {}).get("nodes", []):
            if parent in places:
                graph.link(places[parent], places[key], ["dbt"])
    _place_unnamed(graph)
    graph.metrics = metrics.read(manifest, places)
    for key, item in manifest.get("exposures", {}).items():
        named = [graph.metrics[p] for p in item["depends_on"]["nodes"] if p in graph.metrics]
        if named:
            metrics.show(graph, places[key], named, "dbt")
    return graph


def _place_unnamed(graph: Graph) -> None:
    """A table in a folder that names no layer, such as calendars, goes no later than what is made from it.
    Where no model has a layer, what comes first and last tells them apart.
    """
    readers, models = defaultdict(list), {at for at, n in graph.nodes.items() if n.get("kind") == "model"}
    for source, target in graph.edges:
        readers[source].append(target)
    unnamed = not any(graph.nodes[at]["stage"] for at in models)
    later = {target for source, target in graph.edges if source in models}
    middle = {at for at in models if unnamed and models & {*readers[at]}}

    asked: set[str] = set()

    def stage(at: str) -> str | None:
        node = graph.nodes[at]
        if at in middle:
            node["stage"] = "intermediate" if at in later else "staging"
        if not node["stage"] and at not in asked:  # A table can be read back into what it is made from.
            asked.add(at)
            found = {stage(reader) for reader in readers[at]}
            node["stage"] = next((s for s in STAGE_NAMES if s in found), STAGE_NAMES[-1])
        return node["stage"]

    for at in graph.nodes:
        stage(at)
