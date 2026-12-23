"""Find which tables a Power Query expression reads.

Power Query (M) opens a connector and walks down to a table in steps, each a name of its own:
`Source{[Schema="gold", Item="sales"]}[Data]`. This follows the names and ignores what is done to the rows.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from .columns import table_of

# `Snowflake.Databases` opens Snowflake. Those named otherwise than DataHub names the platform:
OPENS = re.compile(r"(\w+)\.(Database|Databases|Catalogs|Query|DataSource)")
PLATFORMS = {
    "postgresql": "postgres", "googlebigquery": "bigquery", "sql": "mssql", "azuresynapse": "mssql",
    "amazonredshift": "redshift", "amazonathena": "athena", "databricksmulticloud": "databricks",
}  # fmt: skip
DIALECTS = {"mssql": "tsql", "odbc": ""}
# What reads something that is not a database. The argument says where it is.
PLACES = {
    "File.Contents": "file", "Folder.Files": "folder", "Folder.Contents": "folder", "Web.Contents": "web",
    "Web.Page": "web", "Web.BrowserContents": "web", "OData.Feed": "web", "SharePoint.Files": "sharepoint",
    "SharePoint.Contents": "sharepoint", "SharePoint.Tables": "sharepoint",
    "PowerPlatform.Dataflows": "dataflow", "PowerBI.Dataflows": "dataflow",
    "AnalysisServices.Database": "analysis_services", "AzureStorage.Blobs": "azure_storage",
    "AzureStorage.DataLake": "azure_storage", "GoogleSheets.Contents": "google_sheets",
    "Salesforce.Data": "salesforce", "Exchange.Contents": "exchange",
}  # fmt: skip
STEP = ("Catalog", "Name", "Schema", "Item", "Id")
WORDS = set(
    "if then else and or not each type try otherwise error as is in let meta any anynonnull text number date "
    "datetime datetimezone time duration logical binary nullable table record list function null true false "
    "none action optional _".split()
)
TOKEN = re.compile(
    r"""(?P<skip>\s+|//[^\n]*|/\*.*?\*/)|\#"(?P<quoted>(?:[^"]|"")*)"|"(?P<text>(?:[^"]|"")*)"|"""
    r"""(?P<name>[^\W\d][\w.]*)|(?P<sign>=>|<>|<=|>=|\.\.|.)""",
    re.DOTALL,
)
ESCAPE = re.compile(r"#\(([^)]*)\)")
OPEN, CLOSE = "([{", ")]}"
DEEPEST = 250

Token = tuple[str, str]  # name, text or sign; and what it says


@dataclass(frozen=True)
class Origin:
    """A table in a database, or a file or address when `path` has one entry."""

    platform: str
    path: tuple[str, ...]


@dataclass
class Found:
    origins: set[Origin] = field(default_factory=set)
    unclear: bool = False  # It reads something that could not be worked out.


@dataclass
class _Scope:
    """The names an expression can use: steps of a `let`, shared expressions, arguments."""

    names: dict[str, tuple[list[Token], "_Scope"]]
    outer: "_Scope | None" = None

    def find(self, name: str) -> tuple[list[Token], "_Scope"] | None:
        scope: _Scope | None = self
        while scope:
            if name in scope.names:
                return scope.names[name]
            scope = scope.outer
        return None


def read(expression: str, shared: dict[str, str]) -> Found:
    """`shared` are the model's other queries and parameters, which an expression may name."""
    top = _Scope({})
    top.names = {name: (_tokens(text), top) for name, text in shared.items()}
    found, tokens = Found(), _tokens(expression)
    reader = _Reader(found)
    origins = reader.follow(tokens, top, 0)
    if (
        not origins
        and not reader.asked
        and any(OPENS.fullmatch(said) for kind, said in tokens if kind == "name")
    ):
        # A misspelt step breaks the way to the result, so look at every step.
        steps, _ = reader.let(tokens)
        inner = _Scope({}, top)
        inner.names = {name: (said, inner) for name, said in steps.items()}
        origins = set().union(*(reader.follow(said, inner, 0) for said in steps.values()))
        partly = {
            o for o in origins for other in origins if o != other and other.path[: len(o.path)] == o.path
        }
        origins -= partly
        found.unclear = not origins
    found.unclear |= bool(reader.strange) and not origins
    for at in origins:
        if at.platform in PLACES.values() or len(at.path) > 1:
            found.origins.add(at)
        else:  # A connector that was opened and never walked down.
            found.unclear = True
    return found


def _tokens(text: str) -> list[Token]:
    out: list[Token] = []
    for match in TOKEN.finditer(text):
        kind = match.lastgroup
        if kind == "skip":
            continue
        said = match[kind].replace('""', '"') if kind in ("quoted", "text") else match[kind]
        out.append(
            ("name", said) if kind == "quoted" else (kind, _unescape(said) if kind == "text" else said)
        )
    return out


def _unescape(text: str) -> str:
    said = {"lf": "\n", "cr": "", "tab": "\t", "cr,lf": "\n", "#": "#"}
    return ESCAPE.sub(lambda m: said.get(m[1].replace(" ", ""), " "), text)


def _closing(tokens: list[Token], start: int) -> int:
    """The index of the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(tokens)):
        if tokens[i][0] == "sign":
            depth += tokens[i][1] in OPEN and 1 or 0
            depth -= tokens[i][1] in CLOSE and 1 or 0
            if depth == 0:
                return i
    return len(tokens)


def _split(tokens: list[Token], sign: str = ",") -> list[list[Token]]:
    """Cut at a sign outside brackets and inner `let`s."""
    out: list[list[Token]] = [[]]
    depth = 0
    for kind, said in tokens:
        if kind == "sign" and said in OPEN or (kind, said) == ("name", "let"):
            depth += 1
        elif kind == "sign" and said in CLOSE or (kind, said) == ("name", "in"):
            depth -= 1
        if depth == 0 and (kind, said) == ("sign", sign):
            out.append([])
        else:
            out[-1].append((kind, said))
    return out if out != [[]] else []


def _function(tokens: list[Token]) -> tuple[list[str], list[Token]] | None:
    """The arguments and the body of `(a, b as text) => …`."""
    if not tokens or tokens[0] != ("sign", "("):
        return None
    end = _closing(tokens, 0)
    arrow = next((i for i in range(end, min(end + 5, len(tokens))) if tokens[i] == ("sign", "=>")), None)
    if arrow is None:
        return None
    given = [[t for t in part if t != ("name", "optional")] for part in _split(tokens[1:end])]
    return [part[0][1] for part in given if part], tokens[arrow + 1 :]


class _Reader:
    def __init__(self, found: Found):
        self.found = found
        self.strange: set[str] = set()  # Names that nothing explains.
        self.steps: dict[tuple[int, int], tuple[set[Origin], list[Token], _Scope]] = {}
        self.asked = False  # A written query was understood, also when it reads no table: `select now()`.

    def follow(self, tokens: list[Token], scope: _Scope, depth: int) -> set[Origin]:
        """Every place that the expression gets rows from."""
        if depth > DEEPEST:
            self.found.unclear = True
            return set()
        if tokens and tokens[0] == ("name", "let"):
            steps, result = self.let(tokens)
            inner = _Scope({}, scope)
            inner.names = {name: (said, inner) for name, said in steps.items()}
            return self.follow(result, inner, depth + 1)
        out: set[Origin] = set()
        i = 0
        while i < len(tokens):
            kind, said = tokens[i]
            i += 1
            if kind == "sign" and said == "[" and (i < 2 or tokens[i - 2] != ("sign", "{")):
                # A record or a field: only the values after `=` can lead anywhere.
                end = _closing(tokens, i - 1)
                for pair in _split(tokens[i:end]):
                    if ("sign", "=") in pair:
                        out |= self.follow(pair[pair.index(("sign", "=")) + 1 :], scope, depth + 1)
                i = end + 1
                continue
            if kind == "name" and said == "let":  # A `let` inside something else.
                end = self._end_of_let(tokens, i - 1)
                out |= self.follow(tokens[i - 1 : end], scope, depth + 1)
                i = end
                continue
            if kind != "name":
                continue
            start = i - 1
            here: set[Origin] = set()
            call: list[list[Token]] | None = None
            if i < len(tokens) and tokens[i] == ("sign", "("):
                end = _closing(tokens, i)
                call = _split(tokens[i + 1 : end])
                i = end + 1
            if call is not None and (said in (*PLACES, "Value.NativeQuery") or OPENS.fullmatch(said)):
                here = self._open(said, call, scope, depth)
            elif known := scope.find(said):
                here = self._named(*known, call, scope, depth)
            elif call is not None:
                made = start and tokens[start - 1] == ("sign", "#")  # such as `#date(…)`
                if "." not in said and said not in WORDS and not made:
                    self.found.unclear = True  # A function nobody gave us.
                for part in call:
                    here |= self.follow(part, scope, depth + 1)
            elif "." not in said and said not in WORDS:
                self.strange.add(said)
            i, here = self._walk(tokens, i, here, scope)
            out |= here
        return out

    def _named(
        self, tokens: list[Token], home: _Scope, call: list[list[Token]] | None, scope: _Scope, depth: int
    ) -> set[Origin]:
        if call is None:  # A step that many others use is followed once.
            if (key := (id(tokens), id(home))) not in self.steps:
                self.steps[key] = (set(), tokens, home)
                self.steps[key] = (self._result(tokens, home, call, scope, depth), tokens, home)
            return self.steps[key][0]
        return self._result(tokens, home, call, scope, depth)

    def _result(
        self, tokens: list[Token], home: _Scope, call: list[list[Token]] | None, scope: _Scope, depth: int
    ) -> set[Origin]:
        whole, start = tokens, home
        for _ in range(DEEPEST):  # A function can be the result of a `let`.
            if tokens[:1] == [("name", "let")]:
                steps, tokens = self.let(tokens)
                home = _Scope({}, home)
                home.names = {name: (said, home) for name, said in steps.items()}
            elif len(tokens) == 1 and (known := home.find(tokens[0][1])):
                tokens, home = known
            else:
                break
        function = _function(tokens)
        if not function:
            return self.follow(whole, start, depth + 1)
        names, body = function
        given = _Scope({n: (said, scope) for n, said in zip(names, call or [], strict=False)}, home)
        return self.follow(body, given, depth + 1)

    def _open(self, name: str, call: list[list[Token]], scope: _Scope, depth: int) -> set[Origin]:
        if name == "Value.NativeQuery" and len(call) > 1:
            bases = self.follow(call[0], scope, depth + 1)
            out: set[Origin] = set()
            for base in bases:
                out |= self._query(self.text(call[1], scope), base)
            return out
        if place := PLACES.get(name):
            where = self.text(call[0], scope) if call else None
            if where is None and place in ("file", "folder", "web", "sharepoint"):
                self.found.unclear = True
                return set()
            return {Origin(place, (_short(where or place, place),))}
        tool, opened = OPENS.fullmatch(name).groups()
        # `Database(server, database)` says which one; the others have it as the first step.
        names = [self.text(call[1], scope)] if opened == "Database" and len(call) > 1 else []
        base = Origin(PLATFORMS.get(tool.lower(), tool.lower()), tuple(filter(None, names)))
        for part in call:
            if opened == "Query" and part is call[-1]:
                return self._query(self.text(part, scope), base)
            if part[:1] == [("sign", "[")] and (sql := _record(part[1:-1]).get("Query")):
                return self._query(self.text(sql, scope), base)
        return {base}

    def _query(self, sql: str | None, base: Origin) -> set[Origin]:
        try:
            tree = parse_one(sql or "", dialect=DIALECTS.get(base.platform, base.platform))
        except (SqlglotError, ValueError):
            self.found.unclear = True
            return set()
        self.asked = True
        inside = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
        out = set()
        for table in tree.find_all(exp.Table):
            name = table_of(table)
            if name and name.lower() not in inside:
                parts = tuple(name.split("."))
                out.add(Origin(base.platform, (*base.path[: max(0, 3 - len(parts))], *parts)))
        return out

    def _walk(self, tokens: list[Token], i: int, here: set[Origin], scope: _Scope) -> tuple[int, set[Origin]]:
        """Take the steps `{[Name="x"]}[Data]` that follow a place."""
        while i < len(tokens) and tokens[i][0] == "sign" and tokens[i][1] in "{[":
            end = _closing(tokens, i)
            if tokens[i][1] == "{" and tokens[i + 1 : i + 2] == [("sign", "[")]:
                chosen = _record(tokens[i + 2 : end - 1])
                told = [self.text(chosen[k], scope) for k in STEP if k in chosen]
                if None in told and here:
                    self.found.unclear = True
                    here = set()
                here = {
                    o if o.platform in PLACES.values() else Origin(o.platform, (*o.path, *told)) for o in here
                }
            i = end + 1
        return i, here

    def text(self, tokens: list[Token], scope: _Scope, depth: int = 0) -> str | None:
        """What a piece of text comes to, when it is written out or made of names and `&`."""
        if depth > DEEPEST:
            return None
        if tokens and tokens[0] == ("name", "let"):
            steps, tokens = self.let(tokens)
            scope = _Scope({}, scope)
            scope.names = {name: (said, scope) for name, said in steps.items()}
        out = ""
        for part in _split(tokens, "&"):
            if ("name", "meta") in part:
                part = part[: part.index(("name", "meta"))]
            if len(part) == 1 and part[0][0] == "text":
                out += part[0][1]
            elif len(part) == 1 and part[0][0] == "name" and (known := scope.find(part[0][1])):
                said = self.text(*known, depth + 1)
                if said is None:
                    return None
                out += said
            else:
                return None
        return out or None

    @staticmethod
    def _end_of_let(tokens: list[Token], start: int) -> int:
        """Up to where a `let … in …` ends: a comma or a closing bracket outside its own."""
        depth, lets = 0, 0
        for i in range(start, len(tokens)):
            kind, said = tokens[i]
            lets += (kind, said) == ("name", "let")
            lets -= (kind, said) == ("name", "in")
            if kind == "sign":
                if said in CLOSE and depth == 0 or (said == "," and depth == 0 and lets == 0):
                    return i
                depth += (said in OPEN) - (said in CLOSE)
        return len(tokens)

    @staticmethod
    def let(tokens: list[Token]) -> tuple[dict[str, list[Token]], list[Token]]:
        depth, lets, end = 0, 0, len(tokens)
        for i, (kind, said) in enumerate(tokens):
            if kind == "sign":
                depth += (said in OPEN) - (said in CLOSE)
            lets += (kind, said) == ("name", "let")
            lets -= (kind, said) == ("name", "in")
            if lets == 0 and depth == 0:
                end = i
                break
        steps = {}
        for step in _split(tokens[1:end]):
            if len(step) > 2 and step[1] == ("sign", "="):
                steps[step[0][1]] = step[2:]
        return steps, tokens[end + 1 :]


def _record(tokens: list[Token]) -> dict[str, list[Token]]:
    out = {}
    for pair in _split(tokens):
        if len(pair) > 2 and pair[1] == ("sign", "="):
            out[pair[0][1]] = pair[2:]
    return out


def _short(where: str, place: str) -> str:
    """A path on somebody's computer holds their name, and an address may hold a key."""
    if place in ("file", "folder"):
        return re.split(r"[\\/]", where.rstrip("\\/"))[-1]
    return re.sub(r"^\w+://(?:[^@/]*@)?|[?#].*$", "", where).rstrip("/")


# These name every column they drop or change, or leave what is in them alone.
PLAIN = re.compile(r"Table\.(RenameColumns|SelectColumns|RemoveColumns|ReorderColumns|TransformColumnTypes)$")


def as_it_is(expression: str) -> bool:
    """Whether it only opens a table: no SQL, and no step that chooses, joins or adds rows."""
    names = [said for kind, said in _tokens(expression) if kind == "name"]
    opened = [m[2] for name in names if (m := OPENS.fullmatch(name))]
    steps = [n for n in names if "." in n and not OPENS.fullmatch(n) and not n.endswith(".Type")]
    sql = "Query" in opened or "Query" in names  # The second is an option, as in `[Query="select …"]`.
    return len(opened) == 1 and not sql and all(map(PLAIN.match, steps))


def renamed(expression: str) -> dict[str, str]:
    """The new name of every column a query renames, with the old one."""
    pairs: dict[str, Any] = {}
    for step in re.finditer(r"Table\.RenameColumns\s*\(", expression):
        tokens = _tokens(expression[step.end() - 1 :])
        for i, token in enumerate(tokens[: _closing(tokens, 0)]):
            pair = tokens[i : i + 5]
            if token == ("sign", "{") and [k for k, _ in pair] == ["sign", "text", "sign", "text", "sign"]:
                old, new = pair[1][1], pair[3][1]
                pairs[new] = pairs.pop(old, old)
    return pairs


def section(text: str) -> dict[str, str]:
    """The queries in a document of many: `section Section1; shared Sales = let …;`."""
    out, start, name = {}, None, ""
    tokens = [m for m in TOKEN.finditer(text) if m.lastgroup != "skip"]
    for i, match in enumerate(tokens):
        if match[0] == "shared" and i + 2 < len(tokens) and tokens[i + 2][0] == "=":
            name, start = tokens[i + 1]["quoted"] or tokens[i + 1][0], tokens[i + 2].end()
        elif match[0] == ";" and start is not None:
            out[name], start = text[start : match.start()].strip(), None
    return out
