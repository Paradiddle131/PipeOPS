"""Questions about single numbers, asked on the canvas while `pipeops live` serves it.

What was collected last is remembered, so that an answer takes only as long as the warehouse does. The value
that was asked about is written like one of `pipeops value`, and nothing else is.
"""

import json
import sys
import threading
from argparse import Namespace
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from . import record, warehouse
from .audience import names_to_cut
from .columns import Project
from .comparing import NoOtherDay, compare
from .finding import Found, Hit, find, find_totals
from .graph import ConfigError, Graph
from .origins import CannotFollow
from .output import LISTED, listed_values, write_value
from .refusing import FURTHEST, NotTold, refused
from .values import Over, TooMany, Trail
from .warehouse import CannotAsk, TooDear

TO_FIND = 10  # Seconds for one table.
REMEMBERED = 1000
WEEK = 7  # Days back, to compare a Monday with a Monday.
LONGEST = 100


class Refused(Exception):
    """What the page may be told. The reasons can name hidden tables, so they stay on this machine."""


class Asking:
    def __init__(self, args: Namespace):
        self.args, self.folder = args, args.out.with_suffix("")
        self.latest: tuple[Graph, Project, list[dict[str, Any]], set[str]] | None = None
        self.one = threading.Lock()  # One question at a time, however many people ask.
        self.hits: OrderedDict[str, tuple[Hit, str | None]] = OrderedDict()
        self.ids: dict[tuple[Hit, str | None], str] = {}

    def learn(self, graph: Graph, project: Project, runs: list[dict[str, Any]], older: set[str]) -> None:
        """What the next answer goes by. `older` are runs that are only in their files."""
        self.latest = graph, project, runs, older

    def answer(self, question: dict[str, Any], reader: str | None = None) -> dict[str, Any]:
        texts = [question.get(k) for k in ("text", "in", "column", "hit", "beside", "refused")]
        if any(not isinstance(t, str | None) or len(t or "") > 10 * LONGEST for t in texts):
            raise Refused("That is not a question")
        typed, within, column, hit, beside, test = texts
        days, skip, sums = question.get("days"), question.get("skip", 0), question.get("sums", False)
        if (
            days not in (None, WEEK)
            or type(skip) is not int
            or not 0 <= skip < FURTHEST
            or type(sums) is not bool
        ):
            raise Refused("That is not a question")
        if self.latest is None:
            raise Refused("Still reading the platform, try again in a moment")
        if not self.one.acquire(timeout=warehouse.SECONDS):
            raise Refused("Somebody else's question is taking long")
        try:
            if beside:
                return self._compare(beside, days, reader)
            if test:
                return self._refused(within or "", test, skip, reader)
            if hit:
                return self._follow(hit, reader)
            return self._find((typed or "")[:LONGEST], within, column, sums)
        except NotTold:
            raise Refused("These rows can't be shown") from None
        except (CannotAsk, CannotFollow, ConfigError) as error:
            print(f"pipeops: {error}", file=sys.stderr)
            told = "The warehouse gave no answer" if isinstance(error, CannotAsk) else "That row is gone"
            told = "Too many rows are in it to follow" if isinstance(error, TooMany) else told
            told = "There is no such number on that day" if isinstance(error, NoOtherDay) else told
            dear = "This would cost more than one question may"
            raise Refused(dear if isinstance(error, TooDear) else told) from None
        finally:
            self.one.release()

    def _find(self, typed: str, within: str | None, column: str | None, sums: bool) -> dict[str, Any]:
        graph, project, *_ = self.latest
        with warehouse.connect(self.args.warehouse, TO_FIND) as ask:
            trail = Trail(project, graph, ask, self.args.audience)
            found = Found([]) if sums else find(trail, typed, within, column)
            if not found.hits:  # Only then, because every look costs.
                silent, found = found.silent, find_totals(trail, typed, within, column)
                found.silent = max(silent, found.silent)
        hits = []
        for hit in found.hits:
            through = within if within and within != hit.table else None
            hits.append(self._listed(hit, through))
        return {
            "hits": hits, "more": found.more, "silent": found.silent,
            "summed": found.summed, "vague": found.vague,
        }  # fmt: skip

    def _listed(self, hit: Hit, through: str | None = None) -> dict[str, Any]:
        """Something that can be asked about next."""
        token = uuid4().hex
        self.hits[token] = hit, through
        while len(self.hits) > REMEMBERED:
            self.hits.popitem(last=False)
        over = {"over": _over(hit.over)} if hit.over else {}
        return {"hit": token, "table": hit.table, "column": hit.column, "row": dict(hit.row)} | over

    def _refused(self, at: str, test: str, skip: int, reader: str | None) -> dict[str, Any]:
        """The rows a test does not want, as they are now. They are only told, and not kept anywhere."""
        graph, project, *_ = self.latest
        names = names_to_cut(graph, self.args.audience)
        with warehouse.connect(self.args.warehouse, TO_FIND) as ask:
            found = refused(Trail(project, graph, ask, self.args.audience), at, test, names, skip)
        given = {"platform": self.args.platform, "audience": self.args.audience, "table": at, "test": test}
        given |= {"reader": reader} if reader else {}
        record.add(self.args.log, "rows", **given, rows=len(found.hits), asked_on="canvas")
        rows = [
            self._listed(hit) | {"beside": beside, "times": times}
            for hit, beside, times in zip(found.hits, found.beside, found.times, strict=True)
        ]
        return {"rows": rows, "all": found.all, "most": FURTHEST}

    def _follow(self, token: str, reader: str | None) -> dict[str, Any]:
        if token not in self.hits:
            raise Refused("Too long ago, search again")
        hit, through = place = self.hits[token]

        def walk(new: Callable[[], Trail]) -> list[dict[str, Any]]:
            if hit.over:
                found = new().follow_total(hit.table, hit.column, dict(hit.row), hit.over, through)
            else:
                found = new().follow_row(hit.table, hit.column, hit.key, through, hit.value)
            return [found | {"id": self.ids.setdefault(place, found["id"])}]  # Links to it stay good.

        return self._walked(walk, reader)

    def _compare(self, of: str, days: int | None, reader: str | None) -> dict[str, Any]:
        """A number that was followed, once more, and next to it that of another day."""
        listed = next((v for v in listed_values(self.folder) if v["id"] == of), None)
        if listed is None or "over" in listed:
            raise Refused("Too long ago, search again")

        def walk(new: Callable[[], Trail]) -> list[dict[str, Any]]:
            now, then = new(), new()
            asked = (listed["table"], listed["column"], listed["row"], listed.get("through"))
            found = now.follow(*asked) | {"id": of}
            against, other = compare(now, then, days), then.answer
            same = (v["id"] for v in listed_values(self.folder) if other["asked"].items() <= v.items())
            other["id"] = against["id"] = next(same, other["id"])
            return [other, found | {"against": against}]

        return self._walked(walk, reader)

    def _walked(
        self, walk: Callable[[Callable[[], Trail]], list[dict[str, Any]]], reader: str | None
    ) -> dict[str, Any]:
        """Writes down what the walk brings back, and tells about the last of it."""
        while True:
            graph, project, runs, older = latest = self.latest
            runs = runs + [t for at in older if (t := self._run(at))]
            with warehouse.connect(self.args.warehouse) as ask:
                new = partial(Trail, project, graph, ask, self.args.audience, runs, self.args.repo)
                answers = walk(new)
            now = datetime.now(UTC)
            with LISTED:
                if self.latest is not latest:  # Something may have become secret meanwhile.
                    continue
                paths = [
                    write_value(self.folder, a, self.args.platform, now, self.args.audience) for a in answers
                ]
            for found, path in zip(answers, paths, strict=True):
                about = {k: found["asked"][k] for k in ("table", "column", "through") if k in found["asked"]}
                given = {"platform": self.args.platform, "audience": self.args.audience, "file": str(path)}
                given |= {"reader": reader} if reader else {}
                record.add(self.args.log, "value", **given, **about, asked_on="canvas")
            return {"id": found["id"], "at": now.isoformat(), **found["asked"]}

    def _run(self, at: str) -> dict[str, Any] | None:
        path: Path = self.folder / "traces" / f"{at}.json"
        return json.loads(path.read_text()) if path.exists() else None


def _over(over: Over) -> dict[str, str]:
    return {"column": over.column, "from": over.first, "to": over.last} if over.column else {}
