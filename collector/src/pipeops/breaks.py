"""What a pull request breaks, as one short comment for it.

It compares two compiled versions of the dbt project, on the map as it is before the change. Nothing is said
about what this audience may not see, not even that something was left out.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from . import dbt
from .audience import above_clearance, changes_for_audience, for_audience, level
from .changes import Changes, Sources
from .config import Config
from .graph import ROWS, SENSITIVITY, ConfigError, Graph
from .reach import tables, uses
from .repo import Repo

NAMED = 5  # Of the readers in one line, and of the dashboards.
MOST = 10  # Lines.
MARKUP = re.compile(r"([\\`*{}\[\]()<>#|~!@&:])")


def write(args: Any, graph: Graph, config: Config) -> int:
    """`graph` is the map before the change. The file is written only when something breaks."""
    _stricter(graph, args.after)
    held = [at for at, n in graph.nodes.items() if n.get("dbt_id") and n["stage"] != "output"]
    if held and above_clearance(graph, args.audience).issuperset(held):
        raise ConfigError(
            f"every table is closed to {args.audience} readers, so nothing can be said. "
            "Label tables with meta sensitivity, or set `unlabelled` in pipeops.yml"
        )
    reader = Changes(Sources(Repo(args.repo)), args.before, graph, set(), config)
    found = reader.between(args.base, args.head, args.before / "manifest.json", args.after / "manifest.json")
    cut = changes_for_audience([found] if found else [], [], graph, args.audience)
    change, shown = cut[0] if cut else {}, for_audience(graph, args.audience)
    args.out.unlink(missing_ok=True)
    if text := say(change, shown):
        args.out.write_text(text + "\n")
    print(text or "Nothing breaks that is known.")
    if unread := not_compared(change, shown):
        print(f"\nNot known, because the query can't be read: {_few(unread)}.")
    return 0


def _stricter(graph: Graph, after: Path) -> None:
    """A label that the change makes stricter counts already. One that it loosens has to be merged first."""
    manifest = json.loads((after / "manifest.json").read_text())
    items = {k: i for part in ("nodes", "sources", "exposures") for k, i in manifest.get(part, {}).items()}
    children: dict[str, list[str]] = defaultdict(list)
    for source, target in graph.edges:
        children[source].append(target)
    for at, node in graph.nodes.items():
        label = dbt.meta_of(items.get(node.get("dbt_id"), {})).get("sensitivity")
        if label not in SENSITIVITY or SENSITIVITY[label] <= SENSITIVITY[level(node)]:
            continue
        node["sensitivity"] = label
        seen, left = set(), [at]
        while left:
            if (one := left.pop()) not in seen:
                seen.add(one)
                left += children[one]
                known = graph.nodes[one]
                known["sensitivity_inherited"] = max(
                    label, known["sensitivity_inherited"], key=SENSITIVITY.__getitem__
                )


def say(change: dict[str, Any], graph: Graph) -> str | None:
    """Markdown, or nothing when nothing breaks."""
    lines, start = [], defaultdict(list)
    name = {at: f"**{plain(n['name'])}**" for at, n in graph.nodes.items() if n.get("kind") != "account"}
    still: dict[tuple[str, str], list[str]] = defaultdict(list)
    for b in change.get("breaks", []):
        if b["node"] in name and b["from"] in name:
            still[b["from"], b["column"]].append(b["node"])
            start[b["node"]] = [ROWS]

    for at in (t["node"] for t in change.get("touches", []) if t["how"] == "removed"):
        read = [to for source, to in graph.edges if source == at and _outside_dbt(graph, to) and to in name]
        if at in name and read:
            lines.append(f"{name[at]} goes. It is read by {_few(name[at] for at in read)}.")
            start[at] = [ROWS]
    for c in change.get("columns", []):
        at, column = c["node"], c["column"]
        read, unsure = still.pop((at, column), []), [r for r in c.get("unsure", []) if r in name]
        if c["is"] == "new" or at not in name or not (read or unsure):
            continue
        says = [f"{code(column)} becomes {code(c['to'])} in" if "to" in c else f"{code(column)} goes from"]
        says[0] += f" {name[at]}."
        if read:
            says.append(f"Still read by {_few(name[at] for at in read)}.")
        if counted := c.get("metrics"):
            kind = "metric" if len(counted) == 1 else "metrics"
            says.append(f"Part of the {kind} {_few(f'**{plain(m)}**' for m in counted)}.")
        if unsure:
            says.append(f"Perhaps read by {_few(name[at] for at in unsure)}, whose columns are not known.")
        lines.append(" ".join(says))
        start[at].append(column)
    lines += [
        f"{code(column)} is read by {_few(name[at] for at in read)}, but {name[at]} has no such column."
        for (at, column), read in still.items()
    ]
    for at in dict.fromkeys(c["node"] for c in change.get("columns", []) if c.get("grows") == "fails"):
        if at in name:
            lines.append(f"The next run of {name[at]} fails without a full refresh: its columns change.")
            start[at] = [ROWS]
    if not lines:
        return None

    ends = [at for at in tables(uses(graph), start) if at in name and graph.nodes[at]["stage"] == "output"]
    more = [f"- and {len(lines) - MOST} more"] if len(lines) > MOST else []
    said = ["### What this breaks", "", *(f"- {line}" for line in lines[:MOST]), *more]
    if ends:
        said += ["", f"It can reach {_few(name[at] for at in ends)}."]
    return "\n".join(said)


def not_compared(change: dict[str, Any], graph: Graph) -> list[str]:
    """The tables whose queries differ and can't be read, so nobody knows which columns go."""
    return [
        plain(graph.nodes[t["node"]]["name"])
        for t in change.get("touches", [])
        if t["sure"] != "known" and t["how"] != "load" and not graph.nodes[t["node"]].get("restricted")
    ]


def _outside_dbt(graph: Graph, at: str) -> bool:
    """dbt itself refuses a model or an exposure that names a table which is gone."""
    return graph.nodes[at]["stage"] == "output" and not graph.nodes[at].get("dbt_id")


def _few(names: Iterable[str]) -> str:
    names = list(dict.fromkeys(names))
    if len(names) > NAMED:
        names = [*names[:NAMED], f"{len(names) - NAMED} more"]
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def plain(text: str) -> str:
    """Nothing in a name works as Markdown, as a link or as a call to someone."""
    return MARKUP.sub(lambda m: f"&#{ord(m[1])};", " ".join(text.split()))


def code(text: str) -> str:
    return f"<code>{plain(text)}</code>"
