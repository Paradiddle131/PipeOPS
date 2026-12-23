"""What dbt 2 writes, as seen in real runs of dbt 2.0.20: other words, and fewer fields."""

import json
from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

import pytest
from conftest import EXAMPLE, NOW
from test_dbtlog import event

from pipeops import airflow, cli, dbt, dbttext, logs, traces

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


@pytest.mark.parametrize("word", ["a new word", None])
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


def error(msg, key=None, name="Generic"):
    line = json.loads(
        event(name, "2026-12-22T15:00:03Z", **({"node_info": {"unique_id": key}} if key else {}))
    )
    line["info"] |= {"level": "error", "msg": msg}
    return json.dumps(line)


ASKED = event("MainReportArgs", "2026-12-22T15:00:00Z", args={"invocation_command": "dbt build"})
STOPPED = event("CommandCompleted", "2026-12-22T15:00:04Z", success=False)
CONFIG = '[error] [UnusedConfigKey (dbt1060)]: Ignored unexpected key `"meta"`.'
RUN = str(uuid5(NAMESPACE_URL, "run"))
KEYS = [r["unique_id"] for r in RESULTS["results"]]


def saved(tmp_path, results, which="build"):
    file = ran(tmp_path, results, name="run_results.json", message="Compilation Error")
    doc = json.loads(file.read_text())
    doc["metadata"] = {"invocation_id": RUN, "generated_at": "2026-12-22T15:00:04Z"}  # dbt 2 names no start.
    file.write_text(json.dumps({**doc, "args": {"command": which, "which": which}}))
    return file


def logged(tmp_path, *lines):
    file = tmp_path / "dbt.log"
    file.write_text("\n".join([ASKED, *lines, STOPPED]).replace("run-1", RUN))
    return file


def test_a_run_that_stopped_before_it_built_does_not_make_every_table_fail(tmp_path):
    nodes, runs = collect(saved(tmp_path, dict.fromkeys(KEYS, "error")))
    assert not [n for n in nodes.values() if n["status"] == "failed"]
    assert (runs[0]["summary"]["status"], len(runs[0]["spans"])) == ("failed", 1)
    assert runs[0]["spans"][0]["status_reason"] == dbt.STOPPED


def test_the_log_says_why_it_stopped_and_what_was_built_by_then(tmp_path):
    file = saved(tmp_path, dict.fromkeys(KEYS, "error"))
    (doc,) = dbt.in_order([file, logged(tmp_path, error(CONFIG))])
    assert doc["error"] == 'Ignored unexpected key `"meta"`.'
    assert doc["metadata"]["invocation_started_at"] == "2026-12-22T15:00:00Z"
    (doc,) = dbt.in_order([file, logged(tmp_path, *ended(TABLE, "success"))])
    assert [r["status"] for r in doc["results"]] == ["success"]


def test_a_hook_that_fails_says_why(tmp_path):
    key = "operation.corner_shop.on-run-start-0"
    hook = {"unique_id": key, "resource_type": "operation", "node_status": "error"}
    file = logged(tmp_path, event("LogHookEndLine", "2026-12-22T15:00:03Z", status="error", node_info=hook),
                  error("[error] [DbDriverFailed (dbt1308)]: Catalog Error: no such table"))  # fmt: skip
    spans = traces.from_dbt(EXAMPLE / "dbt", [file])
    assert {s["status_reason"] for s in spans.values() if s["status"] == "failed"} == {
        "Catalog Error: no such table"
    }


def test_what_dbt_cancelled_is_not_known_and_no_failure(tmp_path):
    other = "model.corner_shop.stg_orders"
    lines = [
        error("[error] [DbDriverFailed (dbt1308)]: Database Error in model stg_orders (x.sql)", other),
        *ended(other, "error"), *ended(TABLE, "error"), *ended(TEST, "error"),
        error("[error] [OperationCanceled (dbt8995)]: Operation cancelled"),
        error("[error] [JinjaError (dbt1501)]: Error running test: Cancelled: SQL was cancelled", TEST),
    ]  # fmt: skip
    nodes, runs = collect(logged(tmp_path, *lines))
    assert (nodes[other]["status"], nodes[TABLE]["status"]) == ("failed", "unknown")
    assert nodes[TABLE]["status_reason"] == "dbt cancelled it before it was done"
    assert [s["name"] for s in runs[0]["spans"] if s["status"] == "failed"] == ["dbt build", "stg_orders"]


def test_dbt_test_says_nothing_about_a_model_it_only_passed_by(tmp_path):
    built = ran(tmp_path, {TABLE: "success"}, hours_ago=2, name="built.json")
    nodes, _ = collect(built, saved(tmp_path, {TABLE: "skipped", TEST: "fail"}, "test"))
    assert [h["state"] for h in nodes[TABLE]["history"]] == ["success"]


def test_freshness_is_written_with_a_capital(tmp_path):
    for file in (EXAMPLE / "dbt").glob("*.json"):
        text = file.read_text()
        if file.name == "sources.json":
            text = text.replace('"status": "warn"', '"status": "Warn"').replace('"pass"', '"Pass"')
        (tmp_path / file.name).write_text(text)
    states = [
        {
            n["freshness"]["state"]
            for n in dbt.collect(folder, [], dbt.Config()).nodes.values()
            if "freshness" in n
        }
        for folder in (EXAMPLE / "dbt", tmp_path)
    ]
    assert states[0] == states[1]


PRINTED = """\
       dbt 2.0.20
   Loading profiles.yml
 Succeeded model staging.stg_orders (view) [1 of 6 in 0.98s]
 Succeeded model intermediate.int_paid_orders (table) [4 of 6 in  1m 5s, 1,512 rows]
    Warned test  not_null_stg_orders_amount (models/schema.yml:23:45) [3 of 6 in 0.40s]
    Failed test  unique_stg_orders_order_id (models/schema.yml:23:35) [2 of 6 in 0.50s]
   Skipped model staging.eph (ephemeral)
    Failed model marts.daily_sales (table) [5 of 6 in 0.70s]
    Failed model marts.targets (table) [6 of 6 in 0.00s]
   Skipped model marts.daily_margin (table) [6 of 6]

====================== Test Failures =======================
Test failed (7 failed row(s)): unique_stg_orders_order_id

=================== Errors and Warnings ====================
[warning] [StaleSource (dbt1063)]: Stale source
[error] [DbDriverFailed (dbt1308)]: Database Error in model daily_sales (target/run/daily_sales.sql)
  column "amount" does not exist

  LINE 3: where name = 'Someone Real'
[error] [JinjaError (dbt1501)]: Failed to render SQL unknown function: `nope` is unknown
(in models/marts/targets.sql:1:80)
  --> models/marts/targets.sql:1:80

==================== Execution Summary =====================
Finished 'build' with 2 warnings and 3 errors for target 'dev' [1.4s]
"""


def told(text):
    lines = [(f"2026-12-22T15:{n:02}:00+00:00", line) for n, line in enumerate(text.splitlines())]
    return dbttext.told(lines, "job")


def test_what_dbt_2_prints_for_people_is_read():
    (doc,) = told(PRINTED)
    found = {r["called"]: r for r in doc["results"]}
    assert (doc["args"], doc["error"]) == ({"which": "build"}, None)
    assert {name: r["status"] for name, r in found.items()} == {
        "staging.stg_orders": "success", "intermediate.int_paid_orders": "success",
        "not_null_stg_orders_amount": "warn", "unique_stg_orders_order_id": "fail",
        "marts.daily_sales": "error", "marts.targets": "error", "marts.daily_margin": "skipped",
    }  # fmt: skip
    paid = found["intermediate.int_paid_orders"]
    assert (paid["execution_time"], dbt.rows_written(paid)) == (65, 1512)
    assert paid["timing"][0]["started_at"] == "2026-12-22T15:01:55+00:00"
    assert found["unique_stg_orders_order_id"]["failures"] == 7
    assert 'column "amount" does not exist' in found["marts.daily_sales"]["message"]
    assert "Someone Real" not in found["marts.daily_sales"]["message"]
    assert "`nope` is unknown" in found["marts.targets"]["message"]


def test_a_dbt_2_that_was_killed_or_stopped_says_so():
    (doc,) = told("\n".join(PRINTED.splitlines()[:4]))
    assert (doc["error"], len(doc["results"])) == ("dbt was stopped", 2)
    (doc,) = told(
        f"dbt 2.0.20\n{CONFIG}\n\n=== Execution Summary ===\nFinished 'build' with 1 error for x [1s]"
    )
    assert (doc["error"], doc["results"]) == ('Ignored unexpected key `"meta"`.', [])
    assert told("dbt 2.0.20\nFinished 'deps' successfully [865ms]") == []


def test_a_table_that_was_only_compiled_was_not_built():
    docs = told(
        "dbt 2.0.20\n Succeeded model staging.stg_orders (view) [1 of 1 in 0.01s]\nFinished 'docs' for x"
    )
    nodes = json.loads((EXAMPLE / "dbt" / "manifest.json").read_text())["nodes"]
    (doc,) = dbttext.placed(docs, dbttext.finder(nodes), "job")
    assert (len(doc["results"]), doc["built"]) == (1, set())


@pytest.mark.parametrize("pod", ["", "[base] "])
def test_the_level_that_dbt_2_prints_is_no_container(pod):
    at = "2026-12-22T15:00:00Z"
    log = [{"timestamp": at, "event": f"{pod}{line}", "level": "info"} for line in PRINTED.splitlines()]
    assert '  column "amount" does not exist' in logs.pick(log)["lines"]
    (doc,) = dbttext.told(airflow._lines(log), "job")
    assert (
        'column "amount"' in next(r for r in doc["results"] if r["called"] == "marts.daily_sales")["message"]
    )
