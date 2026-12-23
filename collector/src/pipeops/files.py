"""Read JSON files, plain or gzipped, that hold one document or many, one after another.

A tool that is stopped halfway leaves half a line, and goes on behind it. That is left out and remembered in
`damaged`, because what is missing may be the one failure of the night.
"""

import gzip
import json
import re
import time
import zlib
from collections.abc import Callable, Hashable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .graph import ConfigError, parse_time

Document = dict[str, Any]
About = Callable[[Document], tuple[Hashable, Hashable]]  # Which job it is about, and which run of it.

STILL_WRITING = 60  # Seconds.
KEPT = 2  # Runs of a job. Two, because the events of one that starts late mix with those of the one before.
_TIME = re.compile(  # As OpenLineage, Kubernetes and OpenTelemetry write it.
    rb'"(?:eventTime|(?:creation|deletion|last)Timestamp|lastTransitionTime|finishedAt)": ?"([^"]+)"'
    rb'|TimeUnixNano": ?"?(\d{19})'
)


@dataclass
class _Read:
    """How far a file that only grows was too old, and what of that is still worth knowing."""

    file: int
    at: int = 0
    jobs: dict[Hashable, dict[Hashable, list[Document]]] = field(default_factory=dict)

    def keep(self, document: Document, about: About) -> None:
        job, run = about(document)
        runs = self.jobs.setdefault(job, {})
        runs.setdefault(run, []).append(document)
        while len(runs) > KEPT:
            del runs[next(iter(runs))]


damaged: set[Path] = set()  # Files in which something could not be read, until the next look.
_since: datetime | None = None
_read: dict[Path, _Read] = {}


def read_since(when: datetime | None) -> None:
    """Read what is older than this only once. Without it, every read starts at the front of a file."""
    global _since
    _since = when
    if when is None:
        _read.clear()


def load(path: Path) -> dict[str, Any]:
    """One document, or nothing when there is none."""
    try:
        return json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        damaged.add(path)
        return {}


def settled(path: Path) -> dict[str, Any]:
    """Like `load`, but what a tool may still be writing is worth another look."""
    was = path in damaged
    found = load(path)
    if path in damaged and not was and time.time() - path.stat().st_mtime < STILL_WRITING:
        damaged.remove(path)
        raise ConfigError(f"{path} is half written")
    return found


def documents(files: list[Path], about: About | None = None) -> Iterator[Document]:
    """Of old ones only the last runs of each job come back, and only when it is told what they are about."""
    decoder = json.JSONDecoder()
    for path in files:
        at = 0
        if path.suffix == ".gz":
            text = _unzipped(path)
        else:
            old = _skip(path, about) if _since else _Read(0)
            yield from (d for runs in old.jobs.values() for run in runs.values() for d in run)
            with path.open("rb") as file:
                file.seek(old.at)
                text = file.read().decode(errors="replace")  # The end can be half a letter.
        while (at := _next(text, at)) < len(text):
            try:
                found, at = decoder.raw_decode(text, at)
            except json.JSONDecodeError:
                if text.find("\n", at) == -1:  # The last one, still being written.
                    break
                damaged.add(path)
                at = text.find("\n{", at)
                if at == -1:
                    break
                continue
            yield found


def _unzipped(path: Path) -> str:
    parts = []
    with gzip.open(path) as file:
        try:
            while part := file.read(1 << 20):
                parts.append(part)
        except (EOFError, gzip.BadGzipFile, zlib.error):
            damaged.add(path)
    return b"".join(parts).decode(errors="replace")


def _skip(path: Path, about: About | None) -> _Read:
    """Goes on where it stopped, up to the first line that is recent or does not say when it is from."""
    now = path.stat()
    old = _read.get(path)
    if not old or old.file != now.st_ino or old.at > now.st_size:  # Another file under the same name.
        old = _read[path] = _Read(now.st_ino)
    with path.open("rb") as file:
        file.seek(old.at)
        for line in file:
            when = _time(line)
            if not when or not _since or when >= _since or not line.endswith(b"\n"):
                break
            if about:
                try:
                    old.keep(json.loads(line), about)
                except json.JSONDecodeError:
                    damaged.add(path)
            old.at += len(line)
    return old


def _time(line: bytes) -> datetime | None:
    """The latest one in it: a line can hold many documents."""
    times = [
        parse_time(iso.decode()) if iso else datetime.fromtimestamp(int(nano) / 1e9, UTC)
        for iso, nano in _TIME.findall(line)
    ]
    return max(times, default=None)


def _next(text: str, at: int) -> int:
    while at < len(text) and text[at].isspace():
        at += 1
    return at
