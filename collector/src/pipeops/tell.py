"""Tell someone who is not looking: one message when a problem starts, and one when it is over.

A message leaves the platform and stays where it went, so it is written for an audience of its own.
"""

import json
import sys
import time
import urllib.request
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from . import record
from .files import load
from .graph import ConfigError, Graph, iso, parse_time, spell
from .output import replace
from .text import without_values

SETTLED = timedelta(seconds=60)  # A first idea of what went wrong often changes when the next tool reports.
MOST = 5  # Messages at once. More become a single one.
NAMED = 3
PATIENCE = 10  # Seconds for the receiver to answer.
LONGEST = 300  # Seconds between tries when it does not.


@dataclass
class Item:
    """Something that is wrong, or was."""

    id: str
    text: str
    since: datetime
    over: datetime | None = None
    ended: bool = True  # Not while a run is still trying.
    runs: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)  # where it began and what failed
    failed: list[str] = field(default_factory=list)
    holds: list[str] = field(default_factory=list)  # what waits for it, dashboards and files first

    def is_also(self, was: dict[str, Any]) -> bool:
        """A problem gets another name when more becomes known about why it happened."""
        same_place = set(self.tables) & set(was["tables"]) or iso(self.since.timestamp()) == was["since"]
        return bool(set(self.runs) & set(was["runs"]) and same_place)


def items(problems: list[dict[str, Any]], traces: list[dict[str, Any]], graph: Graph) -> list[Item]:
    failed = {t["summary"]["id"] for t in traces if t["summary"]["status"] in ("failed", "blocked")}
    out = []
    for p in problems:
        if p["kind"] == "stopped":  # Whoever did it knows.
            continue
        latest = p["times"][0]
        out.append(Item(
            p["id"], p["text"] if p["sure"] == "known" else f"{p['text']} (probably)",
            parse_time(latest["since"]), parse_time(latest["over"]) if "over" in latest else None,
            not failed.isdisjoint(latest["runs"]), latest["runs"], [*p["began"], *p["failed"]],
            p["failed"], _ends_first(p["held_up"], graph),
        ))  # fmt: skip
    return out


def missed(late: list[dict[str, Any]], graph: Graph, built: dict[str, datetime]) -> list[Item]:
    """A run that never came fails nowhere. It is over when the tables that wait for it are built."""
    waits: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for entry in late:
        if (run := entry.get("missing")) and not entry.get("ahead"):  # Paused may be meant, until it is due.
            waits[run["pipeline"], run["since"]].append(entry)
    out = []
    for (pipeline, since), entries in waits.items():
        tables = [e["node"] for e in entries]
        filled = [at for at in tables if at in built]  # No dashboards.
        text = f"{pipeline} did not start" if "earliest" in entries[0] else entries[0]["text"]
        out.append(Item(
            f"run {pipeline} after {since}", text, parse_time(entries[0]["missing"]["due"]),
            tables=tables, failed=filled, holds=_ends_first(tables, graph),
        ))  # fmt: skip
    return out


def _ends_first(tables: list[str], graph: Graph) -> list[str]:
    """Dashboards and files, then tables."""
    return sorted(
        (at for at in tables if at in graph.nodes), key=lambda at: graph.nodes[at]["stage"] != "output"
    )


def doubted(graph: Graph, found: dict[str, list]) -> set[str]:
    """Dashboards and files that something is still wrong with, such as days that are missing."""
    spoilt = {c["node"] for c in found["carried"]}
    ends = (n for n in graph.nodes.values() if n["stage"] == "output")
    return {n["id"] for n in ends if n["id"] in spoilt or n["status"] in ("failed", "blocked", "stale")}


def built(graph: Graph, traces: list[dict[str, Any]]) -> dict[str, datetime]:
    """When each table was last filled, of those that are fine. Some are only seen in runs."""
    times = [(n["id"], n["last_run_at"]) for n in graph.nodes.values() if n.get("last_run_at")]
    for table in (table for t in traces for table in t["summary"]["tables"]):
        if table["status"] == "ok" and table.get("end"):
            times.append((table["node"], table["end"]))
    out: dict[str, datetime] = {}
    for at, filled in times:
        if at in graph.nodes and graph.nodes[at]["status"] not in ("failed", "blocked", "unknown"):
            out[at] = max(parse_time(filled), out.get(at, parse_time(filled)))
    return out


def sources(told: Iterable[dict[str, Any]], now: datetime) -> list[Item]:
    """A source that no longer answers hides every other problem."""
    return [
        Item(
            f"source {s['name']}",
            s.get("problem") or f"{s['name']} is back",
            parse_time(s["heard"]) if s.get("heard") else now,
            None if s.get("problem") else now,
        )
        for s in sorted(told, key=lambda s: bool(s.get("problem")))  # Of two Airflows, the silent one counts.
    ]


class Teller:
    def __init__(self, url: str, audience: str, link: str | None, args: Any):
        if urlsplit(url).scheme not in ("http", "https"):
            raise ConfigError("--tell needs the http address of a webhook")
        self.url, self.audience, self.link = url, audience, link
        self.platform, self.graph, self.log = args.platform, args.out.stem, args.log
        self.signed = bool(getattr(args, "signin", None))
        self.keep = timedelta(days=args.days)
        self.path: Path = args.state / "told.json"
        kept = load(self.path)
        # What others were told may be more than these readers may know.
        self.known: dict[str, dict[str, Any]] = kept["told"] if kept.get("audience") == audience else {}
        self.found: list[Item] = []
        self.built: dict[str, datetime] = {}
        self.names: dict[str, str] = {}
        self.doubted: set[str] = set()
        self.heard: list[Item] | None = None  # Nothing can be over before the first look.
        self.wait, self.again = 0.0, 0.0
        self.trouble: str | None = None

    def learn(self, graph: Graph, traces: list[dict[str, Any]], found: dict[str, list]) -> None:
        """All of it cut for the audience of the messages."""
        self.built, self.doubted = built(graph, traces), doubted(graph, found)
        self.names = {at: n["name"] for at, n in graph.nodes.items()}
        self.found = items(found["problems"], traces, graph) + missed(found["late"], graph, self.built)

    def hear(self, told: Iterable[dict[str, Any]], now: datetime) -> None:
        self.heard = [*self.found, *sources(told, now)]

    def send(self, now: datetime) -> None:
        if self.heard is None or time.monotonic() < self.again:
            return
        before = json.dumps(self.known)
        starts, ends = self._news({i.id: i for i in self.heard}, now)
        said = [(self._start(i), [(i.id, i)]) for i in starts]
        said += [(self._end(i, self.known[at]), [(at, None)]) for at, i in ends]
        if len(said) > MOST:
            lines = [text.split("\n")[0].removeprefix(f"{self.platform}: ") for text, _ in said]
            more = [f"and {len(said) - MOST} more"]
            head = f"{self.platform}: {len(starts)} problems started and {len(ends)} are over"
            text = "\n".join([head, *(f"- {line}" for line in lines[:MOST]), *more, *self._address({})])
            said = [(text, [done for _, some in said for done in some])]
        for text, done in said:
            if not self._post(text):
                break
            record.add(
                self.log, "tell", platform=self.platform, audience=self.audience, file="a webhook",
                problems=[at for at, _ in done],
            )  # fmt: skip
            for at, item in done:
                if item:
                    self.known[at]["told"] = True
                else:
                    del self.known[at]
            self._keep()  # Each one, so that a restart in between repeats nothing.
        if json.dumps(self.known) != before:
            self._keep()

    def _news(self, by_id: dict[str, Item], now: datetime) -> tuple[list[Item], list[tuple[str, Item]]]:
        starts, ends = [], []
        # When a run is deleted, only what was over before it is left of its problem.
        by_id = {
            at: i for at, i in by_id.items()
            if not (i.over and at in self.known and i.over < parse_time(self.known[at]["since"]))
        }  # fmt: skip
        for at in [at for at in self.known if at not in by_id]:
            was = self.known[at]
            fresh = (i for i in by_id.values() if i.id not in self.known and i.is_also(was))
            if item := next(fresh, None):
                self.known[item.id] = self.known.pop(at)
            elif not was["told"]:
                del self.known[at]
            elif over := self._built_since(was):  # dbt keeps only its last results.
                ends.append((at, Item(at, was["text"], parse_time(was["since"]), over)))
            # Out of sight is not over: it may only be too old.
            elif now - parse_time(was.setdefault("gone", now.isoformat())) > self.keep:
                del self.known[at]
        for at, item in by_id.items():
            was = self.known.get(at)
            if item.over:
                if was and was["told"]:
                    ends.append((at, item))
                else:
                    self.known.pop(at, None)
                continue
            if not was:
                was = self.known[at] = {"seen": now.isoformat(), "told": False}
            was.pop("gone", None)
            was |= {"text": item.text, "runs": item.runs, "tables": item.tables, "failed": item.failed}
            was["holds"] = item.holds
            was.setdefault("since", iso(item.since.timestamp()))
            if not was["told"] and item.ended and now - parse_time(was["seen"]) >= SETTLED:
                starts.append(item)
        return starts, ends

    def _built_since(self, was: dict[str, Any]) -> datetime | None:
        times = [self.built.get(at) for at in was["failed"]]
        since = parse_time(was["since"])
        return max(times) if times and all(t and t > since for t in times) else None

    def _start(self, item: Item) -> str:
        lines = [f"{self.platform}: {_safe(item.text)}"]
        if item.holds:
            lines.append(f"Holds up {self._few(item.holds)}")
        return "\n".join([*lines, *self._place(item.runs, item.tables)])

    def _end(self, item: Item, was: dict[str, Any]) -> str:
        lasted = spell((item.over - parse_time(was["since"])).total_seconds())
        lines = [f"{self.platform}: over after {lasted}: {_safe(item.text)}"]
        if still := [at for at in was.get("holds", []) if at in self.doubted]:
            lines.append(f"Not right yet: {self._few(still)}")
        return "\n".join([*lines, *self._place(was["runs"], was["tables"])])

    def _few(self, tables: list[str]) -> str:
        more = len(tables) - NAMED
        names = ", ".join(_safe(self.names.get(at, at)) for at in tables[:NAMED])
        return names + (f" and {more} more" if more > 0 else "")

    def _place(self, runs: list[str], tables: list[str]) -> list[str]:
        about = {"run": runs[0]} if runs else {}
        return self._address(about | ({"table": tables[0]} if tables else {}))

    def _address(self, about: dict[str, str]) -> list[str]:
        # Signing in on the way loses what comes after a #.
        mark = "?" if self.signed else "#"
        return [f"{self.link}{mark}{urlencode({'graph': self.graph, **about})}"] if self.link else []

    def _keep(self) -> None:
        replace(self.path, json.dumps({"audience": self.audience, "told": self.known}))

    def _post(self, text: str) -> bool:
        """Chat tools agree on `text`, and some refuse anything beside it."""
        asked = urllib.request.Request(
            self.url, json.dumps({"text": text}).encode(), {"Content-Type": "application/json"}
        )
        try:
            OPENER.open(asked, timeout=PATIENCE).close()
        except Exception as error:  # Never the address: whoever has it can post there.
            self.wait = min(LONGEST, self.wait * 2 or 5)
            self.again = time.monotonic() + self.wait
            why = getattr(error, "code", None) or type(error).__name__
            if not self.trouble:
                print(f"pipeops: the webhook did not take a message: {why}", file=sys.stderr)
            self.trouble = "Messages about problems do not arrive"
            return False
        self.wait, self.trouble = 0.0, None
        return True


class _Stay(urllib.request.HTTPRedirectHandler):
    """Going along with a redirect drops the message and looks like success."""

    def redirect_request(self, *_: Any) -> None:
        return None


OPENER = urllib.request.build_opener(_Stay)


def _safe(text: str) -> str:
    """No data, and nothing that a chat tool takes for a link or for calling everyone."""
    text = without_values(text).replace("<", "‹").replace(">", "›").replace("@", "@\u200b")
    return " ".join(text.split())
