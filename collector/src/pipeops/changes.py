"""What changed the tables and when: commits and pull requests, tied to tables, columns and runs.

One change is one thing that landed on the main branch, a whole pull request or a single commit, or a pull
request that is still open. It needs a git clone. `pipeops github` adds open pull requests and checks.
"""

import json
import re
import sys
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from heapq import heapify, heappop, heappush
from pathlib import Path
from typing import Any

from .config import Config
from .graph import ROWS, ConfigError, Graph, find, iso, parse_time
from .jobs import shaped
from .repo import Repo
from .touched import Code, Compiled, Touch, from_queries, from_text, same_python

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
        self.places = {n["dbt_id"].split(".")[2]: at for at, n in graph.nodes.items() if n.get("dbt_id")}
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
        touches, adds, broken = self._models(files, old, new, about)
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
            "breaks": broken,
            "runs": sorted(runs),
            "reaches": self._reaches(touches),
        }
        found["touches"] = [{k: v for k, v in t.items() if v} for t in found["touches"]]
        return {k: v for k, v in found.items() if v not in (None, [], False)}

    def _reaches(self, touches: dict[str, Touch]) -> list[str]:
        """Everything after it, nearest first, as far as the changed columns go."""
        start = {at: t.columns or [ROWS] for at, t in sorted(touches.items()) if t.how in FILLS}
        return [at for at in reach(self.graph, start) if at not in start]

    def _models(
        self, files: list[str], old: str, new: str, about: dict[str, Any]
    ) -> tuple[dict[str, Touch], list[dict[str, Any]], list[dict[str, str]]]:
        """What the dbt project's part of a change touches, what it adds, and what it would break."""
        was, now = (self.repo.project(c, self.project) for c in (old, new))
        if now is None or not any(f.startswith((now, was or now)) for f in files):
            return {}, [], []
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
            reads = set(re.findall(r"\bref\(\s*['\"](\w+)['\"]\s*\)", code.models.get(name, "")))
            path = code.paths.get(name, "")
            folder = path.split("/")[1:-1]
            adds.append({
                "name": name,
                "stage": self.config.stages.get(folder[0], "mart") if folder else "mart",
                "domain": self.config.domain_of(path),
                "reads": sorted(self.places[r] for r in reads if r in self.places),
                "after": sorted(reads.intersection(fresh)),
            })  # fmt: skip
        adds = [{k: v for k, v in a.items() if v or k == "reads"} for a in adds]
        broken = [
            {"node": self.places[name], "from": self.places[source], "column": column}
            for name, source, column in (after.missing(set(found)) if after else [])
            if name in self.places and source in self.places
        ]
        return {self.places[n]: t for n, t in found.items() if n in self.places}, adds, broken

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


def reach(graph: Graph, start: dict[str, list[str]]) -> list[str]:
    """The tables whose data depends on these columns, or on the rows (`*`), of these tables."""
    return list(dict.fromkeys(at for at, _ in cells(graph, start)))


def cells(
    graph: Graph, start: dict[str, list[str]], more: bool = False, without: Collection[str] = ()
) -> dict[tuple[str, str], int]:
    """The columns that depend on these, or on the rows (`*`), and how many tables away each is. Where the
    rows depend on them so does every column, and none is named. `more` is for rows too many, which a join
    repeats. It does not go through the tables in `without`.
    """
    # Tables that are joined whole each bring the key, so it is there without one of them.
    keys = {(table, column, to) for table, column, to, name, how in graph.column_edges if how == "join"}
    made_of: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for table, column, to, name, _ in graph.column_edges:
        made_of[to, name].add((table, column))
    shared = {
        (to, name) for (to, name), origins in made_of.items()
        if len({table for table, _ in origins}) > 1 and all((*o, to) in keys for o in origins)
    }  # fmt: skip
    uses: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    unread: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for table, column, to, name, how in graph.column_edges:
        uses[table, column].add((to, name))
        if (name != ROWS or how == "filter" or more) and (
            to,
            name,
        ) not in shared:  # Without a match a row stays, but may not pass.
            uses[table, ROWS].add((to, name))
    read, linked = {e[2] for e in graph.column_edges}, {(e[0], e[2]) for e in graph.column_edges}
    for (source, target), edge in graph.edges.items():
        # A tool may name the columns of some of the tables that a dashboard shows.
        whole = graph.nodes[target].get("stage") == "output" and (source, target) not in linked
        if whole or target not in read:
            unread[source].add((target, ROWS))
        elif edge.get("restricted") or graph.nodes[source].get("restricted"):
            uses[source, ROWS] |= {gap for gap in graph.column_gaps if gap[0] == target}
    queue = [(column != ROWS, 0, at, column) for at, columns in start.items() for column in columns]
    heapify(queue)
    seen: dict[tuple[str, str], int] = {}
    while queue:  # Rows first, as they say more than columns.
        _, far, at, column = heappop(queue)
        if (at, column) in seen or (at, ROWS) in seen or at in without:
            continue
        seen[at, column] = far
        for to, name in uses[at, column] | unread[at]:
            heappush(queue, (name != ROWS, far + 1, to, name))
    return seen
