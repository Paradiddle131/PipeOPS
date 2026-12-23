"""Tables that dbt built with --empty or --sample. That is for trying out the SQL, but the runs are green."""

from dataclasses import dataclass

from .graph import Graph
from .replay import Night, Step


@dataclass(frozen=True)
class Cut:
    node: str
    how: str  # "empty" or "sample"
    last: Step
    since: float
    until: float | None  # When it was built from everything again.


def find_cuts(night: Night, graph: Graph) -> list[Cut]:
    found = []
    for at, steps in night.writers.items():
        grows, cut = graph.nodes.get(at, {}).get("materialized") == "incremental", None
        for step in (s for s in steps if s.span["status"] == "ok"):
            if how := step.span.get("cut"):
                since = cut.since if cut and cut.how == how else step.start
                cut = Cut(at, how, step, since, None)
            elif cut and (not grows or _whole(cut, step)):
                found.append(Cut(at, cut.how, cut.last, cut.since, step.start))
                cut = None
        if cut:
            found.append(cut)
    return sorted(found, key=lambda c: (c.since, c.node))


def _whole(cut: Cut, step: Step) -> bool:
    """A table that only takes new rows and was begun anew stays short of the old ones."""
    begun, again = (s.span.get("attributes", {}).get("dbt.full_refresh") for s in (cut.last, step))
    return bool(not begun or again or (cut.how == "empty" and step.span.get("rows")))
