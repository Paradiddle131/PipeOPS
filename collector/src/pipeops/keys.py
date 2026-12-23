"""The names under which every reader files the same piece of work, so that their spans become one."""

import hashlib
import re

ATTEMPT = "#"
START_UP = "dbt starts up"
TASK = re.compile(r"airflow:([^/]+)/([^/]+)/(.+?)(?:\[(\d+)\])?#(\d+)")  # dag, run, task, copy, try


def airflow_run(dag: str, run: str) -> str:
    return f"airflow:{dag}/{run.replace('/', '%2F')}"


def airflow_task(run: str, task: str, copy: int | str | None, attempt: int | str | None) -> str:
    """`copy` tells the copies of a mapped task apart. Airflow gives -1 to a task that is not mapped."""
    mapped = f"[{copy}]" if copy is not None and int(copy) >= 0 else ""
    return f"{run}/{task}{mapped}" + (f"{ATTEMPT}{attempt}" if attempt else "")


def dbt(invocation: str, node: str | None = None) -> str:
    return f"dbt:{invocation}/{node}" if node else f"dbt:{invocation}"


def dbt_start(invocation: str) -> str:
    return dbt(invocation, START_UP)


def pod(name: str) -> str:
    return f"pod:{name}"


def code_name(sql: str) -> str:
    """A short name for one version of a query, the same wherever it was compiled for the same warehouse."""
    return hashlib.sha256(sql.encode()).hexdigest()[:12]


def calls_dbt(script: str) -> bool:
    return bool(re.search(r"(?:^|[^\w.-])dbt(?:-ol)?\W.*?\b(?:build|run|test|seed|snapshot)\b", script))
