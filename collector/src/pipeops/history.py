"""Find the commit a dbt file had when dbt read it, by comparing the text in the manifest with git."""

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
                if home := GITHUB.match(_git(repo, "remote", "get-url", "origin").strip()):
                    found["url"] = f"https://github.com/{home[1]}/blob/{commit}/{path}"
                return found | ({"newer": i} if i else {})
    return None


def _same(one: str, other: str) -> bool:
    return one.split() == other.split()


def _cut_off(repo: Path) -> set[str]:
    path = repo / _git(repo, "rev-parse", "--git-path", "shallow").strip()
    return set(path.read_text().split()) if path.is_file() else set()


def _git(repo: Path, *command: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *command], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else ""
