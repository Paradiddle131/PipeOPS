"""Compare the files that were meant to be delivered with the files that are there.

A pipeline reports what it wrote. Only the bucket or the partner's server knows what arrived, whether it holds
anything, and which files nobody reported at all. Takes listings as JSON: `gcloud storage ls -r --json`, the
answer of the storage API, `aws s3api list-objects-v2` or, for any other place, `rclone lsjson -R`.
"""

import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from .graph import ConfigError, Graph, file_name, parse_time, uri_address

MANY = 8  # A folder with more kinds of files than this nobody reported is one tile.
SLACK = timedelta(hours=1)  # Between the end of a run and the file it wrote, clocks and copies included.
UNIQUE = re.compile(r"(?<![0-9a-z])(?=[0-9a-f-]*\d)[0-9a-f-]{8,}(?![0-9a-z])|\d{3,}")


@dataclass
class File:
    uri: str
    at: datetime
    size: int


def path_of(listing: str) -> Path:
    return Path(listing if Path(listing).exists() else listing.rpartition("=")[2])


def read(listing: str) -> list[File]:
    """`listing.json` or, for a listing that does not say of which place it is, `sftp://agency=listing.json`."""
    path = path_of(listing)
    place = listing.removesuffix(str(path)).removesuffix("=")
    said = json.loads(path.read_text())
    if isinstance(said, dict):
        said = said.get("items") or said.get("Contents") or []
    return [file for entry in said if (file := _file(entry, place.rstrip("/"), path))]


def _file(entry: dict[str, Any], place: str, path: Path) -> File | None:
    entry = entry | (entry.get("metadata") or {} if entry.get("type") == "cloud_object" else {})
    name = entry.get("name") or entry.get("Key") or entry.get("Path")
    at = next((entry[k] for k in ("updated", "update_time", "LastModified", "ModTime") if entry.get(k)), None)
    if entry.get("IsDir") or not at or not name or name.endswith("/"):
        return None
    if entry.get("bucket"):
        place = f"gs://{entry['bucket']}"
    if not place:
        raise ConfigError(f"{path} does not say where these files are: give it as s3://bucket={path}")
    when = parse_time(re.sub(r"(\.\d{6})\d+", r"\1", at))
    return File(
        f"{place}/{name}",
        when if when.tzinfo else when.replace(tzinfo=UTC),
        int(entry.get("size") or entry.get("Size") or 0),
    )


def add(graph: Graph, listings: list[str]) -> None:
    """Note on every file of the graph what is really there, and add the deliveries nobody reported."""
    if not (found := [file for listing in listings for file in read(listing)]):
        return
    places = {_bucket(file.uri) for file in found}
    known = {at: n for at, n in graph.nodes.items() if "://" in at and _bucket(at) in places}
    delivered_to = {_bucket(at) for at, node in known.items() if node["stage"] == "output"}
    for place in places - {_bucket(at) for at in known}:
        print(f"pipeops: nothing on the map writes to {place} or reads from it", file=sys.stderr)
    listed = min(path_of(listing).stat().st_mtime for listing in listings)
    there, strange = defaultdict(list), defaultdict(list)
    for file in found:
        at = uri_address(file.uri)
        if home := _home(at, known):
            there[home].append(file)
        elif _bucket(at) in delivered_to:
            strange[UNIQUE.sub("*", at)].append(file)
    for at in known:
        if there[at] or graph.nodes[at]["stage"] == "output":
            graph.nodes[at] |= {"files": _told(there[at]), "listed_at": listed}
    for at, files in _in_few(strange).items():
        graph.nodes[at] = {
            "id": at, "name": file_name(at.replace("<date>", "")),
            "kind": "dataset", "stage": "output", "layer": "undeclared",
            "description": "Files that are there, though nothing reported writing them",
            "knowledge": "unknown", "columns": [], "seen_by": ["files"], "source_unknown": True,
            "files": _told(files),
        }  # fmt: skip


def _bucket(uri: str) -> str:
    return "/".join(uri.lower().split("/")[:3])


def _home(at: str, known: dict[str, Any]) -> str | None:
    """The node this file belongs to: the same address, a pattern, or the folder that was reported."""
    if at in known:
        return at
    fits = [k for k in known if ("*" in k and fnmatch(at, k)) or at.startswith(k.rstrip("/") + "/")]
    return max(fits, key=len, default=None)


def _in_few(strange: dict[str, list[File]]) -> dict[str, list[File]]:
    """Put the files of a folder together when there would be too many tiles."""
    folders = defaultdict(list)
    for at in strange:
        folders[at.rpartition("/")[0]].append(at)
    out = {}
    for folder, inside in folders.items():
        if len(inside) > MANY:
            out[folder] = [file for at in inside for file in strange[at]]
        else:
            out |= {at: strange[at] for at in inside}
    return out


def _told(files: list[File]) -> dict[str, Any]:
    if not files:
        return {"count": 0}
    last = max(files, key=lambda f: f.at)
    return {"count": len(files), "last_at": last.at.isoformat(timespec="seconds"), "last_bytes": last.size}


def verdict(node: dict[str, Any], written: str | None) -> tuple[str, str] | None:
    """What the files say against a run that reported success at `written`."""
    if not (files := node.get("files")):
        return None
    if written and node.get("listed_at", 0) < parse_time(written).timestamp():
        written = None  # The listing was made before that run ended, so it can't say anything about it.
    if not files["count"]:
        return ("unknown", "the last run went well, but no file is there now") if written else None
    if not files["last_bytes"]:
        return "failed", "the newest file is empty"
    if written and parse_time(files["last_at"]) < parse_time(written) - SLACK:
        return "failed", f"the last run went well, but the newest file is from {files['last_at']}"
    return None
