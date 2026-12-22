"""Keep a record of what PipeOPS gave to whom: every graph it wrote, for which audience, and every value.

Each line holds the hash of the line before it, so a line that was changed or taken out shows. Lines cut off
the end don't: keep a copy elsewhere if that matters.
"""

import getpass
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FIRST = "0" * 64


def add(log: Path, did: str, **about: Any) -> None:
    who = os.environ.get("PIPEOPS_USER") or os.environ.get("GITHUB_ACTOR") or getpass.getuser()
    lines = log.read_text().splitlines() if log.exists() else []
    entry = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "who": who, "did": did, **about}
    entry["after"] = _hash(lines[-1]) if lines else FIRST
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read(log: Path) -> tuple[list[dict[str, Any]], int | None]:
    """Every entry, and the number of the first line that does not follow from the one before it."""
    entries, broken, before = [], None, FIRST
    for number, line in enumerate(log.read_text().splitlines(), 1):
        entry = json.loads(line)
        if entry["after"] != before and broken is None:
            broken = number
        entries.append(entry)
        before = _hash(line)
    return entries, broken


def fingerprint(path: Path) -> str:
    """Tells later whether a file somebody has is the one that was written."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash(line: str) -> str:
    return hashlib.sha256(line.encode()).hexdigest()
