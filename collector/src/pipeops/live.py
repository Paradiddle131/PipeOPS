"""Follow a platform while it runs: ask every few seconds, collect when something is new, tell the page.

The page asks for `live.json`. It is small, and says which files are new and when each source was last heard.
Any web server can hand out these files, and `--serve` does it here.
"""

import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
from argparse import Namespace
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from posixpath import normpath
from typing import IO, Any
from urllib.parse import quote, unquote, urlsplit

try:
    import fcntl
except ImportError:  # Windows.
    fcntl = None

from . import actions, airflow, dbt, deliveries, record
from . import files as saved
from .asking import Refused
from .clocks import off
from .config import Config
from .graph import ConfigError, parse_time
from .output import replace
from .past import Past
from .signin import SignIn, Unknown
from .tell import Teller

UNREAD = "Could not read what the sources wrote"
DAMAGED = "Some of what it wrote is damaged"
UNFETCHED = "The command that fetches files failed"
RESULTS = "run_results.json"
AGAIN = 60  # Seconds after which it collects without news, because things become late by themselves.
SILENT = 30  # Seconds without an answer. Less is a hiccup.
SLOW_BEAT = 90  # Airflow's scheduler reports every 5 seconds.
NOT_NEWS = {"asked_at": "", "its_clock": ""}
READERS = {"dbt": "dbt", "events": "OpenLineage", "otel": "OpenTelemetry", "pods": "Kubernetes"}
SEEN_AS = {"dbt": "dbt", "events": "openlineage", "otel": "otel", "pods": "kubernetes"}
TOOLS = {SEEN_AS[k]: name for k, name in READERS.items()} | {"airflow": "Airflow"}
HERE = ("127.0.0.1", "::1", "localhost")
MOST_ASKED = 10_000  # Bytes in a question.
REPOSITORY = re.compile(r"[\w-]+/[\w.-]+(?<!\.json)(?<!\.gz)")
MINUTE = 60  # GitHub answers only so many questions an hour, and nothing there is over in seconds.
GRACE = timedelta(minutes=2)  # A report may come this long after its run ended.

Collect = Callable[..., list[dict[str, Any]]]


_said: dict[str, str] = {}


def _complain(what: str, why: object = None) -> None:
    """Once for as long as it lasts, not at every look. Without a reason it is over."""
    if why is None:
        _said.pop(what, None)
    elif _said.get(what) != str(why):
        _said[what] = str(why)
        print(f"pipeops: {what}: {why}", file=sys.stderr)


def shelves(args: Namespace) -> list[Namespace]:
    """Where to write for whom: once, or for each level that somebody signs in with."""
    signin: SignIn | None = getattr(args, "signin", None)
    return [args.each[level] for level in sorted(signin.levels)] if signin else [args]


class AirflowSource:
    """Airflow's records, kept in a file, so that a restart goes on where it stopped."""

    def __init__(self, url: str, state: Path, days: int, of: int = 1):
        """`of` is how many Airflows there are. Each keeps its records apart."""
        host = urlsplit(url).netloc.rpartition("@")[2]
        self.name = f"Airflow at {host}" if of > 1 else "Airflow"
        own = re.sub(r"[^\w.-]", "-", f"-{host}{urlsplit(url).path}") if of > 1 else ""
        self.url, self.path, self.days = url, state / f"airflow{own}.json", days
        self.known = saved.load(self.path) or None
        self.shared: str | None = None
        self.api: airflow.Api | None = None
        self.heard = parse_time(self.known["asked_at"]) if self.known else None
        self.answered = time.monotonic()
        self.off: str | None = None  # What is wrong with its clock.
        self.stopped = False  # It answers, but its scheduler does not run.
        self.asked = False  # What was kept before a restart says nothing of the time since.

    def ask(self) -> None:
        since = datetime.now(UTC) - timedelta(days=self.days)
        try:
            try:
                beat, found, now = self._fetch(since)
            except urllib.error.HTTPError as error:
                if error.code != 401 or not self.api:
                    raise
                self.api = None  # A sign-in lasts a day.
                beat, found, now = self._fetch(since)
        except Exception as error:  # Whatever is wrong with an answer, it is no answer.
            self.api = None  # Sign in again.
            _complain(f"{self.name} does not answer", error)
            return
        _complain(f"{self.name} does not answer")
        self.stopped = bool(beat) and now - parse_time(beat) > timedelta(seconds=SLOW_BEAT)
        self.heard = (parse_time(beat) if self.stopped else now) - (by := airflow.ahead(found))
        self.answered = time.monotonic()
        self._keep(airflow.recent(found, since))
        self.off = off(by)
        self.asked = True

    def _fetch(self, since: datetime) -> tuple[str | None, dict[str, Any], datetime]:
        self.api = self.api or airflow.connect(self.url)
        beat = self.api.get("monitor/health")["scheduler"].get("latest_scheduler_heartbeat")
        return beat, airflow.fetch(self.api, since.isoformat(), self.known), self.api.now()

    def _keep(self, found: dict[str, Any]) -> None:
        if not self.known or {**found, **NOT_NEWS} != {**self.known, **NOT_NEWS}:
            replace(self.path, json.dumps(found))
        self.known = found

    @property
    def silent(self) -> bool:
        return self.stopped or time.monotonic() - self.answered > SILENT

    @property
    def problem(self) -> str | None:
        if time.monotonic() - self.answered > SILENT:
            return "Airflow does not answer"
        return "Airflow's scheduler has stopped" if self.stopped else self.shared or self.off


class GitHubSource:
    """The runs of GitHub Actions, kept in a file like Airflow's records."""

    def __init__(self, repository: str, args: Namespace):
        self.repository, self.args = repository, args
        self.path: Path = args.state / f"actions-{repository.replace('/', '-')}.json"
        self.name = "GitHub"
        self.known = saved.load(self.path) or None
        self.heard = parse_time(self.known["asked_at"]) if self.known else None
        self.problem: str | None = None

    def ask(self) -> None:
        since = datetime.now(UTC) - timedelta(days=self.args.days)
        try:
            config = Config.load(self.args.config)
            found = actions.fetch(self.repository, f"{since:%Y-%m-%d}", config, known=self.known)
        except Exception as error:  # Whatever is wrong with an answer, it is no answer.
            self.problem = "GitHub does not answer"
            _complain(self.problem, error)
            return
        _complain("GitHub does not answer")
        self.problem, self.known, self.heard = None, found, parse_time(found["asked_at"])
        replace(self.path, json.dumps(found))


class Live:
    def __init__(self, args: Namespace, collect: Collect):
        self.args, self.collect = args, collect
        self.state: Path = args.state
        self.state.mkdir(parents=True, exist_ok=True)
        self.given = {
            k: getattr(args, k) or [] for k in ("runs", "events", "otel", "pods", "datahub", "marks")
        }
        self.given["runs"] = self.given["runs"] or dbt.usual_runs(args.dbt)
        asked = [a for a in args.airflow if a.startswith("http")]
        self.airflow = [AirflowSource(url, args.state, args.days, len(asked)) for url in asked]
        self.records = [Path(a) for a in args.airflow if a not in asked]
        asked = [a for a in args.actions if REPOSITORY.fullmatch(a)]
        self.github = [GitHubSource(name, args) for name in asked]
        self.given["actions"] = [a for a in args.actions if a not in asked]
        self.latest = dbt.Latest()
        self.kept: dict[Path, tuple[int, int]] = {}
        self.keeping = threading.Lock()
        self.past = Past(args.state / "runs", args.days)
        self.files: dict[str, list[Path]] = {}
        self.read: tuple[dict[Path, tuple[int, int]], bool] | None = None
        self.collected = 0.0
        self.took = 0.0
        self.trouble: str | None = None
        self.damaged: set[Path] = set()
        self.halves: set[Path] = set()  # Results of dbt.
        self.unfetched: str | None = None
        self.quiet: dict[str, str] = {}

    def turn(self) -> None:
        self.trouble = self.unfetched
        try:
            self._look()
            _complain(UNREAD)
        except Exception as error:  # Often a file that is half written. Whatever it is, look again soon.
            self._say(UNREAD, f"{type(error).__name__}: {error}")
        self._tell()

    def _say(self, trouble: str, why: object) -> None:
        """Why can hold names that readers of the canvas may not see."""
        self.trouble = trouble
        _complain(trouble, str(why).strip()[-500:])

    def fetch(self) -> None:
        try:
            subprocess.run(
                self.args.fetch, shell=True, check=True, timeout=120, stderr=subprocess.PIPE, text=True
            )
            self.unfetched = None
            _complain(UNFETCHED)
        except subprocess.SubprocessError as error:
            self.unfetched = UNFETCHED
            self._say(self.unfetched, getattr(error, "stderr", None) or error)

    def _look(self) -> None:
        self.files = files = self._files()
        found = {path: _stamp(path) for paths in files.values() for path in paths}
        self._share()
        silent = self._silent_since()
        news = (found, silent is None)
        if news == self.read and time.monotonic() - self.collected < AGAIN:
            return
        began, now = time.monotonic(), datetime.now(UTC)
        inputs = {k: files[k] for k in (*self.given, "airflow")}
        saved.read_since(now - timedelta(days=self.args.days + 1))
        saved.damaged.clear()
        traces = self.collect(Namespace(**{**vars(self.args), **inputs, "now": now}), self.past, silent)
        self.damaged = saved.damaged.copy()
        self.read, self.collected, self.took = news, time.monotonic(), time.monotonic() - began
        self.quiet = quiet(traces, now)

    def _files(self) -> dict[str, list[Path]]:
        since = time.time() - (self.args.days + 1) * 86400
        found = {}
        for kind, patterns in self.given.items():
            paths = sorted({p for pattern in patterns for p in _matching(str(pattern))})
            if kind == "runs":
                paths = self._results(paths, since)
            elif kind == "marks":
                if lost := [p for p in patterns if not _matching(str(p))]:  # Without it, too much would show.
                    raise ConfigError(f"--marks: there is no {lost[0]}")
            elif kind != "datahub":
                paths = [p for p in paths if p.stat().st_mtime > since]
            found[kind] = paths
        found["dbt"] = [p for p in self.args.dbt.glob("*.json") if p.name != "run_results.json"]
        found["airflow"] = self.records + [s.path for s in self.airflow if s.path.exists()]
        found["actions"] += [s.path for s in self.github if s.path.exists()]
        listings = [deliveries.path_of(f) for f in self.args.files]
        single = self.args.config, self.args.github, self.args.versions, self.args.grants
        found["config"] = [p for p in (*single, *self.args.queries, *listings) if p]
        found["powerbi"] = [p for f in self.args.powerbi for p in f.rglob("*") if p.is_file()]
        return found

    def keep(self) -> None:
        """dbt writes each run over the last one, which may have built other tables. So copy them all."""
        with self.keeping:
            for path in {p for pattern in self.given["runs"] for p in _matching(str(pattern))}:
                if path.name != RESULTS or self.kept.get(path) == (stamp := _stamp(path)):
                    continue
                text = path.read_text()
                try:
                    home = self.state / "results" / json.loads(text)["metadata"]["invocation_id"]
                except json.JSONDecodeError as error:  # Half written, for now or because dbt was stopped.
                    self.halves.add(path)
                    _complain(f"Could not read {path}", error)
                    continue
                self.halves.discard(path)
                _complain(f"Could not read {path}")
                home.mkdir(parents=True, exist_ok=True)
                (new := home / "new").write_text(text)
                os.utime(new, ns=(stamp[0], stamp[0]))
                new.replace(home / RESULTS)
                self.kept[path] = stamp

    def keep_often(self) -> None:
        """Between two looks a pipeline can call dbt twice."""
        with suppress(ValueError, OSError):  # Half written, or just replaced.
            self.keep()

    def _results(self, paths: list[Path], since: float) -> list[Path]:
        self.keep()
        copies = sorted((self.state / "results").glob(f"*/{RESULTS}"))
        needed = self.latest.needed([*(p for p in paths if p.name != RESULTS), *copies], since)
        for path in set(copies) - set(needed):
            shutil.rmtree(path.parent)
        return needed

    def _share(self) -> None:
        """Runs go by the name of their pipeline, so those of two Airflows would become one."""
        seen: dict[str, str] = {}
        for source in self.airflow:
            names = {p["dag_id"] for p in (source.known or {}).get("pipelines", [])}
            both = sorted(names & seen.keys())
            source.shared = (
                f"Has a pipeline {both[0]}, as {seen[both[0]]} does: they are mixed up" if both else None
            )
            seen |= dict.fromkeys(names - seen.keys(), source.name)

    def _silent_since(self) -> datetime | None:
        silent = (s.heard for s in self.airflow if s.heard and (s.silent or not s.asked))
        return min(silent, default=None)

    def _tell(self) -> None:
        clocks = self.past.clocks
        sources = [
            {
                "name": s.name,
                "heard": s.heard and s.heard.isoformat(),
                "problem": s.problem or (clocks.problem("airflow") if s in self.airflow else None),
            }
            for s in (*self.airflow, *self.github)
        ]
        for kind, name in READERS.items():
            paths = self.files.get("runs" if kind == "dbt" else kind, [])
            if paths:
                problem = self.quiet.get(SEEN_AS[kind])
                if kind in ("dbt", "events"):  # Of the others, Airflow knows how each task ended.
                    known = {*paths, *self.files["dbt"]} if kind == "dbt" else {*paths}
                    lost = self.damaged & known or (kind == "dbt" and self.halves)
                    problem = DAMAGED if lost else problem
                problem = problem or clocks.problem(SEEN_AS[kind])
                heard = datetime.fromtimestamp(max(_stamp(p)[0] for p in paths) / 1e9, UTC)
                sources.append({"name": name, "heard": heard.isoformat(), "problem": problem})
        teller: Teller | None = self.args.teller
        own = {"name": "PipeOPS", "problem": self.trouble}
        if teller:
            teller.hear([*sources, own], datetime.now(UTC))
        for trouble in filter(None, (self.trouble, teller and teller.trouble)):
            sources.append({"name": "PipeOPS", "problem": trouble})
        sources = [{k: v for k, v in s.items() if v is not None} for s in sources]
        now = datetime.now(UTC)
        told = {
            "at": now.isoformat(), "until": (self._silent_since() or now).isoformat(),
            "every": round(self.pause + self.took, 1), "sources": sources,
        }  # fmt: skip
        for shelf in shelves(self.args):
            folder: Path = shelf.out.with_suffix("")
            versions = {p.stem: _version(p) for p in folder.glob("*.json") if p.name != "live.json"}
            if shelf.out.exists():
                versions["graph"] = _version(shelf.out)
            replace(folder / "live.json", json.dumps({**told, "files": versions}))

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
    return {tool: "Said nothing about the latest runs" for tool, n in missing.items() if n > 1}


def follow(args: Namespace, collect: Collect) -> int:
    if args.serve and not (args.page / "index.html").exists():
        raise ConfigError(f"no canvas in {args.page}. Build it in web/: npm ci && npm run build")
    held = hold(args.out)
    live = Live(args, collect)
    if args.serve:
        host, _, port = args.serve.rpartition(":")
        try:
            server = ThreadingHTTPServer((host or "127.0.0.1", int(port)), _handler(args))
        except OSError as error:
            raise ConfigError(f"cannot serve at {args.serve}: {error.strerror}") from None
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"http://{host or 'localhost'}:{port}")
    # Each asks at its own pace: one that hangs does not hold up the others, nor the first map.
    tell = [lambda: args.teller.send(datetime.now(UTC))] if args.teller else []
    often = [s.ask for s in live.airflow] + [live.fetch] * bool(args.fetch) + tell
    paces = [(ask, args.every) for ask in often]
    paces += [(s.ask, max(args.every, MINUTE)) for s in live.github]
    paces.append((live.keep_often, 1))
    for pace in paces:
        threading.Thread(target=_again, args=pace, daemon=True).start()
    try:
        while True:
            live.turn()
            time.sleep(live.pause)
    except KeyboardInterrupt:
        held.close()
        return 0


def hold(out: Path) -> IO[str]:
    """Two that write the same files would show each other's map, also to readers who may see less of it.

    What this returns has to be kept: the file is let go when nobody has it open.
    """
    folder = out.with_suffix("")
    folder.mkdir(parents=True, exist_ok=True)
    held = (folder / ".held").open("w")
    if fcntl:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ConfigError(
                f"another pipeops writes {out}. Give this one its own --out and --state"
            ) from None
    return held


def _again(ask: Callable[[], None], every: float) -> None:
    while True:
        ask()
        time.sleep(every)


def _handler(args: Namespace) -> type[SimpleHTTPRequestHandler]:
    signin: SignIn | None = getattr(args, "signin", None)
    opened: set[tuple[str, ...]] = set()
    has = {k: k for k in ("columns", "values", "changes", "access")} | {"runs": "traces"}

    class Handler(SimpleHTTPRequestHandler):
        """The page, and in `graphs/` what was collected."""

        path = "/"  # Until a request is read, as one that can't be read is answered too.

        def __init__(self, *rest: Any):
            super().__init__(*rest, directory=str(args.page))

        def parse_request(self) -> bool:
            """Whatever is asked for and however, first comes who asks. `own` are the files for them."""
            if not super().parse_request():
                return False
            self.own, self.reader = args, None
            if signin:
                try:
                    self.reader = signin.reader(self.headers)
                except Unknown as error:
                    self.close_connection = True  # What else they sent is not read.
                    self._refuse(error)
                    return False
                self.own = args.each[self.reader.audience]
            return True

        def _refuse(self, error: Unknown) -> None:
            body = signin.refusal(error) if signin else b""
            self.send_response(error.status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def end_headers(self) -> None:
            """A page that the browser kept opens without asking who is there, and may be an old one."""
            if not self.wanted.startswith("/assets/"):
                self.send_header("Cache-Control", "private, no-store" if signin else "no-cache")
            super().end_headers()

        @property
        def wanted(self) -> str:
            """However it is spelled, such as `/./graphs`. A page can have graphs of its own built in."""
            return "/" + normpath(unquote(urlsplit(self.path).path)).lstrip("/")

        def translate_path(self, _: str) -> str:
            path = self.wanted
            if path.split("/")[1].casefold() != "graphs":
                return super().translate_path(self.path)
            out: Path = self.own.out
            wanted = (out.parent / path.removeprefix("/graphs/")).resolve()
            mine = wanted == out.resolve() or wanted.is_relative_to(out.with_suffix("").resolve())
            return str(wanted) if mine else ""

        def _record(self) -> None:
            """Who was shown a graph, once a day."""
            if not self.reader:
                return
            today = (datetime.now(UTC).date().isoformat(), self.reader.name, self.reader.audience)
            if today not in opened:
                opened.add(today)
                about = {"audience": self.reader.audience, "file": str(self.own.out)}
                record.add(args.log, "open", platform=args.platform, **about, reader=self.reader.name)

        def do_GET(self) -> None:
            path = self.wanted
            if path == "/graphs/index.json":
                folder = self.own.out.with_suffix("")
                there = {k: True for k, name in has.items() if (folder / f"{name}.json").exists()}
                there |= {"values": True, "ask": True} if args.asking else {}
                about = {"id": args.out.stem, "name": args.platform, "live": True, **there}
                if self.reader and signin:
                    about |= {"reader": self.reader.name, "sign_out": signin.sign_out}
                return self._send(json.dumps([about]).encode())
            if not path.startswith("/graphs/"):
                return super().do_GET()
            try:
                body = Path(self.translate_path(self.path)).read_bytes()
            except OSError:
                return self.send_error(404)
            if path == f"/graphs/{args.out.name}":
                self._record()
            self._send(body)

        def do_POST(self) -> None:
            """A question about a number."""
            if not args.asking or urlsplit(self.path).path != f"/graphs/{quote(args.out.stem)}/ask":
                return self.send_error(404)
            if not self._from_this_page():
                return self._send(
                    b'{"error":"Open the canvas at the address that pipeops live printed"}', 403
                )
            try:
                question = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), MOST_ASKED)))
                reader = self.reader and self.reader.name
                answer, status = self.own.asking.answer(dict(question), reader), 200
            except Refused as error:
                answer, status = {"error": str(error)}, 409
            except Exception as error:  # What went wrong can quote data.
                print(f"pipeops: {type(error).__name__}: {error}", file=sys.stderr)
                answer, status = {"error": "That did not work"}, 500
            self._send(json.dumps(answer).encode(), status)

        def _from_this_page(self) -> bool:
            """Another site someone has open can send questions too, also under a name that leads here."""
            asked, host = self.headers.get("Origin"), self.headers.get("Host", "")
            name = urlsplit(f"//{host}").hostname
            local = self.server.server_address[0] in HERE
            return (
                self.headers.get_content_type() == "application/json"
                and (asked is None or urlsplit(asked).netloc == host)
                and (not local or name in HERE)
            )

        def list_directory(self, _: Any) -> None:
            self.send_error(404)

        def _send(self, body: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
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
