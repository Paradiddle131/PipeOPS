from conftest import NOW, make_graph

from pipeops import status
from pipeops.config import Config

FRESH = {"at": "2026-12-22T15:00:00Z", "state": "success"}


def judge(nodes, edges, config=None):
    graph = make_graph(nodes, edges)
    status.apply(graph, [], config or Config(), NOW)
    return graph.nodes


def test_a_failure_blocks_the_report_behind_it():
    nodes = judge(
        {
            "a": {"run": {"at": FRESH["at"], "state": "error", "message": "no\n column"}},
            "b": {"run": {"at": FRESH["at"], "state": "skipped"}},
            "report": {"stage": "output"},
        },
        [("a", "b"), ("b", "report")],
    )
    assert [nodes[n]["status"] for n in ("a", "b", "report")] == ["failed", "blocked", "blocked"]
    assert nodes["a"]["status_reason"] == "no column"
    assert nodes["report"]["upstream_status"] == "failed"


def test_nothing_known_is_not_ok():
    assert judge({"a": {}}, [])["a"]["status"] == "unknown"


def test_a_schedule_decides_what_late_means():
    old = {"at": "2026-12-20T15:00:00Z", "state": "success"}
    nodes = judge(
        {"daily": {"last_success": old}, "monthly": {"last_success": old, "schedule": "0 0 1 * *"}}, []
    )
    assert nodes["daily"]["status"] == "stale"
    assert nodes["monthly"]["status"] == "ok"


def test_unlabelled_takes_the_strictest_level_it_is_built_from():
    nodes = judge({"a": {"sensitivity": "secret"}, "b": {}, "c": {}}, [("a", "b")])
    assert nodes["b"]["sensitivity"] == "unclassified"
    assert nodes["b"]["sensitivity_inherited"] == "secret"
    assert nodes["c"]["sensitivity_inherited"] == "confidential"


def test_tables_that_feed_each_other_still_get_a_state():
    nodes = judge({"a": {"last_success": FRESH}, "b": {"last_success": FRESH}}, [("a", "b"), ("b", "a")])
    assert nodes["a"]["status"] == nodes["b"]["status"] == "ok"
