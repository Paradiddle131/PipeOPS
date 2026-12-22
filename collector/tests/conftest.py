from datetime import datetime
from pathlib import Path

import pytest

from pipeops.cli import build
from pipeops.config import Config
from pipeops.graph import Graph

EXAMPLE = Path(__file__).parents[2] / "examples" / "corner_shop"
NOW = datetime.fromisoformat("2026-12-22T15:45:26+00:00")


@pytest.fixture(autouse=True)
def log_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("PIPEOPS_LOG", str(tmp_path / "pipeops.log.jsonl"))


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


def make_graph(nodes: dict[str, dict], edges: list[tuple[str, str]]) -> Graph:
    graph = Graph()
    for at, fields in nodes.items():
        graph.nodes[at] = {"id": at, "name": at, "stage": "mart", "columns": [], "seen_by": ["dbt"], **fields}
    for source, target in edges:
        graph.link(source, target, ["dbt"])
    return graph
