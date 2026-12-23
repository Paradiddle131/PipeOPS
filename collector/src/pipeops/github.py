"""Save what GitHub knows about a repository: pull requests and the checks that ran on them.

`pipeops github <owner>/<name>` saves it to a file, and `collect --github` reads that file. No names, email
addresses or descriptions of people's work are kept, only titles.
"""

import json
import os
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlencode

API = "https://api.github.com"
PAGE = 100
GOOD = ("success", "neutral", "skipped")


def fetch(repository: str, most: int) -> dict[str, Any]:
    pulls = []
    for state in ("open", "closed"):  # An old one that is still open must not fall off the end.
        asked = {"state": state, "sort": "updated", "direction": "desc"}
        pulls += [_pull(p) for p in every(f"/repos/{repository}/pulls", asked, most=most)]
    pulls = [p for p in pulls if p["state"] == "open" or p.get("merged_at")]
    for pull in pulls:
        found = get(f"/repos/{repository}/commits/{pull['head']}/check-runs", {"per_page": PAGE})
        if checks := _checks(found.get("check_runs", [])):
            pull["checks"] = checks
    return {"repository": repository, "url": f"https://github.com/{repository}", "pulls": pulls}


def _pull(pull: dict[str, Any]) -> dict[str, Any]:
    kept = {k: pull.get(k) for k in ("number", "title", "state", "created_at", "updated_at", "merged_at")}
    kept |= {"url": pull["html_url"], "draft": pull.get("draft"), "commit": pull.get("merge_commit_sha")}
    kept |= {"head": pull["head"]["sha"], "base": pull["base"]["sha"], "into": pull["base"]["ref"]}
    return {k: v for k, v in kept.items() if v not in (None, False)}


def _checks(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The last run of every check. None when nothing was checked."""
    last = {r["name"]: r for r in sorted(runs, key=lambda r: r.get("started_at") or "")}
    ran = [r for r in last.values() if r.get("conclusion") != "skipped"]
    if not ran:
        return None
    failed = [r for r in ran if r["status"] == "completed" and r["conclusion"] not in GOOD]
    waiting = [r for r in ran if r["status"] != "completed"]
    state = "failed" if failed else "running" if waiting else "ok"
    first = (failed or waiting or ran)[0]
    return {"state": state, "ran": len(ran), "failed": [r["name"] for r in failed], "url": first["html_url"]}


def every(
    path: str, asked: dict[str, Any], key: str | None = None, most: int = 1_000_000
) -> list[dict[str, Any]]:
    """All pages of a list. GitHub puts some lists under a `key`."""
    found: list[dict[str, Any]] = []
    while len(found) < most:
        page = get(path, {**asked, "per_page": PAGE, "page": len(found) // PAGE + 1})
        page = page[key] if key else page
        found += page
        if len(page) < PAGE:
            break
    return found[:most]


def get(path: str, asked: dict[str, Any] | None = None) -> Any:
    try:
        return json.loads(_ask(path, asked))
    except urllib.error.HTTPError as error:
        hint = "; set GITHUB_TOKEN" if error.code in (401, 403, 404, 429) else ""
        raise FileNotFoundError(f"GitHub answers {error.code} to {path}{hint}") from None


def text(path: str) -> str:
    """A log. Empty when GitHub no longer has it, which is after 90 days unless told otherwise."""
    try:
        return _ask(path).decode(errors="replace")
    except urllib.error.HTTPError as error:
        if error.code in (404, 410):
            return ""
        raise FileNotFoundError(f"GitHub answers {error.code} to {path}") from None


def _ask(path: str, asked: dict[str, Any] | None = None) -> bytes:
    request = urllib.request.Request(f"{API}{path}?{urlencode(asked or {})}")
    request.add_header("Accept", "application/vnd.github+json")
    if token := os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
        # Logs are kept elsewhere, and the token must not follow there.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as answer:
        return answer.read()
