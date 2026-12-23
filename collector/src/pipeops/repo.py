"""Read a git clone: which changes landed, and what the dbt project said in any version."""

import subprocess
from functools import cache
from pathlib import Path

import yaml

PROJECT = "dbt_project.yml"
FAST = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # Ten times as fast, where it was built.


class Repo:
    def __init__(self, path: Path):
        self.path = path
        if not self.git("rev-parse", "--git-dir"):
            raise FileNotFoundError(f"{path} is not a git clone")
        self.read = cache(self._read)
        self.files = cache(self._files)
        self.project = cache(self._project)

    def git(self, *command: str) -> str:
        """What git answers, or nothing when it can't."""
        done = subprocess.run(["git", "-C", str(self.path), *command], capture_output=True)
        return done.stdout.decode(errors="replace") if done.returncode == 0 else ""

    def commit(self, name: str) -> str | None:
        return self.git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}").strip() or None

    def landed(self, branch: str, most: int) -> list[dict[str, str]]:
        """What was put on the branch, one entry for a whole merge, newest first."""
        log = self.git(
            "log", "--first-parent", f"-{most}", "--format=%H%x1f%P%x1f%cI%x1f%s%x1f%b%x1e", branch
        )
        fields = ("commit", "parents", "at", "subject", "body")
        return [dict(zip(fields, e.strip("\n").split("\x1f"), strict=True)) for e in log.split("\x1e")[:-1]]

    def changed(self, old: str, new: str) -> list[str]:
        """The files that differ. A moved file counts twice, under its old and its new name."""
        return self.git("diff", "--name-only", "--no-renames", "-z", old, new).split("\0")[:-1]

    def _files(self, commit: str) -> dict[str, str]:
        """Every file and the id of its contents."""
        lines = self.git("ls-tree", "-r", "-z", commit).split("\0")[:-1]
        return {path: about.split()[2] for about, path in (line.split("\t", 1) for line in lines)}

    def _read(self, blob: str) -> str:
        return self.git("cat-file", "blob", blob)

    def text(self, commit: str, path: str) -> str | None:
        blob = self.files(commit).get(path)
        return self.read(blob) if blob else None

    def _project(self, commit: str, name: str) -> str | None:
        """The folder of the dbt project with this name, ending in a slash unless it is the whole clone."""
        for path in sorted(self.files(commit), key=len):
            if (
                path.rpartition("/")[2] == PROJECT
                and (load(self.text(commit, path)) or {}).get("name") == name
            ):
                return path.removesuffix(PROJECT)
        return None

    def version(self, commit: str, folder: str) -> str:
        """The same for every commit in which this folder is the same."""
        return self.git("rev-parse", f"{commit}:{folder.rstrip('/')}").strip()


@cache
def load(text: str | None) -> dict:
    """Most files are the same in many versions, so what this returns is shared: do not change it."""
    try:
        found = yaml.load(text or "", Loader=FAST)
    except yaml.YAMLError:
        return {}
    return found if isinstance(found, dict) else {}
