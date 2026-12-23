"""Read Kubernetes' account of the pods Airflow's tasks started: waiting, pulling an image, running, dying.

Takes what kubectl prints, in one file or several: `kubectl get pods -A -l dag_id -w -o json` and
`kubectl get events -A -w -o json`. Watch them, because Kubernetes forgets a deleted pod at once and an event
after an hour.
"""

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import keys
from .files import documents
from .graph import parse_time

Span = dict[str, Any]
LABEL_LENGTH = 63


def collect(files: list[Path], known: dict[str, Span]) -> dict[str, Span]:
    """`known` holds the tasks that ran, by key. A label has a shortened form of a run's name."""
    tasks = {}
    for key in known:
        if found := keys.TASK.fullmatch(key):
            dag, run, task, copy, attempt = found.groups()
            tasks[_label(dag), _label(run.replace("%2F", "/")), _label(task), copy or "-1", attempt] = key
    pods, events = {}, defaultdict(dict)
    for item in _items(files):
        if item.get("kind") == "Pod" and item.get("status"):
            if not _ended(pods.get(item["metadata"]["name"])) or _ended(item):
                pods[item["metadata"]["name"]] = item
        elif item.get("kind") == "Event" and item["involvedObject"]["kind"] == "Pod":
            events[item["involvedObject"]["name"]].setdefault(item["reason"], item)
    spans: dict[str, Span] = {}
    for name, pod in pods.items():
        labels = pod["metadata"].get("labels", {})
        about = (*(labels.get(k) for k in ("dag_id", "run_id", "task_id")), labels.get("map_index", "-1"))
        if task := tasks.get((*about, labels.get("try_number"))):
            spans |= _pod(pod, events[name], task) | _wrap_up(keys.pod(name), pod, known[task])
    return spans


def _items(files: list[Path]) -> Iterator[dict[str, Any]]:
    for document in documents(files):
        item = document.get("object", document)
        yield from item.get("items", [item])


def _label(value: str) -> str:
    """How Airflow makes a label out of a name."""
    safe = re.sub(r"^[^a-z0-9A-Z]*|[^a-zA-Z0-9_\-\.]|[^a-z0-9A-Z]*$", "", value)
    if safe == value and len(safe) <= LABEL_LENGTH:
        return safe
    digest = hashlib.md5(value.encode(), usedforsecurity=False).hexdigest()[:9]
    return f"{safe[: LABEL_LENGTH - len(digest) - 1]}-{digest}"


def _container(pod: dict[str, Any]) -> dict[str, Any]:
    """The one that does the work. Others, such as the one that returns its result, only assist."""
    found = pod["status"].get("containerStatuses") or []
    return next((c for c in found if c["name"] == "base"), found[0] if found else {})


def _ended(pod: dict[str, Any] | None) -> bool:
    return bool(pod and _container(pod).get("state", {}).get("terminated"))


def _pod(pod: dict[str, Any], events: dict[str, dict[str, Any]], task: str) -> dict[str, Span]:
    about, state = pod["metadata"], _container(pod).get("state", {})
    key, created = keys.pod(about["name"]), about["creationTimestamp"]
    ended, deleted = state.get("terminated") or {}, about.get("deletionTimestamp")
    code = ended.get("exitCode")
    status = {None: "running", 0: "ok"}.get(code, "failed")
    reason = None
    if code:
        reason = f"{ended.get('reason', 'Error')}, exit code {code}"
    elif code is None and (deleted or pod["status"].get("phase") == "Failed"):
        status, reason = "failed", pod["status"].get("reason") or "Deleted before it was done"
    if status == "failed" and (told := pod["status"].get("message")):
        reason = f"{reason}: {told}"
    base = {"tool": "kubernetes", "seen_by": ["kubernetes"], "pod": about["name"]}
    spans = {key: base | {
        "key": key, "parent": task, "name": "pod", "kind": "pod", "status": status, "status_reason": reason,
        "start": created, "end": ended.get("finishedAt") or (deleted if status == "failed" else None),
        "attributes": {
            "k8s.pod.name": about["name"], "k8s.namespace.name": about["namespace"],
            "k8s.node.name": pod["spec"].get("nodeName"),
            "container.image.name": pod["spec"]["containers"][0]["image"],
        },
    }}  # fmt: skip

    def wait(name: str, start: str | None, end: str | None, reason: str | None = None) -> None:
        if start and (end or reason):
            at = f"{key}/{name}"
            spans[at] = base | {
                "key": at, "parent": key, "name": name, "kind": "wait", "start": start, "end": end,
                "status": "ok" if end else "failed", "status_reason": reason,
            }  # fmt: skip

    conditions = {c["type"]: c for c in pod["status"].get("conditions", []) if c["status"] == "True"}
    placed = conditions.get("PodScheduled", {}).get("lastTransitionTime")
    pulling, pulled = (_when(events.get(reason)) for reason in ("Pulling", "Pulled"))
    begun = ended.get("startedAt") or state.get("running", {}).get("startedAt")
    wait("find a node", created, placed, events.get("FailedScheduling", {}).get("message"))
    wait("pull image", pulling, pulled, events.get("Failed", {}).get("message"))
    wait("start container", (pulled if pulling else None) or placed, begun)
    spans[key]["attributes"] = {k: v for k, v in spans[key]["attributes"].items() if v}
    return spans


def _wrap_up(key: str, pod: dict[str, Any], task: Span) -> dict[str, Span]:
    """Airflow asks every few seconds how a pod is doing, so its task ends well after the pod's work."""
    begun, end = _container(pod).get("state", {}).get("terminated", {}).get("finishedAt"), task.get("end")
    if not begun or not end or (parse_time(end) - parse_time(begun)).total_seconds() < 1:
        return {}  # Kubernetes counts in whole seconds.
    at = f"{key}/wrap up"
    return {at: {
        "key": at, "parent": task["key"], "name": "wrap up the pod", "kind": "wait", "tool": "airflow",
        "status": "ok", "start": begun, "end": end, "seen_by": ["kubernetes"],
    }}  # fmt: skip


def _when(event: dict[str, Any] | None) -> str | None:
    return event and (event.get("eventTime") or event.get("lastTimestamp") or event.get("firstTimestamp"))
