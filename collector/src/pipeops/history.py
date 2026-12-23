"""Find the commit a dbt file had when dbt read it, by comparing the text in the manifest with git."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

GITHUB = re.compile(r"(?:https://(?:[^@/]+@)?|git@|ssh://git@)github\.com[:/](.+?)(?:\.git)?/?$")
COMMITS = 100


def version(repo: Path, file: str, code: str) -> dict[str, Any] | None:
    """The newest commit in which the file says exactly this, or None when git never saw it like that."""
    for path in _git(repo, "ls-files", "--", file, f"*/{file}").splitlines():
        log = _git(repo, "log", f"-{COMMITS}", "--format=%H%x1f%cI%x1f%s", "--", path).splitlines()
        for i, line in enumerate(log):
            commit, at, subject = line.split("\x1f")
            if _same(_git(repo, "show", f"{commit}:{path}"), code):
                found = {"file": path, "commit": commit}
                if commit not in _cut_off(repo):  # Where a shallow clone ends, git credits the wrong commit.
                    found |= {"at": at, "subject": subject}
                if home := _home(repo):
                    found["url"] = f"{home}/blob/{commit}/{path}"
                return found | ({"newer": i} if i else {})
    return None


def links(repo: Path, manifest: Path) -> dict[str, str]:
    """Where GitHub shows the SQL of each dbt table, as dbt read it. Most files still say what they said."""
    if not (home := _home(repo)):
        return {}
    newest: dict[str, str] = {}
    for entry in _git(repo, "log", "--name-only", "--format=%x1e%H").split("\x1e")[1:]:
        commit, *paths = entry.split("\n")
        for path in filter(None, paths):
            newest.setdefault(path, commit)
    ends: dict[str, list[str]] = {}
    for path in _git(repo, "ls-files").splitlines():
        ends.setdefault(path.rpartition("/")[2], []).append(path)
    found = {}
    for key, item in json.loads(manifest.read_text())["nodes"].items():
        file, code = item["original_file_path"], item.get("raw_code")
        if item["resource_type"] not in ("model", "snapshot") or not code:
            continue
        for path in ends.get(file.rpartition("/")[2], []):
            if path != file and not path.endswith(f"/{file}"):
                continue
            commit = newest.get(path)
            text = " ".join(_git(repo, "show", f"{commit}:{path}").split()) if commit else ""
            if " ".join(code.split()) in text:  # A file can hold more than one snapshot.
                found[key] = f"{home}/blob/{commit}/{path}"
                break
        else:
            if (older := version(repo, file, code)) and "url" in older:
                found[key] = older["url"]
    return found


def _home(repo: Path) -> str | None:
    at = GITHUB.match(_git(repo, "remote", "get-url", "origin").strip())
    return at and f"https://github.com/{at[1]}"


def _same(one: str, other: str) -> bool:
    return one.split() == other.split()


def _cut_off(repo: Path) -> set[str]:
    path = repo / _git(repo, "rev-parse", "--git-path", "shallow").strip()
    return set(path.read_text().split()) if path.is_file() else set()


def _git(repo: Path, *command: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *command], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else ""
