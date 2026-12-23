"""Connect tasks that report no tables, such as a call to a loading service, to the tables they fill.

pipeops.yml names them by pattern. `{pipeline}_elt.extract[{source}.{entity}]` matches a task by its name,
with the label of a mapped task in brackets; what the braces match fills the braces in `writes` or `builds`.
"""

import re
from typing import Any

from .config import Config
from .graph import ConfigError, Graph, file_name, find
from .openlineage import Job


def shaped(task: str) -> re.Pattern[str]:
    seen: set[str] = set()

    def field(match: re.Match[str]) -> str:
        name = match[1]
        if name in seen:
            return f"(?P={name})"
        seen.add(name)
        return rf"(?P<{name}>[^.\[\]]+)"

    parts = re.split(r"(\{\w+\})", task)
    return re.compile(
        "".join(re.sub(r"\{(\w+)\}", field, p) if p[:1] == "{" else re.escape(p) for p in parts)
    )


def _filled(rule: dict[str, Any], fields: dict[str, str], tables: Graph) -> set[str]:
    try:
        if "writes" in rule:
            told, known = rule["writes"], set(tables.nodes)
            names = told if isinstance(told, list) else [told]
            return {find(name.format(**fields), known, f"job {rule['task']}") for name in names}
        tags = {t.format(**fields) for t in rule["builds"]}
    except KeyError as error:
        raise ConfigError(f"job {rule['task']}: nothing in the task's name fills {error}") from None
    return {at for at, node in tables.nodes.items() if tags <= set(node.get("tags") or [])}


def _never_started(jobs: list[Job]) -> list[Job]:
    """A task behind a failure sends no event of its own; the end of its DAG run lists it."""
    states = {"upstream_failed": "BLOCKED", "skipped": "SKIPPED"}
    return [
        Job(
            run_id=f"{dag.run_id}/{task}",
            name=f"{dag.name}.{task}",
            root=dag.root,
            integration="AIRFLOW",
            start=dag.end,
            end=dag.end,
            state=states[state],
            facets={
                "jobType": {"jobType": "TASK"},
                "airflow": {**dag.facets.get("airflowDagRun", {}), "task": {"task_id": task}},
                "parent": {"run": {"runId": dag.run_id}},
            },
        )
        for dag in jobs
        for task, state in (dag.facets.get("airflowState") or {}).get("tasksState", {}).items()
        if state in states and dag.end
    ]


def add_files(jobs: list[Job], graph: Graph) -> None:
    """A file that a task delivered is on the map even when nothing else reports it."""
    for job in jobs:
        for at in job.outputs:
            name = file_name(at.replace("<date>", ""))
            graph.nodes.setdefault(at, {"id": at, "name": name, "columns": [], "seen_by": [job.source]})


def connect(jobs: list[Job], tables: Graph, config: Config) -> list[Job]:
    """Add the tables to each job's outputs. Returns the jobs, and the ones that never started."""
    jobs = sorted(jobs + _never_started(jobs), key=lambda j: j.start)
    rules = [(shaped(rule["task"]), rule) for rule in config.jobs]
    for job in jobs:
        name = f"{job.name}[{job.label}]" if job.label else job.name
        for pattern, rule in rules:
            if match := pattern.fullmatch(name):
                job.outputs |= _filled(rule, match.groupdict(), tables)
    return jobs
