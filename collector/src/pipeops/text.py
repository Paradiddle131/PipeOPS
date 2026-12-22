"""Keep data and hidden names out of text, such as an error that quotes the row it stopped on."""

import re
from pathlib import PurePath
from typing import Any

GONE = "…"
WITHHELD = "[withheld]"
SEPARATORS = r"[\s_-]+"  # People write "salary file" for salary_file.
CUT_OFF = 190  # Readers shorten messages to 200 characters or more, which may leave half a name at the end.
QUOTED = r"(?:\"[^\"\n]*\"?|'[^'\n]*'?)"
VALUES = [  # What to keep, then what goes. A message may be cut off anywhere, so its end counts as a close.
    re.compile(way, re.IGNORECASE | re.MULTILINE)
    for way in (
        r"(Key \([^)\n]*\)=\().*?(?=\) (?:already|is |conflicts|still)|\)?$)",
        r"(Failing row contains \().*?(?=\)?\.?$)",
        r"(\bparameters: ?).*",  # SQLAlchemy
        r"(invalid input (?:syntax|value) for [^:\n]*: ?).*",
        r"(\bCOPY \S+, line \d+, column \S+: ?).*",
        r"(\bout of range: ?).*",
        r"(\bBad \w+ value: ?).*",  # BigQuery
        rf"(\bInvalid (?:\w+ )?(?:value|date|timestamp|datetime|time)(?: string)?:? ?){QUOTED}",
        rf"(\b(?:could not|cannot|failed to) (?:parse|cast|convert)(?: \w+)? ){QUOTED}",
        r"((?:could not convert string to \w+|invalid literal for [^:\n]*): ?).*",  # Python
    )
]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.IGNORECASE)


def without_values(text: str) -> str:
    for pattern in VALUES:
        text = pattern.sub(rf"\1{GONE}", text)
    return EMAIL.sub(GONE, text)


class Names:
    """Finds hidden tables in text such as a neighbour's description, an error message or the name of a test.

    A longer name that this audience does see is left alone: `fct_orders` may stay when `orders` is secret.
    """

    def __init__(self, hidden: list[dict[str, Any]], seen: list[dict[str, Any]]):
        self.seen = {_plain(n) for node in seen for n in _called(node)}
        self.hidden = {_plain(n) for node in hidden for n in _called(node)} - self.seen
        one = re.compile(_spelled(self.hidden))
        longer = {n for n in self.seen if one.search(n)}
        self.pattern = re.compile(_spelled(self.hidden | longer), re.IGNORECASE)

    def cut(self, text: str) -> str:
        text = self.pattern.sub(lambda m: m[0] if _plain(m[0]) in self.seen else WITHHELD, text)
        if len(text) >= CUT_OFF and (last := re.search(r"[\w.\"`-]{4,}(?=…?$)", text)):
            start = _plain(re.sub(r"[\"`]", "", last[0]))
            if start not in self.seen and any(n.startswith(start) for n in self.hidden):
                text = text[: last.start()] + WITHHELD
        return text


def _plain(name: str) -> str:
    return re.sub(SEPARATORS, "_", name.lower())


def _spelled(names: set[str]) -> str:
    """Any of these names as a whole, also inside a longer one such as `not_null_<name>_id`."""
    longest_first = sorted(names, key=len, reverse=True)
    ways = "|".join(SEPARATORS.join(map(re.escape, n.split("_"))) for n in longest_first)
    return rf"(?<![^\W_])(?:{ways})(?![^\W_])"


def _called(node: dict[str, Any]) -> set[str]:
    """Every name a tool or a person may use for a table."""
    whole = [str(node[k]) for k in ("id", "dbt_id") if node.get(k)]
    parts = [re.split(r"[.:/]", w.rstrip("/"))[-1] for w in whole if "://" not in w]
    return {n for n in (*whole, *parts, node.get("name"), PurePath(node.get("file") or "").stem) if n}
