"""Read JSON files, plain or gzipped, that hold one document or many, one after another."""

import gzip
import json
import re
from collections.abc import Callable, Hashable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .graph import parse_time

Document = dict[str, Any]
About = Callable[[Document], tuple[Hashable, Hashable]]  # Which job it is about, and which run of it.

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


_since: datetime | None = None
_read: dict[Path, _Read] = {}


def read_since(when: datetime | None) -> None:
    """Read what is older than this only once. Without it, every read starts at the front of a file."""
    global _since
    _since = when
    if when is None:
        _read.clear()


def documents(files: list[Path], about: About | None = None) -> Iterator[Document]:
    """Of old ones only the last runs of each job come back, and only when it is told what they are about."""
    decoder = json.JSONDecoder()
    for path in files:
        at = 0
        if path.suffix == ".gz":
            with gzip.open(path, "rt") as file:
                text = file.read()
        else:
            old = _skip(path, about) if _since else _Read(0)
            yield from (d for runs in old.jobs.values() for run in runs.values() for d in run)
            with path.open("rb") as file:
                file.seek(old.at)
                text = file.read().decode()
        while (at := _next(text, at)) < len(text):
            try:
                found, at = decoder.raw_decode(text, at)
            except json.JSONDecodeError:
                if text.find("\n", at) == -1:  # The last one, still being written.
                    break
                raise
            yield found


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
                old.keep(json.loads(line), about)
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
