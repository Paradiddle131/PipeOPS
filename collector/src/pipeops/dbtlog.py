"""Read dbt's log while dbt runs, as the results file that dbt writes only at the end.

Both kinds of JSON log will do: the file (`--log-format-file json`) and what dbt prints (`--log-format json`).
dbt 2 leaves out much of what dbt 1 says here.
One log can hold many runs, and lines of other programs. A run without an end is still going.
"""

import json
from collections.abc import Iterable
from typing import Any

BUILDS = ("build", "run", "test", "seed", "snapshot", "retry", "clone")
OTHERS = ("compile", "generate", "show")  # They run queries as well, but build nothing.
ENDS = ("CommandCompleted", "EndOfRunSummary", "MainEncounteredError")
GOING = ("started", "compiling", "executing")


def documents(lines: Iterable[str]) -> list[dict[str, Any]]:
    """What each run's results file would say by now, and what such a file lacks: `running` and `error`."""
    runs: dict[str, Run] = {}
    for line in lines:
        try:
            event = json.loads(line) if line.startswith("{") else {}
        except json.JSONDecodeError:  # The last line can be half written.
            continue
        if about := event.get("info"):
            run = runs.setdefault(about["invocation_id"], Run(about))
            run.hear(about, event.get("data") or {})
    return [run.document() for run in runs.values() if run.command and (run.results or run.error)]


class Run:
    def __init__(self, first: dict[str, Any]):
        self.about, self.last, self.over = first, first["ts"], False
        self.results: dict[str, dict[str, Any]] = {}
        self.error: str | None = None
        self.errors: dict[str, str] = {}  # dbt 2 says what went wrong in a line of its own.
        self.asked = ""

    def hear(self, about: dict[str, Any], data: dict[str, Any]) -> None:
        name, self.last = about["name"], about["ts"]
        self.over = self.over or name in ENDS
        if name == "MainEncounteredError":
            self.error = data.get("exc") or about.get("msg")
        elif name == "MainReportArgs":
            self.asked = data["args"].get("invocation_command") or ""
        elif not (node := data.get("node_info")) or "batch_index" in data:
            return  # Of a table built in batches, one says nothing about the whole.
        elif "node_status" not in node:
            if about.get("level") == "error":
                self.errors[node["unique_id"]] = about.get("msg") or ""
        elif node.get("materialized") != "ephemeral":  # Never a table.
            self._result(node, data, about)

    def _result(self, node: dict[str, Any], data: dict[str, Any], about: dict[str, Any]) -> None:
        key, state, exact = node["unique_id"], node["node_status"], data.get("run_result")
        new = {"unique_id": key, "status": None, "thread_id": about["thread"]}
        result = self.results.setdefault(key, new)
        if (place := node.get("node_relation") or {}).get("alias") and not key.startswith("test."):
            result["called"] = f"{place['schema']}.{place['alias']}"
        times = {"started_at": _utc(node.get("node_started_at"))}
        ended = times | {"completed_at": _utc(node.get("node_finished_at")) or about["ts"]}
        if exact:
            answer = exact.get("adapter_response") or {}
            result |= {
                "status": exact["status"], "timing": exact.get("timing_info", [ended]),
                "message": exact.get("message") or result.get("message"),
                "execution_time": exact["execution_time"], "thread_id": exact.get("thread", about["thread"]),
                "adapter_response": {k: int(v) if isinstance(v, float) else v for k, v in answer.items()},
                "failures": None if state == "skipped" else exact.get("num_failures"),
            }  # fmt: skip
        elif state in GOING:
            result.setdefault("timing", [times])
        elif state != "None" and not result["status"]:
            result |= {
                "status": state, "timing": [ended], "execution_time": data.get("execution_time") or 0,
                "failures": data.get("num_failures"),
            }  # fmt: skip
        elif "msg" in data:
            result.setdefault("message", data["msg"])

    @property
    def command(self) -> str | None:
        """Printed logs don't name it."""
        words = self.asked.split()
        if words and words[0].rpartition("/")[2].startswith("dbt"):
            return next((w for w in words if w in BUILDS + OTHERS), None)
        kinds = {key.startswith("test.") for key in self.results if not key.startswith("operation.")}
        return "build" if len(kinds) != 1 else "test" if True in kinds else "run"

    def document(self) -> dict[str, Any]:
        for key, result in self.results.items():
            if key in self.errors and result["status"] in ("error", "fail") and not result.get("message"):
                result["message"] = self.errors[key]
        return {
            "metadata": {
                "invocation_id": self.about["invocation_id"],
                "invocation_started_at": self.about["ts"],
                "generated_at": self.last,
            },
            "args": {"which": self.command, "invocation_command": self.asked},
            "results": [r for r in self.results.values() if "timing" in r],
            "running": not self.over,
            "error": self.error,
        }


def _utc(time: str | None) -> str | None:
    return f"{time}Z" if time and time[-1] != "Z" else time or None
