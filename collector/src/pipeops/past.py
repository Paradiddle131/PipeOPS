"""Keep runs after what tools said about them is gone.

A run is collected again for as long as it is recent. After that it stays as it was last seen. It is kept
whole here, so that someone with less clearance can later be shown less of it.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .output import replace

MOST = 1000  # The page loads one line about each of them.

Trace = dict[str, Any]


class Past:
    def __init__(self, folder: Path, days: int):
        self.folder, self.days = folder, days
        folder.mkdir(parents=True, exist_ok=True)
        self.starts = {p.stem: _start(json.loads(p.read_text())) for p in folder.glob("*.json")}
        self.said: dict[str, str] = {}
        self.shown_to: dict[str, set[str]] = {}  # What each audience may not see.
        self.given: dict[str, set[str]] = {}  # The tables on each canvas when that was last written down.
        self.history: tuple | None = None  # What changed the code, as `cli` read it from the repository.

    def join(self, collected: list[Trace]) -> tuple[list[Trace], set[str]]:
        """The runs that tools still know, and which older ones there are."""
        since = (datetime.now(UTC) - timedelta(days=self.days)).isoformat()
        recent = [t for t in collected if _start(t) >= since or t["summary"]["id"] not in self.starts]
        ids = {t["summary"]["id"] for t in recent}
        for at in [at for at, start in self.starts.items() if start >= since and at not in ids]:
            self._forget(at)  # Turned out to be a part of another run.
        for trace in recent:
            self._keep(trace)
        for at in sorted(self.starts, key=self.starts.__getitem__, reverse=True)[MOST:]:
            self._forget(at)
        recent = [t for t in recent if t["summary"]["id"] in self.starts]
        return recent, self.starts.keys() - ids

    def show(
        self, recent: list[Trace], older: set[str], hidden: set[str], audience: str
    ) -> tuple[list[Trace], set[str]]:
        """The runs to publish now, and the older ones that can stay as they were published."""
        if self.shown_to.get(audience) == hidden:
            return recent, older
        # Cut the older ones anew, for whoever may read them now.
        return recent + [json.loads(self._path(at).read_text()) for at in sorted(older)], set()

    def _path(self, at: str) -> Path:
        return self.folder / f"{at}.json"

    def _keep(self, trace: Trace) -> None:
        at, text = trace["summary"]["id"], json.dumps(trace)
        said = hashlib.sha256(text.encode()).hexdigest()
        if self.said.get(at) != said:
            replace(self._path(at), text)
        self.said[at], self.starts[at] = said, _start(trace)

    def _forget(self, at: str) -> None:
        self._path(at).unlink(missing_ok=True)
        self.starts.pop(at, None)
        self.said.pop(at, None)


def _start(trace: Trace) -> str:
    """Times are all in UTC, but not all written alike: compare to the second."""
    about = trace["summary"]
    return (about.get("start") or about.get("queued_at") or "9")[:19]
