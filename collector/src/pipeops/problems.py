"""One problem instead of many failures: what failed for one reason, since when, and whether it is over."""

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from .analysis import Analysis, Cause, root
from .replay import NEVER, Step

# Who does not answer or refuses, in the words of the tools.
WHO = {
    "unreachable": re.compile(r"host='([^']+)'|https?://([\w.-]+)|(?:host|address|server at) \"([\w.-]+)\""),
    "permission": re.compile(r"(?:role|user) \"?'?([\w.:@-]+)|user=(\w+)"),
}


@dataclass
class Failure:
    run: Step  # that failed, or got through with another try
    cause: Cause

    @property
    def at(self) -> float:
        times = (t for s in (self.cause.step, self.run) for t in (s.start, s.queued))
        return next((t for t in times if t is not None), 0.0)


@dataclass
class Spell:
    """From the first failure until everything that failed went well again."""

    failures: list[Failure]
    since: float
    over: float


class About(NamedTuple):
    """What stays the same however often something fails."""

    kind: str
    who: str | None  # does not answer or refuses, when a message names it
    where: str  # or else the table it began in, or the step

    @property
    def id(self) -> str:
        return hashlib.sha256(f"{self.kind}\n{self.where}".encode()).hexdigest()[:12]


@dataclass
class Problem:
    about: About
    spells: list[Spell]  # the latest in front


def find_problems(analysis: Analysis, failures: list[Failure]) -> list[Problem]:
    """What still goes wrong in front, then what is over. The latest comes first."""
    alike: dict[About, list[Failure]] = defaultdict(list)
    for failure in sorted(failures, key=lambda f: f.at):
        alike[about(failure.cause)].append(failure)
    found = [Problem(what, _spells(analysis, some)) for what, some in alike.items()]
    return sorted(found, key=lambda p: (p.spells[0].over, p.spells[0].failures[-1].at), reverse=True)


def about(cause: Cause) -> About:
    named = WHO[cause.kind].search(cause.quote) if cause.kind in WHO else None
    who = named and next(filter(None, named.groups()))
    if cause.kind == "permission" and not cause.node:
        who = who or cause.quote  # A refused login, for everything that signs in the same way.
    return About(cause.kind, who, who or cause.node or cause.step.name)


def _spells(analysis: Analysis, failures: list[Failure]) -> list[Spell]:
    spells: list[Spell] = []
    for failure in failures:
        over = _went_well(analysis, failure)
        if spells and failure.at <= spells[-1].over:
            spells[-1].failures.append(failure)
            spells[-1].over = max(spells[-1].over, over)
        else:
            spells.append(Spell([failure], _first_try(analysis, failure), over))
    return spells[::-1]


def _first_try(analysis: Analysis, failure: Failure) -> float:
    step = failure.cause.step
    same = [s for s in analysis.night.named[step.name] if s.trace == step.trace]
    return min((s.start for s in same if s.span["status"] == "failed" and s.start), default=failure.at)


def _went_well(analysis: Analysis, failure: Failure) -> float:
    """When it was done after all: by a later try or run, or by whatever built its tables or passed its test."""
    step, steps, writers = failure.cause.step, analysis.history.steps, analysis.night.writers
    again = [*steps[step.name], *steps[root(step).name]]
    if tested := step.span.get("checks"):
        again += analysis.night.checked[step.span["name"], *tested]
    if failure.cause.kind == "missing" and failure.cause.node:
        again += writers[failure.cause.node]
    built = [_first_good(writers[at], failure.at) for at in step.span.get("writes", [])]
    return min(_first_good(again, failure.at), max(built, default=NEVER))


def _first_good(steps: Iterable[Step], after: float) -> float:
    ended = (s.end for s in steps if s.span["status"] == "ok" and s.start > after and s.end is not None)
    return min(ended, default=NEVER)
