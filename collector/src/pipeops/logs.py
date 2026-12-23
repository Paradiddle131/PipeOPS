"""Pick the few lines of a failed task's log that say what went wrong.

The end of a log rarely says it: programs clean up after an error, and Airflow adds its own words. So every
line gets a weight for how much it sounds like the reason, and the heaviest few are kept in their order.
"""

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from .text import without_values

MOST = 6
LONG = 360  # A nested error has its reason at the end, so a long line loses its middle.
COLOURS = re.compile(r"\x1b\[[\d;]*m")
FROM_POD = re.compile(r"^\[(?!(?:error|warning)\])[\w-]+\] ")  # The container. dbt 2 puts a level there.
CHATTER = (
    "py.warnings", "openlineage", "airflow.providers.openlineage", "airflow.dag_processing",
    "cosmos.operators", "cosmos.converter", "cosmos.dbt.graph")  # fmt: skip
OWN = re.compile(  # What Airflow or a shell is about to do, passwords and all.
    r"^(Running command: |Tmp dir root location: |Output:$|\++ |trigger \S+ .*(starting|completed)$)"
)
WRAPPER = re.compile(  # Says that something failed, which the red mark on the table says already.
    r"^(Task failed with exception|Command exited with|Container '|Completed with \d+ errors?,"
    r"|(Airflow\w*Exception: )?((Bash|dbt) command failed|Pod \S+ returned)"
    r"|(\w*Error|\w*Exception): Command .* returned non-zero"
    r"|=+ Errors and Warnings =+|Finished '\w+' with \d|Summary: \d+ total)"  # dbt 2
)
CUT_SHORT = re.compile(
    r"^(Command|Container) .*code[ =](-9|-11|-15|124|137|139|143)\b"
)  # Killed, or timed out.
CLOCK = r"(?:\[?[\dT:.,/ +-]{8,}Z?\]?\s*)?"  # What many programs put before each line.
QUIET = re.compile(rf"^{CLOCK}\[?(DEBUG|INFO|NOTICE|WARN(ING)?)\b", re.IGNORECASE)
RAISED = re.compile(
    r"^(Caused by: |Uncaught |Exception in thread \S+ )?([\w$]+\.)*"
    r"[A-Z]\w*(Error|Exception|Interrupt|Exit|Timeout)\b(:|$)"
)
LEVEL = r"(ERROR|FATAL|CRITICAL|PANIC|SEVERE)\b"
LOUD = re.compile(rf"^{CLOCK}\W*{LEVEL}|\b{LEVEL} ?[:\]]|^\[error\] \[")
BAD = re.compile(
    r"\b(errors?|fail(ed|ure|s)?|fatal|denied|refused|rejected|invalid|not found|no such|cannot|can't"
    r"|could not|unable to|exceeded|timed out|timeout|killed|segmentation fault|out of memory|missing"
    r"|does not exist|undefined|unexpected|panicked|quota)\b",
    re.IGNORECASE,
)
FINE = re.compile(
    r"\b(0|no|zero|without) (errors?|failures?|failed)\b|\b(retry|will (ask|try) again|partial parsing)",
    re.IGNORECASE,
)
FRAME = re.compile(r"^\s*(at \S|File \"|\.\.\. \d+ more|~*\^+[~^]*\s*$)")
LIBRARY = re.compile(r"site-packages|/lib/python\d|<frozen|node:internal|node_modules")
RULE = 10  # Weights: an exception, or a line its program calls an error.
FAINT = 3  # Up to here a line only says that something failed, or its program called it a warning.


def pick(log: list[dict[str, Any]], good: Callable[[], list[dict[str, Any]]] = list) -> dict[str, Any]:
    """The lines that matter, and how many the task wrote. `log` is what Airflow's API returns.

    `good` gets the log of a run that went well. It is asked for only when no line sounds like the reason:
    then the reason is among what is not in there.
    """
    said = list(_said(log))
    weights = _weigh([text for text, _ in said])
    for at, (text, loud) in enumerate(said):
        if loud and not WRAPPER.match(text):
            weights[at] = max(weights[at], RULE)
    last: dict[str, int] = {}  # Tries repeat themselves. The last time is the one that counted.
    for at, (text, _) in enumerate(said):
        if re.search(r"\w", text):
            last[_shape(text)] = at
    ranked = sorted((at for at in last.values() if weights[at] > FAINT), key=lambda at: (-weights[at], -at))
    if last and not ranked:
        usual = {_shape(text) for text, _ in _said(good())}
        ranked = sorted((at for shape, at in last.items() if shape not in usual), reverse=True)
        ranked = [at for at in ranked if weights[at] != 1] or ranked
    lines = [_shorten(without_values(said[at][0])) for at in sorted(ranked[:MOST])]
    # dbt says twice in a row where it was
    lines = [line for at, line in enumerate(lines) if not _says_again(line, *lines[at + 1 : at + 2])]
    return {"lines": lines, "of": len(said)}


def _says_again(line: str, then: str = "") -> bool:
    where = line.partition("[ERROR]: in ")[2]
    return bool(where) and then.endswith(where)


def _shape(text: str) -> str:
    return re.sub(r"\d+", "0", text)


def _said(log: list[dict[str, Any]]) -> Iterator[tuple[str, bool]]:
    """What the task itself wrote, line by line, and whether it was logged as an error."""
    own, lines = False, []
    for line in log:
        text = COLOURS.sub("", str(line.get("event") or "")).rstrip()
        if text.startswith(("::group::", "::endgroup::")):
            own = text.endswith(("Pre Execute", "Post Execute", "source details"))
        if own or text.startswith("::") or OWN.match(text) or (line.get("logger") or "").startswith(CHATTER):
            continue
        lines.append((text, line.get("level") in ("error", "critical")))
        for problem in line.get("error_detail") or []:
            if at := _where(problem.get("frames") or []):
                lines.append((at, False))
            what = problem["exc_value"].split("\nremote_pod:")[0]
            first, _, rest = f"{problem['exc_type']}: {what}".partition("\n")
            if rest.count("\n") < MOST:
                first, rest = f"{first}\n{rest}".strip(), ""
            lines += [(first, True), (rest, False)]  # The rest is all that a program printed.
    from_pod = any(FROM_POD.match(text) for text, _ in lines)  # The rest is Airflow talking about the pod.
    for text, loud in lines:
        if not from_pod or loud or FROM_POD.match(text):
            for part in _plain(FROM_POD.sub("", text)).splitlines():
                yield part, loud


def _where(frames: list[dict[str, Any]]) -> str | None:
    own = [f for f in frames if not LIBRARY.search(f["filename"])]
    return f'  File "{own[-1]["filename"]}", line {own[-1]["lineno"]}, in {own[-1]["name"]}' if own else None


def _plain(text: str) -> str:
    """A line of JSON as a program would have printed it."""
    if text.startswith("{") and text.endswith("}"):
        try:
            said = json.loads(text)
        except ValueError:
            return text
        level, words = (
            next((said[k] for k in names if isinstance(said.get(k), str)), "")
            for names in (("severity", "level", "levelname"), ("message", "msg", "event"))
        )
        return f"{level.upper()} {words}".strip() if words else text
    return text


def _weigh(lines: list[str]) -> list[int]:
    weights = [0] * len(lines)
    own_frame = None  # Where the task's own code was when it went wrong.
    heading = 0  # What the line above weighs, for one that goes on about it.
    inside = False  # A traceback also quotes the code, which can hold anything.
    for at, line in enumerate(lines):
        if not re.search(r"\w", re.sub(rf"^{CLOCK}", "", line)):
            continue
        if FRAME.match(line):
            if re.match(r'\s*File "', line) and not LIBRARY.search(line):
                own_frame = at
            continue
        if line.startswith("Traceback "):
            if at and not weights[at - 1] and re.search(r"\d\d:\d\d:\d\d", lines[at - 1]):
                weights[at - 1] = RULE - 2  # What the program had to say about it.
            own_frame, heading, inside = None, 0, True
            continue
        inside = inside and line.startswith("  ")
        if inside:
            continue
        body = re.sub(rf"^{CLOCK}", "", line)
        if WRAPPER.match(body):
            weights[at], heading = (RULE - 3 if CUT_SHORT.match(body) else 1), 0
        elif RAISED.match(body) or (LOUD.search(line) and not FINE.search(line)):
            weights[at] = heading = RULE
            if own_frame is not None and RAISED.match(body):
                weights[own_frame] = RULE - 3
                own_frame = None
        elif heading > 2 and (body.startswith(" ") or lines[at - 1].endswith(":")):
            weights[at] = heading = heading - 1
        elif BAD.search(body) and not FINE.search(body):
            weights[at] = FAINT if QUIET.match(line) else 6
            heading = 0 if QUIET.match(line) else 6
        else:
            heading = 0
    return weights


def _shorten(text: str) -> str:
    return text if len(text) <= LONG else f"{text[: LONG // 2]} … {text[-LONG // 2 :]}"
