"""When Airflow or GitHub starts each pipeline next, and what keeps it from doing so.

A run that never came leaves no record, so its tables look as good as the day before. Only the plan shows it.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from .analysis import Analysis, root
from .files import documents
from .graph import iso, parse_time

GRACE = timedelta(minutes=5)  # Airflow starts a run within seconds. Under load it can take longer.
SOON = timedelta(days=1)  # What keeps the next run from coming is worth saying this long before.
STOPPED = {  # The first that fits. Each says that no run will come by itself.
    "has_import_errors": "Airflow cannot read the code of {}",  # Soon after, it is stale too.
    "is_stale": "{} is no longer in Airflow",
    "is_paused": "{} is paused in Airflow",
    "is_off": "{} is switched off in GitHub",
    "is_idle": "GitHub switched {} off, because the repository had no activity for 60 days",
}


@dataclass
class Plan:
    name: str
    next: datetime  # The last one that did not come, if any: Airflow moves it on while a pipeline is paused.
    stopped: str | None = None
    grace: timedelta = GRACE
    tool: str = "Airflow"
    asked: datetime | None = None  # When its own tool was last heard, if that is not Airflow.

    def due(self, now: datetime) -> bool:
        """What came after its tool was asked is not known, so that is as far as this can tell."""
        return self.next + self.grace < (min(now, self.asked) if self.asked else now)

    def why(self, now: datetime) -> str:
        return self.stopped or f"{self.name} should have started {_spell(now - self.next)} ago"


def plans(records: list[Path]) -> tuple[dict[str, Plan], datetime | None]:
    """Of the pipelines that run by the clock, and when Airflow was asked. Older records do not say."""
    found, asked = {}, None
    for saved in documents(records):
        for about in saved.get("pipelines", []):
            told = parse_time(saved["asked_at"])
            asked = min(asked or told, told)
            name = about["dag_id"]
            if at := about.get("next_dagrun_run_after"):
                stopped = next((text.format(name) for key, text in STOPPED.items() if about.get(key)), None)
                found[name] = Plan(name, parse_time(at), stopped)
                if own := about.get("asked_at"):
                    found[name].asked, found[name].tool = parse_time(own), about["tool"]
                    found[name].grace = timedelta(seconds=about["grace_s"])
    return found, asked


def not_coming(analysis: Analysis, plans: dict[str, Plan], now: datetime) -> list[dict[str, Any]]:
    """The tables of runs that should be there and are not, or will not come, as entries of `late`."""
    out: dict[str, dict[str, Any]] = {}
    for at, steps in analysis.night.writers.items():
        plan = plans.get(root(steps[-1]).name) if steps else None
        if not plan or not (plan.due(now) or (plan.stopped and plan.next < now + SOON)):
            continue
        if analysis.written(at, plan.next.timestamp(), now.timestamp()):  # By hand, since.
            continue
        good = [s for s in steps if s.end and s.span["status"] == "ok" and root(s).name == plan.name]
        if not good:
            continue
        takes = median(s.end - root(s).start for s in good)
        entry = {"usual": iso(plan.next.timestamp() + takes), "sure": "known", "text": plan.why(now)}
        since = iso(max(s.start for s in analysis.night.roots.values() if s.name == plan.name and s.start))
        entry["missing"] = {"pipeline": plan.name, "due": plan.next.isoformat(), "since": since}
        if not plan.due(now):
            entry["ahead"] = True
        elif not plan.stopped:
            entry["earliest"] = iso(now.timestamp() + takes)
        out[at] = {"node": at, **entry}
    for at in (queue := [at for at, late in out.items() if "ahead" not in late]):
        for child in analysis.children.get(at, []):
            shows = analysis.graph.nodes[child]["stage"] == "output" and not analysis.night.writers.get(child)
            if shows and child not in out:
                out[child] = {**out[at], "node": child}
                queue.append(child)
    return list(out.values())


def _spell(time: timedelta) -> str:
    hours = time.total_seconds() / 3600
    if hours < 1.5:
        return f"{hours * 60:.0f} min"
    return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.0f} days"
