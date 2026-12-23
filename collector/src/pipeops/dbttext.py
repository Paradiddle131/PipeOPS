"""Read what dbt prints for people, for where nothing else is left of a run. `dbtlog` reads its JSON.

Such a log names tables and tests but not their dbt ids, so each result says what it is `called`.
"""

import re
from collections.abc import Iterable
from typing import Any

from .logs import COLOURS

CLOCK = re.compile(r"^\d\d:\d\d:\d\d(?:\.\d+)?(?:\s{1,2}|$)")
STARTS = re.compile(r"Running with dbt[=:-]")
NODE = re.compile(
    r"(\d+) of \d+ (?!START batch|OK batch|ERROR batch)(START|[A-Z][A-Z-]*)\b(.*?)[ .]*\[(.*)\]$"
)
OVER = re.compile(r"Done\. PASS=|Finished running |Encountered an error")
PROBLEM = re.compile(r"(?:[\w ]+ Error|Failure) in \w+ ([\w.-]+) \(")
TOOK = re.compile(r"(.*?)(?: in ([\d.]+)s)?")
ROWS = re.compile(r"(?:\(|\b)(\d+)(?:\.0)?(?: rows?\b.*|\)?)$")
STATUS = {
    "OK": "success",
    "PASS": "pass",
    "WARN": "warn",
    "FAIL": "fail",
    "ERROR": "error",
    "SKIP": "skipped",
}


def documents(lines: Iterable[tuple[str, str]], job: str) -> list[dict[str, Any]]:
    """What the results files of the runs in it would say. Each line comes with when it was printed."""
    runs: list[Run] = []
    for at, line in lines:
        text = COLOURS.sub("", line).rstrip()
        said = plain(text)
        if STARTS.match(said):
            runs.append(Run(f"{job}-{len(runs)}", at))
        elif runs:
            runs[-1].hear(at, said, own=said != text)
    return [run.document() for run in runs if run.results]


def plain(line: str) -> str:
    """Without the time that dbt puts in front."""
    return CLOCK.sub("", COLOURS.sub("", line).rstrip())


class Run:
    def __init__(self, name: str, at: str):
        self.name, self.began, self.last, self.over = name, at, at, False
        self.results: dict[str, dict[str, Any]] = {}
        self.kinds: set[str] = set()
        self.about: dict[str, Any] | None = None  # Whose problem the next lines are about.

    def hear(self, at: str, said: str, own: bool) -> None:
        if own:
            self.last = at
        self.over = self.over or bool(OVER.match(said))
        if node := NODE.match(said):
            self._node(at, *node.groups())
        elif problem := PROBLEM.search(said):
            self.about = self._called(problem[1])
        elif self.about and said.strip():
            words = said.strip()
            if words.startswith("compiled code at") or (own and "message" in self.about):
                self.about = None
            else:
                self.about["message"] = f"{self.about.get('message', '')}\n{words}".strip()[:500]

    def _node(self, at: str, number: str, state: str, about: str, end: str) -> None:
        words = about.split()
        if not words or (state != "START" and state not in STATUS):
            return
        result = self.results.setdefault(
            number, {"called": words[-1], "status": None, "timing": [{"started_at": at}], "execution_time": 0}
        )
        if state == "START":
            self.kinds |= {k for k in ("test", "seed", "snapshot") if k in words[:-1]} or {"run"}
            return
        what, seconds = TOOK.fullmatch(end).groups()
        result |= {"status": STATUS[state], "execution_time": float(seconds or 0)}
        result["timing"] = [] if state == "SKIP" else [{**result["timing"][0], "completed_at": at}]
        count = ROWS.search(what)
        if state == "OK" and count:
            code = what[: count.start()].strip(" (0") or "SUCCESS"
            result["adapter_response"] = {"rows_affected": int(count[1]), "code": code}
        elif state in ("FAIL", "WARN") and words[0].isdigit():
            result["failures"] = int(words[0])

    def _called(self, name: str) -> dict[str, Any] | None:
        """dbt names a table here without its schema."""
        bad = [r for r in self.results.values() if r["status"] in ("error", "fail", "warn")]
        return next((r for r in bad if r["called"].rpartition(".")[2] == name), None)

    def document(self) -> dict[str, Any]:
        which = next(iter(self.kinds)) if len(self.kinds) == 1 else "build"
        return {
            "metadata": {
                "invocation_id": self.name, "invocation_started_at": self.began, "generated_at": self.last,
            },
            "args": {"which": which},
            "results": list(self.results.values()),
            "error": None if self.over else "dbt was stopped",
        }  # fmt: skip
