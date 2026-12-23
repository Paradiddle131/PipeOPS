"""Which answers of an agent used figures that were wrong at the time.

Takes the agent's own record of its calls, as JSON lines: `called_at`, `metrics` by their dbt names, the days
in `arguments`, and `agent`, `user_id`, `invocation_id` and `error` where it has them. In pplk8s that is the
table ops.agent_queries, saved with `row_to_json`. The words of a question are never read.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .carried import Flaw, carry
from .graph import Graph, iso, parse_time
from .reads import all_records

NO_DAY = {"all", "some", "then"}  # What a table can lack that is no single day.
MOST = 100  # Kept for each agent, the newest first.


@dataclass
class Reply:
    at: float
    metrics: dict[str, tuple[str, str]] = field(
        default_factory=dict
    )  # With the first and last day asked for.
    who: str | None = None


def collect(files: list[Path], graph: Graph) -> dict[str, list[Reply]]:
    """By the node of the agent. Several calls for one question are one answer."""
    askers = {at: {p["metric"]: p["name"] for p in n.get("parts") or [] if "metric" in p}
              for at, n in graph.nodes.items()}  # fmt: skip
    found: dict[str, dict[str, Reply]] = defaultdict(dict)
    for i, call in enumerate(call for some in all_records(files) for call in some):
        if call.get("error") or not call.get("metrics") or not call.get("called_at"):
            continue
        its = [at for at, names in askers.items() if names.keys() >= {*call["metrics"]}]
        named = [at for at in its if call.get("agent") in (at.rpartition(":")[2], graph.nodes[at]["name"])]
        if len(its := named or its) != 1:
            continue
        given = call.get("arguments") or {}
        days = given.get("start_date") or "", given.get("end_date") or "9999"
        asked = call.get("invocation_id") or f"{i}"
        reply = found[its[0]].setdefault(asked, Reply(0, who=call.get("user_id")))
        reply.at = max(reply.at, parse_time(call["called_at"]).timestamp())
        for name in call["metrics"]:
            label = askers[its[0]][name]
            since, until = reply.metrics.get(label, days)
            reply.metrics[label] = min(since, days[0]), max(until, days[1])
    return {at: sorted(some.values(), key=lambda r: r.at) for at, some in found.items()}


def wrong(
    graph: Graph, replies: dict[str, list[Reply]], flaws: list[Flaw], written: dict[str, list[float]]
) -> list[dict[str, Any]]:
    """Per agent, how many answers it gave, and those that used a figure which was wrong right then."""
    moments = sorted({t for times in written.values() for t in times})
    known: dict[tuple, dict[tuple[str, str], set[str] | None]] = {}

    def spoilt(at: float) -> dict[tuple[str, str], set[str] | None]:
        """What was wrong with whom at that time. A day counts as missing once it is over."""
        then = [f for flaw in flaws if (f := _then(flaw, at))]
        key = bisect_right(moments, at), tuple(then)
        if key not in known:
            before = {node: times[: bisect_right(times, at)] for node, times in written.items()}
            known[key] = {
                (c["node"], c["from"]): {*c["columns"]} if "columns" in c else None
                for c in carry(graph, then, before)
            }
        return known[key]

    out = []
    for node, some in sorted(replies.items()):
        bad = []
        for reply in reversed(some):
            hit: dict[str, set[str]] = defaultdict(set)
            for (reader, origin), columns in spoilt(reply.at).items():
                if reader != node:
                    continue
                lacks = {d for f in flaws if f.node == origin and (t := _then(f, reply.at)) for d in t.lacks}
                for name, days in reply.metrics.items():
                    if (columns is None or name in columns) and _covers(days, lacks):
                        hit[name].add(origin)
            if hit:
                about = {
                    "at": iso(reply.at),
                    "metrics": sorted(hit),
                    "from": sorted(set().union(*hit.values())),
                }
                bad.append(about | ({"who": reply.who} if reply.who else {}))
        span = {"since": iso(some[0].at), "until": iso(some[-1].at)}
        out.append({"node": node, "given": len(some), **span, "wrong": len(bad), "last": bad[:MOST]})
    return out


def _then(flaw: Flaw, at: float) -> Flaw | None:
    if flaw.since is not None and flaw.since > at:
        return None
    days = {d for d in flaw.lacks if d in NO_DAY or parse_time(d).timestamp() + 86_400 <= at}
    if flaw.lacks and not days:
        return None
    over = flaw.until if flaw.until is not None and flaw.until <= at else None
    return replace(flaw, lacks=frozenset(days), until=over)


def _covers(days: tuple[str, str], lacks: set[str]) -> bool:
    """An answer about other days than the missing ones is right."""
    if not lacks or lacks & NO_DAY:
        return True
    since, until = days
    return any(since[:10] <= day[:10] <= until[:10] for day in lacks)
