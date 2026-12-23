"""Which tables a change to the code touches.

`from_text` needs only git. It reads what a changed macro or setting is used by, so it misses nothing it can
see, but also names tables whose data stays the same. `from_queries` compares what dbt compiled before and
after the change, which settles those, and says which columns.
"""

import ast
import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from sqlglot.errors import SqlglotError

from . import dbt, metrics
from .columns import parents_first, unique_columns
from .graph import ROWS
from .keys import code_name
from .meaning import Meaning, difference
from .repo import PROJECT, Repo, load

# Text in quotes stays as it is; comments go, and any run of spaces becomes one.
LAYOUT = re.compile(r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|\{#.*?#\}|--[^\n]*|/\*.*?\*/|\s+""", re.DOTALL)
AROUND = re.compile(r"\s*([(),=<>+*/|{}%-])\s*")
CONFIG = re.compile(r"""\{\{-?\s*config\((?:'[^']*'|"[^"]*"|[^'"])*?\)\s*-?\}\}""")
MACRO = re.compile(r"\{%-?\s*(macro|materialization)\s+(\w+)(.*?)\{%-?\s*end\1\s*-?%\}", re.DOTALL)
VAR = re.compile(r"""\bvar\(\s*['"](\w+)['"]""")
DISPATCH = re.compile(r"""\bdispatch\(\s*['"](\w+)""")
CALL = re.compile(r"\b(\w+)\s*\(")
REFERS = re.compile(r"""\bref\(\s*['"](\w+)['"]\s*\)|\bsource\(\s*['"](\w+)['"]\s*,\s*['"](\w+)['"]\s*\)""")
LABEL = re.compile(r"""\bsensitivity['"]?\s*[:=]\s*['"](\w+)""")
WHOLE_PROJECT = re.compile(r"\bgraph\.")


@dataclass
class Touch:
    how: str  # query, seed, macro, setting, project, config, new, removed, load or metric
    sure: str = "likely"
    via: str | None = None  # the macro or setting that changed
    columns: list[str] = field(default_factory=list)


def bare(text: str | None) -> str:
    """Code without its comments and layout."""
    return AROUND.sub(r"\1", LAYOUT.sub(lambda m: m[1] or " ", text or "")).strip()


class Code:
    """A dbt project at one commit, by the names dbt knows its parts by."""

    def __init__(self, repo: Repo, commit: str, folder: str | None):
        self.models: dict[str, str] = {}
        self.paths: dict[str, str] = {}  # Of the models, inside the project.
        self.seeds: dict[str, str] = {}
        self.macros: dict[str, str] = {}
        self.settings: dict[str, Any] = {}
        self.about: dict[str, Any] = {}
        files = repo.files(commit) if folder is not None else {}
        inside = {p: b for p, b in files.items() if p.startswith(folder or "")}
        roots = sorted((p.removesuffix(PROJECT) for p in inside if p.endswith(PROJECT)), key=len)
        for root in roots:
            project = load(repo.text(commit, root + PROJECT))
            self.settings |= _flat(project.get("vars") or {})

            def under(kind: str, usual: str, root: str = root, project: dict = project) -> tuple[str, ...]:
                return tuple(f"{root}{folder}/" for folder in project.get(f"{kind}-paths", [usual]))

            code = under("model", "models") + under("snapshot", "snapshots")
            seeds, macros = under("seed", "seeds"), under("macro", "macros")
            for path, blob in inside.items():
                name, _, ending = path.rpartition("/")[2].rpartition(".")
                if path.startswith(seeds) and ending == "csv":
                    self.seeds[name] = blob
                elif path.startswith(code) and ending in ("sql", "py"):
                    self.models[name] = repo.read(blob)
                    self.paths[name] = path.removeprefix(root)
                elif path.startswith(macros) and ending == "sql":
                    text = repo.read(blob)
                    self.macros |= {m[2]: m[3] for m in MACRO.finditer(text)}
                elif path.startswith(code) and ending in ("yml", "yaml"):
                    self.about[path] = load(repo.read(blob))

    def reads(self, name: str) -> set[str]:
        """Models by their name, and sources with the group they are in before it."""
        found = REFERS.findall(self.models.get(name, ""))
        return {model or f"{group}.{table}" for model, group, table in found}

    @cached_property
    def labels(self) -> dict[str, str | None]:
        """Who may see a table, where its own files say so."""
        out = {name: said[1] for name, text in self.models.items()
               if (said := LABEL.search("".join(CONFIG.findall(text))))}  # fmt: skip
        for about in self.about.values():
            for item in (i for k in ("models", "snapshots", "seeds") for i in about.get(k) or []):
                if label := dbt.meta_of(item).get("sensitivity"):
                    out.setdefault(item["name"], label)
            for group in about.get("sources") or []:
                usual = dbt.meta_of(group).get("sensitivity")
                for table in group.get("tables") or []:
                    name = f"{group['name']}.{table['name']}"
                    out[name] = dbt.meta_of(table).get("sensitivity") or usual
        return out


def _flat(settings: dict[str, Any]) -> dict[str, Any]:
    """Settings may be grouped under the name of a package."""
    grouped = {k: v for group in settings.values() if isinstance(group, dict) for k, v in group.items()}
    return {**grouped, **settings}


def _different(old: dict[str, Any], new: dict[str, Any]) -> set[str]:
    return {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}


def from_text(old: Code, new: Code, adapter: str) -> dict[str, Touch]:
    """By the name of the model or seed."""
    found: dict[str, Touch] = {}
    for one, other, how in ((new, old, "new"), (old, new, "removed")):
        for name in (one.models.keys() | one.seeds.keys()) - other.models.keys() - other.seeds.keys():
            found[name] = Touch(how, "known")
    macros = {n: bare(t) for n, t in new.macros.items()}
    causes = {n: n for n in _different({n: bare(t) for n, t in old.macros.items()}, macros)}
    settings = _different(old.settings, new.settings)
    project = old.about != new.about

    def uses(text: str) -> set[str]:
        called = set(CALL.findall(text)) & (new.macros.keys() | old.macros.keys())
        for name in DISPATCH.findall(text):  # dbt runs the first of these that exists.
            called |= {next((m for m in (f"{adapter}__{name}", f"default__{name}") if m in new.macros), name)}
        return called

    used = {name: (uses(text), set(VAR.findall(text)), text) for name, text in macros.items()}
    for name, (_, names, text) in used.items():
        if hit := sorted(names & settings):
            causes.setdefault(name, hit[0])
        elif project and WHOLE_PROJECT.search(text):
            causes.setdefault(name, "")
    while more := {
        n: causes[sorted(c)[0]] for n, (u, *_) in used.items() if n not in causes and (c := u & causes.keys())
    }:
        causes |= more

    for name in new.seeds.keys() & old.seeds.keys():
        if new.seeds[name] != old.seeds[name]:
            found[name] = Touch("seed", "known")
    for name in new.models.keys() & old.models.keys():
        was, now = old.models[name], new.models[name]
        text = bare(CONFIG.sub("", now))
        called = sorted(uses(text) & causes.keys(), key=lambda m: (not causes[m], m))
        if bare(CONFIG.sub("", was)) != text:
            found[name] = Touch("query")
        elif called and causes[called[0]]:
            via = causes[called[0]]
            found[name] = Touch("setting" if via in settings else "macro", via=via)
        elif hit := sorted(set(VAR.findall(text)) & settings):
            found[name] = Touch("setting", via=hit[0])
        elif project and (called or WHOLE_PROJECT.search(text)):
            found[name] = Touch("project", "guess")
        elif bare("".join(CONFIG.findall(was))) != bare("".join(CONFIG.findall(now))):
            found[name] = Touch("config", "known")
    return found


class Compiled:
    """What every query of one version means, from the manifest that `dbt compile` writes."""

    read: dict[tuple[str, str, str], Meaning | None] = {}  # Shared by all versions.

    def __init__(self, path: Path):
        manifest = json.loads(path.read_text())
        dialect = manifest["metadata"].get("adapter_type") or ""
        items = {k: n for k, n in manifest["nodes"].items() if n["resource_type"] in dbt.TABLES}
        unique = {
            dbt.address(items[k]): names
            for k, names in unique_columns(manifest["nodes"].values()).items() if k in items
        }  # fmt: skip
        self.code = {n["name"]: n["compiled_code"] for n in items.values() if n.get("compiled_code")}
        self.labels = {n["name"]: dbt.meta_of(n).get("sensitivity") for n in items.values()} | {
            f"{n['source_name']}.{n['name']}": dbt.meta_of(n).get("sensitivity")
            for n in manifest["sources"].values()
        }
        self.columns: dict[str, list[str]] = {}
        self.meanings: dict[str, Meaning | None] = {}
        self.at = {n["name"]: dbt.address(n) for n in items.values()}
        self.after = [n["name"] for n in parents_first(items)]
        self.declared = {
            dbt.address(n): [c.lower() for c in n["columns"]]
            for n in {**manifest["sources"], **items}.values() if n.get("columns")
        }  # fmt: skip
        self.dialect, self.unique = dialect, unique
        # What dbt calls each metric. The tables they are made of go by their names in the project.
        names = {k: n["name"] for k, n in items.items()}
        self.metrics = {m.part["metric"]: m for m in metrics.read(manifest, names).values()}
        # Tables that a run adds to instead of building them anew, and what dbt then does about their columns.
        self.grows = {
            n["name"]: n["config"].get("on_schema_change") or "ignore"
            for n in items.values()
            if n["config"].get("materialized") == "incremental" and not n["config"].get("full_refresh")
        } | {n["name"]: "append_new_columns" for n in items.values() if n["resource_type"] == "snapshot"}

    def meaning(self, name: str) -> Meaning | None:
        """None when its SQL can't be read. What it reads is read first, to know what `select *` gives."""
        if not self.columns:
            self.columns = dict(self.declared)
            for one in self.after:
                if one in self.code:
                    self.meanings[one] = self._read(one)
        return self.meanings.get(name)

    def name_of(self, name: str) -> str | None:
        """What a run that builds this table would call its code."""
        return code_name(self.code[name]) if name in self.code else None

    def missing(self, touched: set[str]) -> list[tuple[str, str, str]]:
        """The models that still read a column which a touched table no longer has: model, table, column."""
        self.meaning("")
        names = {at: name for name, at in self.at.items()}
        return sorted(
            (name, names[table], column)
            for name, meaning in self.meanings.items()
            for table, column in (meaning.reads if meaning else ())
            if names.get(table) in touched and names[table] in self.meanings
            and self.meanings[names[table]] and column not in self.meanings[names[table]].names
        )  # fmt: skip

    def readers(self, column: str, table: str) -> tuple[set[str], set[str]]:
        """The models that read a column, and those whose SQL can't be read."""
        self.meaning("")
        read = {n for n, m in self.meanings.items() if m and (self.at[table], column) in m.reads}
        return read, {n for n in self.code if not self.meanings.get(n)}

    def _read(self, name: str) -> Meaning | None:
        at, sql = self.at[name], self.code[name]
        near = {t: c for t, c in self.columns.items() if t.rpartition(".")[2] in sql}
        key = (at, sql, json.dumps([near, {t: self.unique.get(t) for t in near}]))
        if key not in self.read:  # Most queries stay the same from one version to the next.
            try:
                self.read[key] = Meaning(sql, self.dialect, near, self.unique, at)
            except (SqlglotError, ValueError, KeyError, RecursionError):
                self.read[key] = None
        if found := self.read[key]:
            self.columns[at] = found.names
        return found


def from_queries(found: dict[str, Touch], old: Compiled, new: Compiled) -> dict[str, Touch]:
    """Settle what the text could not: drop what gives the same data, and name the columns of the rest."""
    out = {n: t for n, t in found.items() if t.how in ("new", "removed", "seed")}
    for name in old.at.keys() & new.at.keys() - out.keys():
        touch = found.get(name) or Touch("query")
        if old.code.get(name) != new.code.get(name):
            was, now = old.meaning(name), new.meaning(name)
            columns = difference(was, now) if was and now else [ROWS]
            if was and now and set(columns) == {*was.names, *now.names, ROWS}:
                columns = [ROWS]  # Everything is different, which the rows say by themselves.
            if columns:
                how = "query" if touch.how == "config" else touch.how
                out[name] = Touch(how, "known" if was and now else "likely", touch.via, columns)
                continue
        if touch.how == "config":
            out[name] = touch
    return out


@dataclass
class Shape:
    """How the columns of one table change. A renamed column is made as before, under another name."""

    gone: list[str]
    new: list[str]
    renamed: dict[str, str]


def shapes(old: Compiled, new: Compiled) -> dict[str, Shape]:
    """By model. One that selects `*` also changes when only what it reads was changed."""
    found: dict[str, Shape] = {}
    other: dict[str, str] = {}  # What a query that only hands on a renamed column reads now.
    for name in (n for n in new.after if n in old.at):
        was, now = old.meaning(name), new.meaning(name)
        if not was or not now or set(was.names) == set(now.names):
            continue
        gone = [n for n in was.names if n not in now.names]
        more = [n for n in now.names if n not in was.names]
        before = {n: other.get(made, made) for n, made in was.columns.items()}
        made = [*before.values()], [*now.columns.values()]
        renamed = {
            g: n for g in gone for n in more
            if before[g] == now.columns[n] and all(m.count(before[g]) == 1 for m in made)
        }  # fmt: skip
        other |= {f"{old.at[name]}.{g}": f"{new.at[name]}.{n}" for g, n in renamed.items()}
        found[name] = Shape(
            [n for n in gone if n not in renamed], [n for n in more if n not in renamed.values()], renamed
        )
    return found


# What a run does to a table that it adds to. Tried with dbt 1.12: when a column goes and when one comes.
GROWS = {
    "ignore": ("fails", "missing"),
    "fail": ("fails", "fails"),
    "append_new_columns": ("stays", None),
    "sync_all_columns": (None, None),
}


def same_python(old: str, new: str) -> bool:
    """Whether two versions of a file do the same: only comments, docstrings or layout differ."""
    try:
        return _bare_python(old) == _bare_python(new)
    except SyntaxError:
        return old == new


def _bare_python(text: str) -> str:
    tree = ast.parse(text)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef):
            if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                node.body = body[1:]
    return ast.dump(tree)
