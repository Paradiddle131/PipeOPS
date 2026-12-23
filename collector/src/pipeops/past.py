"""Keep runs after what tools said about them is gone.

A run is collected again for as long as it is recent. After that it stays as it was last seen. It is kept
whole here, so that someone with less clearance can later be shown less of it.

The last runs of each pipeline count as recent however long ago they were: a monthly one has no others to
learn from, and a table that nobody repaired is not well again because time went by.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Set
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .clocks import Clocks
from .files import load
from .output import replace

MOST = 1000  # The page loads one line about each of them.
OF_EACH = 10
LONGEST = timedelta(days=400)

COULD_RUN_ALONE = ("command", "task", "run")

Trace = dict[str, Any]


class Past:
    def __init__(self, folder: Path, days: int):
        self.folder, self.days = folder, days
        folder.mkdir(parents=True, exist_ok=True)
        kept = {p.stem: trace for p in folder.glob("*.json") if (trace := load(p))}
        self.starts = {at: _start(t) for at, t in kept.items()}
        self.names = {at: t["summary"]["name"] for at, t in kept.items()}
        self.roots: dict[str, str | None] = {}
        self.part_of: dict[str | None, str] = {}  # The run that a command or a task is in.
        for at, trace in kept.items():
            self._learn_parts(at, trace)
        self.lasting = folder.parent / "lasting.json"  # What was wrong at the last look, and since when.
        self.since: dict[str, dict[str, str]] = load(self.lasting)
        self.clocks = Clocks(folder.parent / "clocks.json")
        self.said: dict[str, str] = {}
        self.shown_to: dict[str, set[str]] = {}  # What each audience may not see.
        self.given: dict[str, set[str]] = {}  # The tables on each canvas when that was last written down.
        self.history: tuple | None = None  # What changed the code, as `cli` read it from the repository.

    def join(self, collected: list[Trace], gone: Set[str] = frozenset()) -> tuple[list[Trace], set[str]]:
        """The recent runs, and which older ones there are. `gone` are pipelines that no longer exist."""
        since = (datetime.now(UTC) - timedelta(days=self.days)).isoformat()
        # At the edge of the window tools forget a run one by one, and what the last ones know of it
        # looks like runs of their own.
        recent = [
            t for t in collected
            if _start(t) >= since or (t["summary"]["id"] not in self.starts and not self._is_part(t))
            or any(s.get("by_hand") for s in t["spans"])
        ]  # fmt: skip
        ids = {t["summary"]["id"] for t in recent}
        for at in [at for at, start in self.starts.items() if start >= since and at not in ids]:
            self._forget(at)  # Turned out to be a part of another run.
        for trace in recent:
            self._keep(trace)
        for at in [at for at in self.starts if self.part_of.get(self.roots[at], at) != at]:
            self._forget(at)  # It was there before the rest of its run.
        recent = [t for t in recent if t["summary"]["id"] in self.starts]
        newest = sorted(self.starts, key=self.starts.__getitem__, reverse=True)
        last = self._last(newest, gone)
        for at in newest[MOST:]:
            if at not in last:
                self._forget(at)
        recent = [t for t in recent if t["summary"]["id"] in self.starts]
        recent += [self._read(at) for at in sorted(last - ids)]
        return recent, self.starts.keys() - ids - last

    def _learn_parts(self, at: str, trace: Trace) -> None:
        self.roots[at] = _root(trace)
        self.part_of |= {
            s["id"]: at for s in trace["spans"] if s.get("parent") and s["kind"] in COULD_RUN_ALONE
        }

    def _is_part(self, trace: Trace) -> bool:
        return self.part_of.get(_root(trace)) in self.starts

    def _last(self, newest: list[str], gone: Set[str]) -> set[str]:
        since, last = (datetime.now(UTC) - LONGEST).isoformat(), defaultdict[str, list[str]](list)
        for at in newest:
            if (
                self.names[at] not in gone
                and self.starts[at] >= since
                and len(last[self.names[at]]) < OF_EACH
            ):
                last[self.names[at]].append(at)
        return {at for some in last.values() for at in some}

    def lasts(self, found: dict[str, list[dict[str, Any]]], audience: str) -> None:
        """What still goes wrong began when it was first seen, also when that run is too old by now."""
        before, now = self.since.get(audience, {}), {}
        wrong = [(f"problem {p['id']}", *p["times"][:2]) for p in found["problems"]]
        wrong += [(f"rows {c['node']}", c) for c in found["counts"]]
        wrong += [(f"test {w['node']} {w['test']}", w) for w in found["warnings"]]
        for key, latest, *earlier in wrong:
            if "over" in latest:
                continue
            ended = earlier[0]["over"] if earlier else ""
            if ended < before.get(key, "") < latest["since"]:
                latest["since"] = before[key]
            now[key] = latest["since"]
        if now != before:
            self.since[audience] = now
            replace(self.lasting, json.dumps(self.since))

    def show(
        self, recent: list[Trace], older: set[str], hidden: set[str], audience: str
    ) -> tuple[list[Trace], set[str]]:
        """The runs to publish now, and the older ones that can stay as they were published."""
        if self.shown_to.get(audience) == hidden:
            return recent, older
        # Cut the older ones anew, for whoever may read them now.
        return recent + [self._read(at) for at in sorted(older)], set()

    def _path(self, at: str) -> Path:
        return self.folder / f"{at}.json"

    def _read(self, at: str) -> Trace:
        return json.loads(self._path(at).read_text())

    def _keep(self, trace: Trace) -> None:
        at, text = trace["summary"]["id"], json.dumps(trace)
        said = hashlib.sha256(text.encode()).hexdigest()
        if self.said.get(at) != said:
            replace(self._path(at), text)
            self._learn_parts(at, trace)
        self.said[at], self.starts[at], self.names[at] = said, _start(trace), trace["summary"]["name"]

    def _forget(self, at: str) -> None:
        self._path(at).unlink(missing_ok=True)
        self.starts.pop(at, None)
        self.names.pop(at, None)
        self.roots.pop(at, None)
        self.part_of = {part: run for part, run in self.part_of.items() if run != at}
        self.said.pop(at, None)


def _start(trace: Trace) -> str:
    """Times are all in UTC, but not all written alike: compare to the second."""
    about = trace["summary"]
    return (about.get("start") or about.get("queued_at") or "9")[:19]


def _root(trace: Trace) -> str | None:
    return next((s.get("id") for s in trace["spans"] if not s.get("parent")), None)
