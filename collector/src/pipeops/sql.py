"""Say in a few words what a statement does and to which table. Good enough for a trace, not a parser."""

import re

from .graph import table_address

COMMENTS = re.compile(r"/\*.*?\*/|--[^\n]*", re.DOTALL)
NAME = r'((?:"[^"]+"|`[^`]+`|[\w$]+)(?:\.(?:"[^"]+"|`[^`]+`|[\w$]+))+)'  # At least schema.table.
WRITES = re.compile(
    r"(insert\s+into|insert\s+overwrite|delete\s+from|merge\s+into|update|truncate\s+table|truncate|copy)\s+"
    + NAME,
    re.IGNORECASE,
)
CREATES = re.compile(
    r"create\s+(?:or\s+replace\s+)?(?:\w+\s+)?(?:table|view)\s+(?:if\s+not\s+exists\s+)?"
    + NAME
    + r"[^;]*?\bas\b\s*[\s(]*(?:select|with)\b",
    re.IGNORECASE,
)
READS = re.compile(r"\b(?:from|join)\s+" + NAME, re.IGNORECASE)
CATALOGS = ("pg_catalog", "information_schema")
DBT_COPY = re.compile(r"__dbt_(tmp|backup)\d*$")
DBT_PROBE = "__dbt_sbq"  # dbt asks what columns a query has, without running it.
HOUSEKEEPING = "schema statements"


def describe(statement: str, database: str | None = None) -> tuple[str, list[str], list[str]]:
    """Its name, the tables it reads and the tables it writes."""
    text = COMMENTS.sub(" ", statement).strip()
    verb = text.split(None, 1)[0].lower() if text else ""

    def table(name: str) -> str:
        parts = [p.strip('"`') for p in re.findall(r'"[^"]+"|`[^`]+`|[\w$]+', name)]
        parts[-1] = DBT_COPY.sub("", parts[-1])
        return table_address(*([database] if len(parts) == 2 and database else []), *parts)

    def short(at: str) -> str:
        return ".".join(at.split(".")[-2:])

    reads = list(dict.fromkeys(table(name) for name in READS.findall(text)))
    if DBT_PROBE in text:
        return HOUSEKEEPING, [], []
    if verb == "create" and (filled := WRITES.search(text, re.search(r";|$", text).start())):
        return f"create {short(table(filled[2]))}", reads, [table(filled[2])]  # Then fills it.
    if found := CREATES.match(text):
        return f"create {short(table(found[1]))}", reads, [table(found[1])]
    if found := WRITES.match(text):
        action, at = " ".join(found[1].lower().split()), table(found[2])
        if action != "copy" or re.search(r"\bfrom\b", text[found.end() :], re.IGNORECASE):
            return f"{action} {short(at)}", [r for r in reads if r != at], [at]
        return f"copy {short(at)}", [at], []
    if verb == "copy":
        return " ".join(["copy", *map(short, reads[:1])]), reads, []
    real = [at for at in reads if not any(c in at.split(".") for c in CATALOGS)]
    if verb in ("select", "with") and real:
        return f"select from {short(real[0])}", real, []
    if verb == "explain":
        return verb, real, []
    return HOUSEKEEPING, [], []
