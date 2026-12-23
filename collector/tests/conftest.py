import shutil
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pipeops import cli, live
from pipeops.cli import build
from pipeops.config import Config
from pipeops.graph import Graph

EXAMPLE = Path(__file__).parents[2] / "examples" / "corner_shop"
NOW = datetime.fromisoformat("2026-12-22T15:45:26+00:00")


@pytest.fixture(autouse=True)
def log_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("PIPEOPS_LOG", str(tmp_path / "pipeops.log.jsonl"))


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass


@pytest.fixture
def serve():
    """Start a server on this machine for the rest of the test. Returns its address."""
    servers = []

    def start(handler) -> str:
        servers.append(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        threading.Thread(target=servers[-1].serve_forever, args=(0.01,), daemon=True).start()
        return f"http://127.0.0.1:{servers[-1].server_port}"

    yield start
    for server in servers:
        server.shutdown()


@pytest.fixture
def shop() -> Graph:
    """The example platform, built fresh for each test."""
    return build(
        EXAMPLE / "dbt",
        [EXAMPLE / "dbt" / "run_results.json"],
        [EXAMPLE / "openlineage.ndjson.gz"],
        Config.load(EXAMPLE / "pipeops.yml"),
        NOW,
    )[0]


@pytest.fixture
def follow(tmp_path, monkeypatch):
    """The example platform with room for more events, collected on every turn."""
    shutil.copytree(EXAMPLE / "dbt", tmp_path / "dbt")

    def start(*more):
        given = {}
        monkeypatch.setattr(
            live, "follow", lambda args, collect: given.update(args=args, collect=collect) or 0
        )
        files = {
            "--dbt": tmp_path / "dbt", "--config": EXAMPLE / "pipeops.yml", "--events": tmp_path / "events*",
            "--out": tmp_path / "out/shop.json", "--state": tmp_path / "state",
        }  # fmt: skip
        assert cli.main(["live", *(str(x) for pair in files.items() for x in pair), *more]) == 0
        return live.Live(given["args"], given["collect"])

    return start


def make_graph(nodes: dict[str, dict], edges: list[tuple[str, str]]) -> Graph:
    graph = Graph()
    for at, fields in nodes.items():
        graph.nodes[at] = {"id": at, "name": at, "stage": "mart", "columns": [], "seen_by": ["dbt"], **fields}
    for source, target in edges:
        graph.link(source, target, ["dbt"])
    return graph
