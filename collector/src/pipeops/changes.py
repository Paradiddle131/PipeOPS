"""What changed the tables and when: commits and pull requests, tied to tables, columns and runs.

One change is one thing that landed on the main branch, a whole pull request or a single commit, or a pull
request that is still open. It needs a git clone. `pipeops github` adds open pull requests and checks.
"""

import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from .config import Config
from .graph import ROWS, SENSITIVITY, ConfigError, Graph, find, iso, parse_time, table_address
from .jobs import shaped
from .reach import Uses, tables, uses
from .repo import Repo
from .touched import GROWS, Code, Compiled, Touch, from_queries, from_text, same_python, shapes

NUMBER = re.compile(r"\(#(\d+)\)$|^Merge pull request #(\d+) ")
MOST = 300
FILLS = ("query", "seed", "macro", "setting", "project", "new", "load")  # Ways that change the data itself.

Codes = dict[tuple[str, str], tuple[str | None, str | None, str]]  # by the commit and the table


@dataclass
class Sources:
    repo: Repo
    github: dict[str, Any] = field(default_factory=dict)
    versions: Path | None = None  # A folder with <version of the dbt folder>/manifest.json in it.
    branch: str | None = None


class Changes:
    def __init__(self, sources: Sources, target: Path, graph: Graph, pipelines: set[str], config: Config):
        self.repo, self.github, self.versions = sources.repo, sources.github, sources.versions
        about = json.loads((target / "manifest.json").read_text())["metadata"]
        self.project, self.adapter = about.get("project_name") or "", about.get("adapter_type") or ""
        self.graph, self.pipelines = graph, pipelines
        self.branch = sources.branch or self._main()
        ids = {at: n["dbt_id"].split(".") for at, n in graph.nodes.items() if n.get("dbt_id")}
        self.places = {name[2]: at for at, name in ids.items() if name[0] not in ("source", "exposure")}
        self.sources = {".".join(name[2:]): at for at, name in ids.items() if name[0] == "source"}
        self.config = config
        self.rules = [(shaped(rule["file"]), rule) for rule in config.code]
        self.codes: dict[str, Code] = {}
        self.compiled: dict[str, Compiled | None] = {}
        # What runs would call the code of a table before and after a commit on the main branch, and when it
        # landed. Also of commits that give the same data, so that the code of any run can be placed.
        self.codes_of: Codes = {}

    def _main(self) -> str:
        said = self.repo.git("symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip()
        return next(
            (b for b in (said, "origin/main", "origin/master", "HEAD") if b and self.repo.commit(b)), ""
        )

    def collect(self) -> list[dict[str, Any]]:
        """The newest first. Those that touch nothing on the map are left out."""
        pulls = {p["number"]: p for p in self.github.get("pulls", [])}
        found = [self._open(p) for p in pulls.values() if p["state"] == "open"]
        for entry in self.repo.landed(self.branch, MOST):
            if before := entry["parents"].split(" ")[0]:
                found.append(self._landed(entry, before, pulls))
        return sorted((c for c in found if c), key=lambda c: parse_time(c["at"]), reverse=True)

    def wanted(self) -> dict[str, tuple[str, str]]:
        """The versions of the dbt folder without a compiled manifest, each with a commit that has it."""
        pairs = [(e["parents"].split(" ")[0], e["commit"]) for e in self.repo.landed(self.branch, MOST)]
        for pull in self.github.get("pulls", []):
            if pull["state"] == "open" and (ends := self._ends(pull)):
                pairs.append(ends)
        found = {}
        for old, new in pairs:
            ends = [(c, self.repo.project(c, self.project)) for c in (old, new) if c]
            versions = {self.repo.version(c, folder): (c, folder) for c, folder in ends if folder is not None}
            if len(versions) == 2:
                found |= {v: at for v, at in versions.items() if not self._manifest(v)}
        return found

    def _ends(self, pull: dict[str, Any]) -> tuple[str, str] | None:
        """Where an open pull request starts and where it is now."""
        head, base = self.repo.commit(pull["head"]), self.repo.commit(pull["base"])
        before = head and self.repo.git("merge-base", base or self.branch, head).strip()
        return (before, head) if before else None

    def between(self, old: str, new: str, before: Path, after: Path) -> dict[str, Any] | None:
        """What a change that is not merged yet does, given the manifest of both of its ends."""
        for commit, path in ((old, before), (new, after)):
            if (folder := self.repo.project(commit, self.project)) is not None:
                self.compiled[self.repo.version(commit, folder)] = Compiled(path)
        return self._change({"id": new, "state": "open", "at": ""}, old, new)

    def _manifest(self, version: str) -> Path | None:
        path = self.versions / version / "manifest.json" if self.versions else None
        return path if path and path.exists() else None

    def _landed(self, entry: dict[str, str], before: str, pulls: dict[int, Any]) -> dict[str, Any] | None:
        said = NUMBER.search(entry["subject"])
        number = int(said[1] or said[2]) if said else None
        pull = pulls.get(number) or next(
            (p for p in pulls.values() if p.get("commit") == entry["commit"]), {}
        )
        merged = entry["subject"].startswith("Merge pull request #")
        title = pull.get("title") or (entry["body"].splitlines() or [""])[0] if merged else entry["subject"]
        about = {
            "id": entry["commit"][:12],
            "commit": entry["commit"],
            "state": "merged",
            "title": NUMBER.sub("", title or entry["subject"]).strip(),
            "number": pull.get("number") or number,
            "url": pull.get("url") or self._address("commit", entry["commit"]),
            "at": entry["at"],
            "checks": pull.get("checks"),
        }
        return self._change(about, before, entry["commit"])

    def _open(self, pull: dict[str, Any]) -> dict[str, Any] | None:
        if not (ends := self._ends(pull)):
            print(
                f"pipeops: the clone lacks pull request {pull['number']}: fetch its branch", file=sys.stderr
            )
            return None
        about = {
            "id": f"pull-{pull['number']}",
            "commit": ends[1],
            "state": "open",
            "draft": pull.get("draft"),
            "title": pull["title"],
            "number": pull["number"],
            "url": pull["url"],
            "at": pull["updated_at"],
            "checks": pull.get("checks"),
        }
        return self._change(about, *ends)

    def _address(self, kind: str, name: str) -> str | None:
        return f"{self.github['url']}/{kind}/{name}" if "url" in self.github else None

    def _change(self, about: dict[str, Any], old: str, new: str) -> dict[str, Any] | None:
        files = self.repo.changed(old, new)
        touches, adds, broken, columns, elsewhere = self._models(files, old, new, about)
        runs = set()
        for file in files:
            tables, pipelines = self._outside(file, old, new)
            for at in tables:
                touches.setdefault(at, Touch("load"))
            runs |= pipelines
        if not touches and not runs and not adds:
            return None
        found = {
            **about,
            "touches": [
                {"node": at, "how": t.how, "sure": t.sure, "via": t.via, "columns": t.columns}
                for at, t in sorted(touches.items())
            ],
            "adds": adds,
            "elsewhere": elsewhere,
            "columns": columns,
            "breaks": broken,
            "runs": sorted(runs),
            "reaches": self._reaches(touches),
        }
        found["touches"] = [{k: v for k, v in t.items() if v} for t in found["touches"]]
        return {k: v for k, v in found.items() if v not in (None, [], False)}

    @cached_property
    def used(self) -> Uses:
        return uses(self.graph)

    def _reaches(self, touches: dict[str, Touch]) -> list[str]:
        """Everything after it, nearest first, as far as the changed columns go."""
        start = {at: t.columns or [ROWS] for at, t in sorted(touches.items()) if t.how in FILLS}
        return [at for at in tables(self.used, start) if at not in start]

    def _models(
        self, files: list[str], old: str, new: str, about: dict[str, Any]
    ) -> tuple[
        dict[str, Touch], list[dict[str, Any]], list[dict[str, str]], list[dict[str, Any]], str | None
    ]:
        """What the dbt project's part of a change touches, what it adds and would break, which columns come
        and go, and the strictest label of what it is about that is not on the map."""
        was, now = (self.repo.project(c, self.project) for c in (old, new))
        if now is None or not any(f.startswith((now, was or now)) for f in files):
            return {}, [], [], [], None
        found = from_text(self._code(old, was), self._code(new, now), self.adapter)
        before = self._compiled(old, was) if was is not None else None
        after = self._compiled(new, now)
        if before and after:
            found = from_queries(found, before, after)
            for name, at in self.places.items() if about["state"] == "merged" else []:
                codes = before.name_of(name), after.name_of(name)
                if codes[0] != codes[1]:
                    self.codes_of[new, at] = (*codes, about["at"])
        adds = []
        fresh = sorted(n for n, t in found.items() if t.how == "new" and n not in self.places)
        for name in fresh:
            code = self._code(new, now)
            reads = code.reads(name)
            path = code.paths.get(name, "")
            folder = path.split("/")[1:-1]
            adds.append({
                "name": name,
                "stage": self.config.stages.get(folder[0], "mart") if folder else "mart",
                "domain": self.config.domain_of(path),
                "reads": sorted(self.known[r] for r in reads if r in self.known),
                "after": sorted(reads.intersection(fresh)),
                "sensitivity": self._level(name, code, after),
            })  # fmt: skip
        adds = [{k: v for k, v in a.items() if v or k == "reads"} for a in adds]
        columns = self._columns(before, after) if before and after else []
        reshaped = {c["node"] for c in columns}
        broken = [
            {"node": self.places[name], "from": self.places[source], "column": column}
            for name, source, column in (
                after.missing({*found, *(n for n, at in self.places.items() if at in reshaped)})
                if after
                else []
            )
            if name in self.places and source in self.places
        ]
        broken += [
            {"node": at, "from": c["node"], "column": c["column"]}
            for c in columns if c["is"] != "new" and self._still_gone(c, about)
            for at in c.get("readers", []) if at not in self.places.values()
            and (at not in self.askers or (c["node"], c["column"]) in self._asked_for(after))
        ]  # fmt: skip
        sides = (new, now, after), (old, was, before)
        levels = [
            self._level(name, code, compiled)
            for name in found.keys() - self.places.keys()
            for code, compiled in ((self._code(c, folder), made) for c, folder, made in sides)
            if name in code.models or name in code.seeds
        ]
        touches = {self.places[n]: t for n, t in found.items() if n in self.places}
        if before and after:
            counted, turns, about_them = self._metrics(before, after)
            touches |= counted
            columns += turns
            levels += about_them
        elsewhere = max(levels, key=SENSITIVITY.__getitem__, default=None)
        return touches, adds, broken, columns, elsewhere

    @cached_property
    def askers(self) -> dict[str, dict[str, str]]:
        """Who asks for metrics: what dbt calls each, and what they are called there."""
        said = {at: {p["metric"]: p["name"] for p in n.get("parts") or [] if "metric" in p}
                for at, n in self.graph.nodes.items()}  # fmt: skip
        return {at: names for at, names in said.items() if names}

    def _asked_for(self, after: Compiled) -> set[tuple[str | None, str]]:
        ways = [uses for m in after.metrics.values() for uses in (m.uses, *m.groups.values())]
        return {(self.places.get(table), column) for uses in ways for table, column in uses}

    def _metrics(
        self, before: Compiled, after: Compiled
    ) -> tuple[dict[str, Touch], list[dict[str, Any]], list[str]]:
        """Metrics that count in another way, come or go, on whoever asks for them, and how strict each is."""
        was, now = before.metrics, after.metrics
        all_of_them = {name for names in self.askers.values() for name in names}
        touches: dict[str, Touch] = {}
        turns, levels = [], []
        for name in sorted(was.keys() | now.keys()):
            old, new = was.get(name), now.get(name)
            if old and new and old.meaning == new.meaning:
                continue
            tables = {t for m in (old, new) if m for t in m.part.get("tables", [])}
            nodes = [self.graph.nodes.get(self.places.get(t, ""), {}) for t in tables]
            levels += [n.get("sensitivity_inherited") or self.config.unlabelled for n in nodes]
            for at, names in self.askers.items():
                if name not in names and (name in all_of_them or len(names) < len(all_of_them)):
                    continue
                touch = touches.setdefault(at, Touch("metric", "known"))
                label = names.get(name) or (new or old).part["name"]
                if old and new:
                    touch.columns.append(label)
                else:
                    turns.append({"node": at, "column": label, "is": "new" if new else "gone"})
        return touches, turns, levels

    @cached_property
    def known(self) -> dict[str, str]:
        return self.places | self.sources

    def _level(self, name: str, code: Code, compiled: Compiled | None, seen: tuple[str, ...] = ()) -> str:
        """Like that of a table on the map: its label, or else as strict as what it is built from."""
        own = (compiled and compiled.labels.get(name)) or code.labels.get(name)
        if own in SENSITIVITY and not seen:
            return own
        levels = [own if own in SENSITIVITY else self.config.unlabelled]
        for read in code.reads(name) - {name, *seen}:
            at = self.known.get(read)
            deeper = self.graph.nodes[at]["sensitivity_inherited"] if at else None
            levels.append(deeper or self._level(read, code, compiled, (*seen, name)))
        return max(levels, key=SENSITIVITY.__getitem__)

    def _columns(self, before: Compiled, after: Compiled) -> list[dict[str, Any]]:
        """Every column that goes, comes or gets another name, and who reads one that goes."""
        found = []
        for name, shape in shapes(before, after).items():
            if not (at := self.places.get(name)):
                continue
            going, coming = GROWS.get(after.grows.get(name, ""), (None, None))
            for column in (*shape.gone, *shape.renamed):
                to = shape.renamed.get(column)
                about = {"node": at, "column": column, "is": "renamed" if to else "gone", "to": to}
                found.append({**about, **self._readers(name, column, before), "grows": going})
            found += [{"node": at, "column": c, "is": "new", "grows": coming} for c in shape.new]
        return [{k: v for k, v in c.items() if v} for c in found]

    def _readers(self, table: str, column: str, before: Compiled) -> dict[str, list[str]]:
        """Of a column: who reads it, and who reads the table while nobody knows which columns."""
        at, known = self.places[table], self.places.values()
        read, unread = (
            {self.places[n] for n in s if n in self.places} for s in before.readers(column, table)
        )
        after = {to for source, to in self.graph.edges if source == at}
        told = {e[2] for e in self.graph.column_edges if e[0] == at}
        read |= {e[2] for e in self.graph.column_edges if e[:2] == (at, column) and e[2] not in known}
        asked = {f"account:{r['who'].lower()}": r["columns"] for r in self.graph.access.get("reads", [])
                 if r["table"] == at}  # fmt: skip
        read |= {a for a, columns in asked.items() if a in after and column in columns}
        unsure = {a for a in after if a in unread or a not in {*known, *told, *asked}}
        metrics = {
            e[3] for e in self.graph.column_edges
            if e[:2] == (at, column) and e[3] in self.askers.get(e[2], {}).values()
        }  # fmt: skip
        return {"readers": sorted(read), "unsure": sorted(unsure - read), "metrics": sorted(metrics)}

    def _still_gone(self, column: dict[str, Any], about: dict[str, Any]) -> bool:
        """A column that went once may be back since."""
        if about["state"] == "open":
            return True
        folder = self.repo.project(self.branch, self.project)
        now = self._compiled(self.repo.commit(self.branch), folder) if folder is not None else None
        name = next(n for n, at in self.places.items() if at == column["node"])
        meaning = now and now.meaning(name)
        return bool(meaning) and column["column"] not in meaning.names

    def _code(self, commit: str, folder: str | None) -> Code:
        version = self.repo.version(commit, folder) if folder is not None else ""
        if version not in self.codes:
            self.codes[version] = Code(self.repo, commit, folder)
        return self.codes[version]

    def _compiled(self, commit: str, folder: str) -> Compiled | None:
        version = self.repo.version(commit, folder)
        if version not in self.compiled:
            path = self._manifest(version)
            self.compiled[version] = Compiled(path) if path else None
        return self.compiled[version]

    def _outside(self, file: str, old: str, new: str) -> tuple[set[str], set[str]]:
        """The tables and pipelines that a file outside dbt is about."""
        tables, pipelines = set(), set()
        for shape, rule in self.rules:
            if match := shape.fullmatch(file):
                filled = match.groupdict()
                for name in _listed(rule.get("writes")):
                    try:
                        tables.add(find(name.format(**filled), set(self.graph.nodes), f"code {rule['file']}"))
                    except ConfigError:
                        if not filled:  # A pattern also fits files that load nothing.
                            raise
                pipelines |= {name.format(**filled) for name in _listed(rule.get("runs"))}
                break
        name = file.rpartition("/")[2].removesuffix(".py")
        if file.endswith(".py") and "test" not in file and name in self.pipelines:
            pipelines.add(name)  # As a rule the file of an Airflow pipeline has its name.
        if (tables or pipelines) and file.endswith(".py"):
            was, now = self.repo.text(old, file), self.repo.text(new, file)
            if was and now and same_python(was, now):
                return set(), set()
        return tables, pipelines & self.pipelines


def first_runs(changes: list[dict[str, Any]], traces: list[dict[str, Any]], codes: Codes) -> None:
    """Say which run was the first with the new code, or that none has been yet.

    A merge is not a release: until an image is built or a clone is pulled, runs go on with the old code. The
    code of every table a run built tells, so nothing has to report what was released.
    """
    built: dict[str, list[tuple[float, str, str | None]]] = defaultdict(list)
    for trace in traces:
        for span in trace["spans"]:
            if span.get("start") and span["status"] in ("ok", "failed"):
                for at in span.get("writes", []):
                    code = (span.get("attributes") or {}).get("dbt.code")
                    built[at].append((parse_time(span["start"]).timestamp(), trace["summary"]["id"], code))
    for spans in built.values():
        spans.sort(key=lambda s: s[0])
    known_from = min((s[0][0] for s in built.values()), default=float("inf"))
    for change in changes:
        landed = parse_time(change["at"]).timestamp()
        if change["state"] != "merged" or landed < known_from:
            continue
        first, sure, waits = None, None, False
        for touch in change.get("touches", []):
            if touch["how"] == "metric":
                continue  # No run builds one.
            used, certain = _first_use(
                built[touch["node"]], landed, codes.get((change["commit"], touch["node"]))
            )
            waits |= used is None
            if used and (first is None or used[0] < first[0]):
                first, sure = used, "known" if certain else "likely"
        if first:
            change["first_run"] = {"trace": first[1], "at": iso(first[0]), "sure": sure}
        elif waits:
            change["not_yet"] = True


def arrived(changes: list[dict[str, Any]], target: Path) -> None:
    """Say which columns the warehouse still has, or still lacks, after a run used the change."""
    path = target / "catalog.json"
    if not path.exists():
        return
    catalog = json.loads(path.read_text())
    seen = parse_time(catalog["metadata"]["generated_at"]).timestamp()
    has = {
        table_address(*(t["metadata"][k] for k in ("database", "schema", "name"))): {
            c.lower() for c in t["columns"]
        }
        for t in catalog["nodes"].values()
    }
    settled = set()
    for change in changes:  # The newest first, which has the last word about a column.
        if not (first := change.get("first_run")):
            continue
        change["columns"] = [dict(c) for c in change.get("columns", [])]
        for c in change["columns"]:
            names = {c["column"], c.get("to")} - {None}
            if not {(c["node"], n) for n in names} & settled and c["node"] in has:
                stays = c["is"] != "new" and c["column"] in has[c["node"]]
                lacks = c["is"] != "gone" and c.get("to", c["column"]) not in has[c["node"]]
                if (stays or lacks) and parse_time(first["at"]).timestamp() < seen:
                    c["not_yet"] = True
            settled |= {(c["node"], n) for n in names}
        if not change["columns"]:
            del change["columns"]


def _first_use(
    spans: list[tuple[float, str, str | None]],
    landed: float,
    codes: tuple[str | None, str | None, str] | None,
) -> tuple[tuple[float, str, str | None] | None, bool]:
    after = [s for s in spans if s[0] >= landed]
    if codes and codes[1]:
        if exact := next((s for s in after if s[2] == codes[1]), None):
            return exact, True
        if any(s[2] == codes[0] for s in after[-1:]):
            return None, True
    before = next((s[2] for s in reversed(spans) if s[0] < landed), None)
    if before is None:
        return next(iter(after), None), False
    return next((s for s in after if s[2] != before), None), False


def _listed(value: str | list[str] | None) -> list[str]:
    return [value] if isinstance(value, str) else value or []
