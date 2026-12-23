"""What dbt 2 writes, after its source (dbt 2.0.20): other words, and fewer fields."""

import json
from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

import pytest
from conftest import EXAMPLE, NOW
from test_dbtlog import event

from pipeops import cli, dbt, traces

RESULTS = json.loads((EXAMPLE / "dbt" / "run_results.json").read_text())
TABLE = "model.corner_shop.daily_sales"
TEST = next(r["unique_id"] for r in RESULTS["results"] if r["unique_id"].startswith("test."))


def ran(tmp_path, results: dict[str, str], hours_ago=1, name="later.json", **more):
    """A later run that said this about a few things."""
    at = (NOW - timedelta(hours=hours_ago)).isoformat()
    timing = [{"name": n, "started_at": at, "completed_at": at} for n in ("compile", "execute")]
    file, run = tmp_path / name, str(uuid5(NAMESPACE_URL, name))
    file.write_text(json.dumps({
        "metadata": {"invocation_id": run, "invocation_started_at": at, "generated_at": at},
        "args": {"command": "build", "which": "build"}, "elapsed_time": 1.0,
        "results": [
            {"status": status, "timing": timing, "thread_id": "Thread-1 (worker)", "execution_time": 0.5,
             "adapter_response": {}, "unique_id": key, **more}
            for key, status in results.items()
        ],
    }))  # fmt: skip
    return file


def collect(*files):
    """The files that `pipeops collect` writes. It stops at a word outside the contract."""
    out = files[0].parent / "out" / "shop.json"
    known = ["--dbt", EXAMPLE / "dbt", "--config", EXAMPLE / "pipeops.yml", "--now", NOW.isoformat()]
    assert cli.main([str(x) for x in ("collect", *known, "--out", out, "--runs", *files)]) == 0
    nodes = {n["dbt_id"]: n for n in json.loads(out.read_text())["nodes"] if "dbt_id" in n}
    found = [json.loads(f.read_text()) for f in (out.parent / "shop" / "traces").glob("*.json")]
    return nodes, sorted(found, key=lambda t: t["summary"]["start"], reverse=True)


def span(runs, key):
    return next(s for r in runs for s in r["spans"] if s["name"] == key.split(".")[2])


def test_a_table_that_was_reused_is_still_good_and_not_late(tmp_path):
    built = ran(tmp_path, {TABLE: "success"}, hours_ago=24 * 9, name="built.json")
    assert collect(built)[0][TABLE]["status"] == "stale"
    nodes, runs = collect(built, ran(tmp_path, {TABLE: "reused", TEST: "reused"}))
    assert nodes[TABLE]["status"] == "ok"
    assert nodes[TABLE]["last_run_at"] == (NOW - timedelta(days=9)).isoformat()  # It was not built again.
    assert span(runs[:1], TABLE)["status"] == "skipped"


def test_a_table_known_only_as_reused_is_good(tmp_path):
    table = collect(ran(tmp_path, {TABLE: "reused"}))[0][TABLE]
    assert (table["status"], table.get("last_run_at")) == ("ok", None)


def test_a_reused_test_keeps_what_it_found(tmp_path):
    failed = ran(tmp_path, {TEST: "fail"}, hours_ago=5, name="failed.json")
    runs = dbt.Runs([failed, ran(tmp_path, {TEST: "reused"})])
    assert runs.last[TEST]["state"] == "fail"


def test_a_table_built_with_a_warning_is_built(tmp_path):
    nodes, runs = collect(ran(tmp_path, {TABLE: "warn"}, message="Warn"))
    assert nodes[TABLE]["status"] == "ok"
    assert (span(runs, TABLE)["status"], span(runs, TABLE)["warned"]) == ("ok", True)


def test_skipped_is_only_waiting_when_something_failed(tmp_path):
    nodes, runs = collect(ran(tmp_path, {TABLE: "skipped", TEST: "pass"}))
    assert (nodes[TABLE]["status"], len(runs)) == ("unknown", 1)
    nodes, _ = collect(ran(tmp_path, {TABLE: "skipped", TEST: "fail"}))
    assert nodes[TABLE]["status"] == "blocked"


@pytest.mark.parametrize("word", ["cancelled", "a new word", None])
def test_a_word_nobody_knows_makes_one_thing_not_known(tmp_path, word):
    earlier = ran(tmp_path, {TABLE: "success", TEST: "pass"}, hours_ago=5, name="earlier.json")
    nodes, runs = collect(earlier, ran(tmp_path, {TABLE: word or "", TEST: word or ""}))
    assert nodes[TABLE]["status"] == "unknown"
    assert "does not know" in nodes[TABLE]["status_reason"]
    assert span(runs[:1], TABLE)["status"] == runs[0]["summary"]["status"] == "unknown"
    others = [n for key, n in nodes.items() if key != TABLE and n["status"] == "failed"]
    assert not others


def test_a_table_of_which_some_batches_failed_has_failed(tmp_path):
    table = collect(ran(tmp_path, {TABLE: "partial success"}, message="PARTIAL SUCCESS (2/3)"))[0][TABLE]
    assert (table["status"], table["status_reason"]) == ("failed", "PARTIAL SUCCESS (2/3)")


def node(key, state, end="", **more):
    about = {
        "node_path": "x.sql", "node_name": key.split(".")[2], "unique_id": key, "materialized": "table",
        "resource_type": key.split(".")[0], "node_status": state, "node_checksum": "",
        "node_started_at": "2026-12-22T15:00:01Z", "node_finished_at": end,
        "node_relation": {"database": "", "schema": "", "alias": "", "relation_name": ""},
    }  # fmt: skip
    return about | more


def ended(key, state, **found):
    """The two lines that dbt 2 writes when something is done."""
    at, took = "2026-12-22T15:00:03Z", {"status": state, "execution_time": 2.0, **found}
    about = node(key, state, at)
    return [
        event("LogNodeResult", at, node_info=about, **took),
        event("NodeFinished", at, node_info=about, run_result=took),
    ]


def test_the_log_of_dbt_2_is_read(tmp_path):
    other, hook = "model.corner_shop.stg_orders", "operation.corner_shop.on-run-start-0"
    failure = json.loads(event("Generic", "2026-12-22T15:00:02Z", node_info={"unique_id": other}))
    failure["info"] |= {"level": "error", "msg": "no such column: price"}
    lines = [
        event("MainReportVersion", "2026-12-22T15:00:00Z", log_version=3, version="=2.0.20"),
        event("MainReportArgs", "2026-12-22T15:00:00Z", args={"invocation_command": "dbt build"}),
        event("LogHookEndLine", "2026-12-22T15:00:00Z", status="success", execution_time=0.1, index=1,
              node_info={"unique_id": hook, "resource_type": "operation", "node_status": "success"}),
        event("NodeStart", "2026-12-22T15:00:01Z", node_info=node(other, "started")),
        event("SQLQuery", "2026-12-22T15:00:01Z", sql="select 1", node_info={"unique_id": other}),
        event("LogBatchResult", "2026-12-22T15:00:02Z", node_info=node(other, "success"), batch_index=1),
        json.dumps(failure),
        *ended(other, "error"), *ended(TABLE, "skipped"), *ended(TEST, "fail", num_failures=3),
    ]  # fmt: skip
    file = tmp_path / "dbt.log"
    file.write_text("\n".join(lines))
    spans = {s["name"]: s for s in traces.from_dbt(EXAMPLE / "dbt", [file]).values()}
    assert spans["dbt build"]["status"] == "running"
    assert (spans["stg_orders"]["status"], spans["stg_orders"]["status_reason"]) == (
        "failed", "no such column: price",
    )  # fmt: skip
    assert spans["daily_sales"]["status"] == "blocked"
    assert spans[TEST.split(".")[2]]["failures"] == 3
    file.write_text("\n".join([*lines, event("CommandCompleted", "2026-12-22T15:00:04Z", success=False)]))
    assert traces.from_dbt(EXAMPLE / "dbt", [file])["dbt:run-1"]["status"] == "failed"
