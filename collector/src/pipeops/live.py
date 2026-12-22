"""Follow a platform while it runs: ask every few seconds, collect when something is new, tell the page.

The page asks for `live.json`. It is small, and says which files are new and when each source was last heard.
Any web server can hand out these files, and `--serve` does it here.
"""

import glob
import gzip
import hashlib
import json
import subprocess
import sys
import threading
import time
from argparse import Namespace
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import airflow, dbt
from .graph import parse_time
from .output import replace
from .past import Past

AGAIN = 60  # Seconds after which it collects without news, because things become late by themselves.
MISSED = 3  # So many questions without an answer are a silence and not a hiccup.
SLOW_BEAT = 90  # Airflow's scheduler reports every 5 seconds.
READERS = {"dbt": "dbt", "events": "OpenLineage", "otel": "OpenTelemetry", "pods": "Kubernetes"}
SEEN_AS = {"dbt": "dbt", "events": "openlineage", "otel": "otel", "pods": "kubernetes"}
GRACE = timedelta(minutes=2)  # A report may come this long after its run ended.

Collect = Callable[..., list[dict[str, Any]]]


class AirflowSource:
    """Airflow's records, kept in a file, so that a restart goes on where it stopped."""

    def __init__(self, url: str, state: Path, days: int):
        self.url, self.path, self.days = url, state / "airflow.json", days
        self.known = json.loads(self.path.read_text()) if self.path.exists() else None
        self.api: airflow.Api | None = None
        self.heard: datetime | None = None
        self.misses, self.problem = 0, None

    def ask(self) -> None:
        since = datetime.now(UTC) - timedelta(days=self.days)
        try:
            self.api = self.api or airflow.Api(self.url)
            beat = self.api.get("monitor/health")["scheduler"].get("latest_scheduler_heartbeat")
            found = airflow.fetch(self.api, since.isoformat(), self.known)
        except (OSError, ValueError, KeyError) as error:  # A broken answer is no answer.
            self.api = None  # Sign in again.
            self.misses += 1
            self.problem = "Airflow does not answer"
            print(f"pipeops: {self.problem}: {error}", file=sys.stderr)
            return
        self.misses, self.problem, self.heard = 0, None, self.api.now()
        if beat and self.heard - parse_time(beat) > timedelta(seconds=SLOW_BEAT):
            self.misses, self.problem = MISSED, "Airflow's scheduler has stopped"
            self.heard = parse_time(beat)
        self._keep(airflow.recent(found, since))

    def _keep(self, found: dict[str, Any]) -> None:
        if not self.known or {**found, "asked_at": ""} != {**self.known, "asked_at": ""}:
            replace(self.path, json.dumps(found))
        self.known = found

    @property
    def silent(self) -> bool:
        return self.misses >= MISSED


class Live:
    def __init__(self, args: Namespace, collect: Collect):
        self.args, self.collect = args, collect
        self.state: Path = args.state
        self.state.mkdir(parents=True, exist_ok=True)
        self.folder: Path = args.out.with_suffix("")
        self.given = {k: getattr(args, k) or [] for k in ("runs", "events", "otel", "pods", "datahub")}
        self.given["runs"] = self.given["runs"] or [f"{args.dbt}/run_results.json"]
        asked = [a for a in args.airflow if a.startswith("http")]
        self.airflow = [AirflowSource(url, args.state, args.days) for url in asked]
        self.records = [Path(a) for a in args.airflow if a not in asked]
        self.latest = dbt.Latest()
        self.past = Past(args.state / "runs", args.days)
        self.files: dict[str, list[Path]] = {}
        self.read: tuple[dict[Path, tuple[int, int]], bool] | None = None
        self.collected = 0.0
        self.took = 0.0
        self.trouble: str | None = None
        self.quiet: dict[str, str] = {}

    def turn(self) -> None:
        self.trouble = None
        for source in self.airflow:
            source.ask()
        try:
            if self.args.fetch:
                subprocess.run(
                    self.args.fetch, shell=True, check=True, timeout=120, stderr=subprocess.PIPE, text=True
                )
        except subprocess.SubprocessError as error:
            self._say("The command that fetches files failed", getattr(error, "stderr", None) or error)
        try:
            self._look()
        except Exception as error:  # Often a file that is half written. Whatever it is, look again soon.
            self._say("Could not read what the sources wrote", f"{type(error).__name__}: {error}")
        self._tell()

    def _say(self, trouble: str, why: object) -> None:
        """Why can hold names that readers of the canvas may not see."""
        self.trouble = trouble
        print(f"pipeops: {trouble}: {str(why).strip()[-500:]}", file=sys.stderr)

    def _look(self) -> None:
        self.files = files = self._files()
        found = {path: _stamp(path) for paths in files.values() for path in paths}
        silent = self._silent_since()
        news = (found, silent is None)
        if news == self.read and time.monotonic() - self.collected < AGAIN:
            return
        began, now = time.monotonic(), datetime.now(UTC)
        inputs = {k: files[k] for k in (*self.given, "airflow")}
        traces = self.collect(Namespace(**{**vars(self.args), **inputs, "now": now}), self.past, silent)
        self.read, self.collected, self.took = news, time.monotonic(), time.monotonic() - began
        self.quiet = quiet(traces, now)

    def _files(self) -> dict[str, list[Path]]:
        since = time.time() - (self.args.days + 1) * 86400
        found = {}
        for kind, patterns in self.given.items():
            paths = sorted({p for pattern in patterns for p in _matching(str(pattern))})
            if kind == "runs":
                paths = self.latest.needed(paths, since)
            elif kind != "datahub":
                paths = [p for p in paths if p.stat().st_mtime > since]
            found[kind] = paths
        found["dbt"] = [p for p in self.args.dbt.glob("*.json") if p.name != "run_results.json"]
        found["airflow"] = self.records + [s.path for s in self.airflow if s.path.exists()]
        listings = [Path(f if Path(f).exists() else f.rpartition("=")[2]) for f in self.args.files]
        found["config"] = [p for p in [self.args.config, *self.args.queries, *listings] if p]
        found["powerbi"] = [p for f in self.args.powerbi for p in f.rglob("*") if p.is_file()]
        return found

    def _silent_since(self) -> datetime | None:
        return min((s.heard for s in self.airflow if s.silent and s.heard), default=None)

    def _tell(self) -> None:
        sources = [
            {
                "name": "Airflow",
                "heard": s.heard and s.heard.isoformat(),
                "problem": s.problem if s.silent else None,
            }
            for s in self.airflow
        ]
        for kind, name in READERS.items():
            paths = self.files.get("runs" if kind == "dbt" else kind, [])
            if paths:
                heard = datetime.fromtimestamp(max(_stamp(p)[0] for p in paths) / 1e9, UTC)
                sources.append(
                    {"name": name, "heard": heard.isoformat(), "problem": self.quiet.get(SEEN_AS[kind])}
                )
        if self.trouble:
            sources.append({"name": "PipeOPS", "problem": self.trouble})
        sources = [{k: v for k, v in s.items() if v is not None} for s in sources]
        versions = {p.stem: _version(p) for p in self.folder.glob("*.json") if p.name != "live.json"}
        if self.args.out.exists():
            versions["graph"] = _version(self.args.out)
        self.folder.mkdir(parents=True, exist_ok=True)
        now = datetime.now(UTC)
        told = {
            "at": now.isoformat(), "until": (self._silent_since() or now).isoformat(),
            "every": round(self.pause + self.took, 1), "files": versions, "sources": sources,
        }  # fmt: skip
        replace(self.folder / "live.json", json.dumps(told))

    @property
    def pause(self) -> float:
        """Never more than half of the time goes to collecting."""
        return max(self.args.every, self.took)


def quiet(traces: list[dict[str, Any]], now: datetime) -> dict[str, str]:
    """Tools that reported on the earlier runs of a pipeline, and not on two or more later ones."""
    heard: dict[str, datetime] = {}
    knows: dict[str, set[str]] = {}
    ended = []
    for trace in traces:
        about = trace["summary"]
        if about["status"] != "ok":  # One that failed may have ended before it came to a tool.
            continue
        end = parse_time(about["end"])
        ended.append((about["name"], end))
        for tool in {t for s in trace["spans"] for t in s["seen_by"]}:
            heard[tool] = max(heard.get(tool, end), end)
            knows.setdefault(tool, set()).add(about["name"])
    missing = {
        tool: sum(name in knows[tool] and last < end < now - GRACE for name, end in ended)
        for tool, last in heard.items()
    }
    return {tool: f"Said nothing about the last {n} runs" for tool, n in missing.items() if n > 1}


def follow(args: Namespace, collect: Collect) -> int:
    live = Live(args, collect)
    if args.serve:
        host, _, port = args.serve.rpartition(":")
        server = ThreadingHTTPServer((host or "127.0.0.1", int(port)), _handler(args))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"http://{host or 'localhost'}:{port}")
    try:
        while True:
            live.turn()
            time.sleep(live.pause)
    except KeyboardInterrupt:
        return 0


def _handler(args: Namespace) -> type[SimpleHTTPRequestHandler]:
    folder: Path = args.out.with_suffix("")
    has = {"runs": "traces", "columns": "columns", "values": "values", "changes": "changes"}

    class Handler(SimpleHTTPRequestHandler):
        """The page, and in `graphs/` what was collected."""

        def __init__(self, *rest: Any):
            super().__init__(*rest, directory=str(args.page))

        def translate_path(self, path: str) -> str:
            path = unquote(urlsplit(path).path)
            if not path.startswith("/graphs/"):
                return super().translate_path(path)
            wanted = (args.out.parent / path.removeprefix("/graphs/")).resolve()
            mine = wanted == args.out.resolve() or wanted.is_relative_to(folder.resolve())
            return str(wanted) if mine else ""

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/graphs/index.json":
                there = {k: True for k, name in has.items() if (folder / f"{name}.json").exists()}
                about = {"id": args.out.stem, "name": args.platform, "live": True, **there}
                return self._send(json.dumps([about]).encode())
            if not path.startswith("/graphs/"):
                return super().do_GET()
            try:
                self._send(Path(self.translate_path(self.path)).read_bytes())
            except OSError:
                self.send_error(404)

        def _send(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-cache")
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                body = gzip.compress(body, 1)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: Any) -> None:
            pass

    return Handler


def _matching(pattern: str) -> list[Path]:
    if Path(pattern).is_dir():
        pattern = f"{pattern}/*.json"
    return [Path(p) for p in glob.glob(pattern, recursive=True)]


def _stamp(path: Path) -> tuple[int, int]:
    try:
        about = path.stat()
    except FileNotFoundError:
        return 0, 0
    return about.st_mtime_ns, about.st_size


def _version(path: Path) -> str:
    """Changes with what a file says, and not with when it was written."""
    text = path.read_bytes()
    start = text.find(b'"generated_at"')
    text = text[:start] + text[text.find(b",", start) :] if start >= 0 else text
    return hashlib.sha256(text).hexdigest()[:12]
