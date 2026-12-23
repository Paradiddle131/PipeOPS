"""Nights with a known cause, and what the analysis has to make of them."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import make_graph

from pipeops.answers import add_answers
from pipeops.audience import for_audience, traces_for_audience
from pipeops.graph import iso
from pipeops.late import Habit
from pipeops.traces import summarise

START = datetime(2026, 12, 1, 5, tzinfo=UTC)
TABLES = {
    "raw.orders": {"stage": "raw", "columns": [{"name": "amount"}]},
    "raw.rates": {"stage": "raw", "columns": [{"name": "rate"}]},
    "silver.orders": {"stage": "silver", "columns": [{"name": "amount"}, {"name": "rate"}]},
    "mart.sales": {},
    "board": {"stage": "output"},
}
LINKS = [("raw.orders", "silver.orders"), ("raw.rates", "silver.orders")]
LINKS += [("silver.orders", "mart.sales"), ("mart.sales", "board")]


def span(number, name, start, end, *after, parent=1, **more):
    """`start` and `end` in seconds from the start of the night. `after` holds numbers of the same run."""
    times = {} if start is None else {"start": start, "end": end}
    links = {"after": [{"span": f"{n:016x}", "why": "order"} for n in after]} if after else {}
    about = {"kind": "model", "status": "ok", "seen_by": ["dbt"], "step": f"sales/{name}", **links, **more}
    return {"id": f"{number:016x}", "name": name, **times, **about} | (
        {"parent": f"{parent:016x}"} if parent else {}
    )


def night(day, spans, end, name="sales", status="ok", begin=0, by="schedule"):
    pipeline = {"kind": "pipeline", "step": name, "status": status}
    spans = [span(1, name, begin, end, parent=None, **pipeline), *spans]
    for s in spans:
        for key in ("start", "end", "queued_at"):
            if key in s:
                s[key] = (START + timedelta(days=day, seconds=s[key])).isoformat()
    number = sum(map(ord, name)) * 1000 + day
    return summarise({"id": f"{number:032x}", "trigger": {"kind": by}}, spans)


def good(day, orders=10, rates=4):
    """Two loads side by side, then the silver table, its test and the mart."""
    at = max(orders, rates)
    code = {"dbt.code": "a"}
    return night(day, [
        span(2, "load orders", 0, orders, kind="load", writes=["raw.orders"]),
        span(3, "load rates", 0, rates, kind="load", writes=["raw.rates"]),
        span(4, "orders", at, at + 10, 2, 3, writes=["silver.orders"], attributes=code),
        span(5, "not_null_orders_amount", at + 10, at + 11, 4, kind="test", checks=["silver.orders"]),
        span(6, "sales", at + 11, at + 16, 5, writes=["mart.sales"]),
    ], at + 16)  # fmt: skip


def bad(day, message, failing=4, **more):
    """The night stops at the silver table, or at its test."""
    run = good(day)
    for s in run["spans"]:
        if s["id"] == f"{failing:016x}":
            s |= {"status": "failed", "status_reason": message, **more}
        elif int(s["id"], 16) > failing:
            s["status"] = "blocked"
            del s["start"], s["end"]
    run["spans"][0]["status"] = "failed"
    return summarise({"id": run["summary"]["id"]}, run["spans"])


def answers(*runs, now=0, clearance="secret", tables=TABLES):
    """The runs with their answers and what they say together, `now` seconds after the first night began."""
    tables = {at: {"sensitivity": "public"} | about for at, about in tables.items()}
    graph = make_graph(tables, LINKS)
    for node in graph.nodes.values():
        node.setdefault("sensitivity_inherited", "public")
    graph.column_edges = {
        ("raw.orders", "amount", "silver.orders", "amount", "identity"),
        ("raw.rates", "rate", "silver.orders", "rate", "identity"),
    }
    seen = traces_for_audience(list(runs), graph, clearance)
    return seen, add_answers(seen, for_audience(graph, clearance), START + timedelta(seconds=now))


def last(*runs, **more):
    return answers(*runs, **more)[0][-1]["analysis"]


def late(*runs, **more):
    return answers(*runs, **more)[1]["late"]


def problems(*runs, **more):
    return answers(*runs, **more)[1]["problems"]


def test_a_failed_test_leads_back_to_the_table_the_column_came_from():
    found = last(good(0), bad(1, "Got 2 results, configured to fail if != 0", failing=5, failures=2))
    (cause,) = found["causes"]
    assert (cause["node"], cause["kind"], cause["sure"]) == ("raw.orders", "data", "likely")
    assert cause["text"] == "raw.orders has 2 rows without amount"
    assert found["held_up"] == ["mart.sales", "board"]


def test_a_table_above_is_not_blamed_when_nothing_leads_to_it():
    """The load went well, and the model may as well stop on a value it made itself."""
    runs = good(0), bad(1, 'invalid input syntax for type integer: "no"')
    one = TABLES | {"raw.rates": TABLES["silver.orders"]}
    for tables in (one, TABLES):  # With one raw table above it, and with two.
        (cause,) = last(*runs, tables=tables)["causes"]
        assert (cause["node"], cause["sure"]) == ("silver.orders", "guess")
        assert cause["text"] == "orders stopped on bad data"


def test_changed_code_is_blamed_before_the_data():
    changed = {"attributes": {"dbt.code": "b"}}
    (cause,) = last(good(0), good(1), bad(2, 'column "total" does not exist', **changed))["causes"]
    assert (cause["node"], cause["kind"], cause["sure"]) == ("silver.orders", "code", "known")


def test_a_second_try_that_only_adds_rows_is_not_changed_code():
    run = bad(2, "Got 1 result, configured to fail if != 0", failing=5, failures=1)
    run["spans"].append(run["spans"][3] | {"id": f"{9:016x}", "attributes": {"dbt.code": "adds rows"}})
    (cause,) = last(good(0), good(1), run)["causes"]
    assert (cause["node"], cause["kind"]) == ("raw.orders", "data")


def test_the_reason_may_be_deep_inside_a_task_or_only_in_its_log():
    task = {"kind": "task", "status": "failed", "status_reason": "The pod failed.\nmetadata: a page of it"}
    gone = 'relation "mart.rates" does not exist'
    query = span(8, "explain", 3, 4, parent=2, kind="query", status="failed", status_reason=gone)
    log = {"tail": ["Starting", f"Error: {gone}", "Done"]}
    for spans in ([span(2, "validate", 0, 5, **task), query], [span(2, "validate", 0, 5, log=log, **task)]):
        (cause,) = last(night(0, spans, 5, status="failed"))["causes"]
        assert (cause["kind"], cause["sure"]) == ("schema", "known")
        assert cause["text"] == "mart.rates does not exist"
        assert cause["quote"].endswith(gone)
    (cause,) = last(night(0, [span(2, "validate", 0, 5, **task)], 5, status="failed"))["causes"]
    assert cause["quote"] == "The pod failed."


def test_a_task_that_got_through_later_still_says_why_the_first_try_failed():
    gone = 'relation "mart.rates" does not exist'
    first = span(3, "try 1", 0, 4, parent=2, kind="attempt", status="failed", status_reason=gone)
    second = span(4, "try 2", 6, 9, parent=2, kind="attempt")
    found = last(night(0, [span(2, "validate", 0, 9, kind="task"), first, second], 9))
    (change,) = found["changes"]
    assert (change["what"], change["added_s"], change["sure"]) == ("retry", 6, "known")
    assert (change["text"], change["quote"]) == ("mart.rates does not exist", gone)
    assert "causes" not in found


def test_when_the_last_try_gives_no_reason_the_one_before_does():
    gone = 'relation "mart.rates" does not exist'
    task = span(2, "validate", 0, 9, kind="task", status="failed", status_reason="The pod failed")
    first = span(3, "try 1", 0, 4, parent=2, kind="attempt", status="failed", status_reason=gone)
    second = span(4, "try 2", 6, 9, parent=2, kind="attempt", status="failed", status_reason="The pod failed")
    (cause,) = last(night(0, [task, first, second], 9, status="failed"))["causes"]
    assert (cause["text"], cause["sure"]) == ("mart.rates does not exist", "likely")


def test_a_pod_that_never_came_up_or_was_stopped_is_told_apart_from_a_lost_worker():
    said = {
        'Failed to pull image "shop/dbt:next": not found': "The image of build could not be loaded",
        "Deleted before it was done": "The pod of build was stopped before it was done",
    }
    for reason, text in said.items():
        task = span(2, "build", 0, 9, kind="task", status="failed", status_reason="Pod build-x1 failed")
        pod = span(3, "pod", 1, 8, parent=2, kind="pod", tool="kubernetes", status="failed")
        (cause,) = last(night(0, [task, pod | {"status_reason": reason}], 9, status="failed"))["causes"]
        assert (cause["text"], cause["sure"]) == (text, "known")


def test_airflow_noticing_too_late_that_a_worker_is_gone_is_a_lost_worker():
    said = "The task instance finished with state failed, but the task instance's state attribute is {}"
    for state, sure in {"running": "known", "queued": "guess"}.items():  # A queued task never had a worker.
        task = span(2, "build", 0, 9, kind="task", status="failed", status_reason=said.format(state))
        (cause,) = last(night(0, [task], 9, status="failed"))["causes"]
        assert (cause["kind"], cause["sure"]) == ({"known": "killed", "guess": "unknown"}[sure], sure)


def test_a_run_that_somebody_stopped_says_so_and_what_was_wrong_before():
    wait = span(2, "wait for the file", 0, 5, kind="wait", status="failed")
    wait["status_reason"] = "TaskInstance's state was manually set to `failed`."
    ask = span(3, "ask files.example", 1, 2, parent=2, kind="operation", status="failed")
    ask["status_reason"] = "Max retries exceeded"
    for spans, text, by_hand in (
        ([wait], "wait for the file was stopped by hand", None),
        ([wait, ask], "wait for the file got no answer", True),
    ):
        (cause,) = last(night(0, [dict(s) for s in spans], 5, status="failed"))["causes"]
        assert (cause["text"], cause["sure"], cause.get("by_hand")) == (text, "known", by_hand)


def test_a_run_that_keeps_trying_says_what_stands_in_its_way():
    wait = span(2, "wait for the file", 0, 5, kind="wait", status="queued")
    ask = span(3, "ask files.example", 1, 2, parent=2, kind="operation", status="failed")
    ask["status_reason"] = "Max retries exceeded: Name or service not known"
    run = night(0, [wait, ask], 5, status="running")
    del run["spans"][0]["end"]
    found = last(run)
    assert [(c["text"], c["sure"]) for c in found["causes"]] == [("wait for the file got no answer", "known")]
    assert "held_up" not in found


def test_a_wait_that_airflow_does_elsewhere_goes_by_the_name_of_its_task():
    wait = span(2, "wait_sales", 0, 5, kind="wait", status="failed", tool="airflow")
    part = span(3, "deferred", 1, 5, kind="wait", status="failed", tool="airflow", parent=2)
    part["status_reason"] = "TaskDeferralTimeout: Trigger timeout"
    assert last(night(0, [wait, part], 5, status="failed"))["causes"][0]["text"].startswith("wait_sales ")


def test_a_wait_that_goes_on_for_longer_than_ever_names_what_it_waits_for():
    def report(day, until, **more):
        wait = span(2, "wait for sales", 5, until, kind="wait", step="report/wait", **more)
        wait["after"] = [{"trace": good(day)["summary"]["id"], "span": f"{6:016x}", "why": "data"}]
        return night(day, [wait], until, name="report", begin=5)

    still = report(3, 40, status="queued")
    del still["spans"][1]["after"], still["spans"][0]["end"]
    still["spans"][0]["status"] = "running"
    usual = [run for day in range(3) for run in (good(day), report(day, 27 + day))]
    assert "causes" not in last(*usual, still, now=3 * DAY + 20)
    (cause,) = last(*usual, still, now=3 * DAY + 60)["causes"]
    assert (cause["text"], cause["sure"]) == (
        "wait for sales waits for raw.orders, which has not come",
        "likely",
    )


def test_a_run_may_have_waited_for_one_that_is_still_going():
    def report(day, seconds):
        wait = span(2, "wait for orders", 5, 21, kind="wait", step="report/wait")
        wait["after"] = [{"trace": good(day)["summary"]["id"], "span": f"{4:016x}", "why": "data"}]
        tell = span(3, "tell", 21, 21 + seconds, 2, step="report/tell")
        return night(day, [wait, tell], 21 + seconds, name="report", begin=5)

    usual = [run for day in range(3) for run in (good(day), report(day, 4))]
    still = good(3)
    still["spans"][0]["status"] = "running"
    del still["spans"][0]["end"]
    (change,) = last(*usual, still, report(3, 34))["changes"]
    assert (change["what"], change["added_s"]) == ("slower", 30)


def test_without_anything_to_go_on_it_says_it_is_a_guess():
    (cause,) = last(good(0), bad(1, "something odd"))["causes"]
    assert (cause["node"], cause["kind"], cause["sure"]) == ("silver.orders", "unknown", "guess")


def test_a_slow_step_counts_only_for_what_it_added():
    usual = [good(day) for day in range(4)]
    assert "changes" not in last(*usual, good(4))
    assert "changes" not in last(*usual, good(4, rates=9)), "the other load took longer anyway"
    (change,) = last(*usual, good(4, rates=30))["changes"]
    assert (change["what"], change["usual"], change["now"], change["added_s"]) == ("slower", 4, 30, 20)
    assert "changes" not in last(good(0), good(1, rates=30)), "one earlier run is not a habit"


def test_two_slow_steps_side_by_side_do_not_hide_each_other():
    usual = [good(day) for day in range(4)]
    changes = last(*usual, good(4, orders=60, rates=61))["changes"]
    assert [(c["what"], c["now"], c["added_s"]) for c in changes] == [("slower", 61, 51), ("slower", 60, 50)]


def test_a_step_that_takes_a_little_longer_every_time_is_told_before_it_stands_out():
    nights = [good(day, orders=20 + 2 * day) for day in range(12)]
    (change,) = last(*nights)["changes"]
    assert (change["what"], change["usual"], change["now"], change["added_s"]) == ("growing", 23, 39, 19)
    up_and_down = [good(day, orders=20 + 8 * (day % 2)) for day in range(12)]
    assert "changes" not in last(*up_and_down)


def test_the_slow_path_covers_the_run_and_goes_through_what_it_waited_for():
    wait = span(2, "wait for sales", 5, 27, kind="wait", step="report/wait")
    wait["after"] = [{"trace": good(0)["summary"]["id"], "span": f"{1:016x}", "why": "data"}]
    build = span(3, "build", 30, 40, 2, step="report/build", queued_at=27)
    parts = last(good(0), night(0, [wait, build], 40, name="report", begin=5))["slow_path"]
    assert [p["end"] for p in parts[:-1]] == [p["start"] for p in parts[1:]]
    assert parts[-1] == {"span": f"{3:016x}", "start": parts[-1]["start"], "end": parts[-1]["end"]}
    assert parts[-2]["why"] == "queue"
    assert parts[1]["trace"] == good(0)["summary"]["id"]


def test_a_lost_start_does_not_stop_the_answers():
    run = good(0)
    del run["spans"][1]["start"]
    assert last(run)["slow_path"]


def test_the_time_spent_tells_building_from_everything_around_it():
    tries = [
        span(3, "try 1", 5, 15, parent=2, kind="attempt"),
        span(4, "try 2", 20, 60, parent=2, kind="attempt"),
    ]
    pods = [span(5, "pod", 22, 56, parent=4, kind="pod"), span(9, "wrap up", 56, 60, parent=4, kind="wait")]
    dbt = [
        span(6, "dbt build", 30, 55, parent=5, kind="command"),
        span(7, "dbt starts up", 30, 40, parent=6, kind="wait"),
    ]
    model = span(8, "sales", 40, 55, parent=6, writes=["mart.sales"])
    quick = span(10, "11 quick queries", 38, 55, parent=6, kind="query", folded=11)
    task = span(2, "dbt", 5, 60, kind="task", queued_at=2)
    found = last(night(0, [task, *tries, *pods, *dbt, quick, model], 60))["spent"]
    assert {x["what"]: x["seconds"] for x in found} == {
        "start": 20, "build": 15, "retry": 10, "again": 5, "stop": 5, "queue": 3, "schedule": 2,
    }  # fmt: skip


def test_time_in_which_nothing_ran_says_nothing_about_the_pipeline():
    def tried_again(day, pause):
        again = 1 + pause
        tries = [
            span(3, "load/try 1", 0, 1, parent=2, kind="attempt", status="failed"),
            span(4, "load/try 2", again, again + 20, parent=2, kind="attempt"),
        ]
        return night(day, [span(2, "load", 0, again + 20, kind="task"), *tries], again + 20)

    runs = [tried_again(day, 100 * (day + 1)) for day in range(6)]
    found = last(*runs)
    assert runs[-1]["summary"]["waited_s"] == 600
    assert found["usual_s"] == 21
    assert {x["what"]: x["seconds"] for x in found["spent"]} == {"again": 600, "other": 20, "retry": 1}


def test_a_run_waits_only_while_none_of_its_steps_runs():
    steps = [
        span(2, "wait for a file", 0, 30, kind="wait"),
        span(3, "load rates", 0, 10, kind="load", writes=["raw.rates"]),
        span(4, "orders", 30, 40, 2, 3, writes=["silver.orders"]),
    ]
    run = night(0, steps, 40)
    spent = {x["what"]: x["seconds"] for x in last(run)["spent"]}
    assert run["summary"]["waited_s"] == spent["event"] == 20
    assert spent["beside"] == 10


def test_a_gap_where_a_hidden_step_may_have_run_is_not_called_waiting():
    tables = TABLES | {"raw.rates": {"stage": "raw", "sensitivity": "secret"}}
    steps = [
        span(2, "load orders", 0, 10, kind="load", writes=["raw.orders"]),
        span(3, "load rates", 10, 30, 2, kind="load", writes=["raw.rates"]),
        span(4, "sales", 30, 40, 3, writes=["mart.sales"]),
    ]
    runs, _ = answers(night(0, steps, 40), clearance="internal", tables=tables)
    assert runs[0]["summary"]["restricted"]
    assert "waited_s" not in runs[0]["summary"]


def test_a_try_that_was_lost_before_it_started_counts_from_its_queue():
    """As when Airflow is deployed again while its tasks wait."""
    lost = span(3, "try 1", None, None, parent=2, kind="attempt", status="failed", queued_at=1)
    second = span(4, "try 2", 8, 20, parent=2, kind="attempt")
    task = span(2, "dbt", 5, 20, kind="task", writes=["mart.sales"])
    found = last(night(0, [task, lost, second], 20))["spent"]
    assert {x["what"]: x["seconds"] for x in found} == {"load": 12, "again": 3, "schedule": 5}


def test_a_cause_the_audience_may_not_see_leaves_no_trace():
    tables = TABLES | {"silver.orders": {"stage": "silver", "sensitivity": "secret"}}
    run = bad(1, "silver.orders is broken")
    found = last(good(0), run, clearance="internal", tables=tables)
    assert [c["text"] for c in found["causes"]] == ["sales failed"]
    assert "orders" not in str(found["causes"])


def at(day, second):
    return iso((START + timedelta(days=day, seconds=second)).timestamp())


def test_a_failure_night_after_night_is_one_problem_until_it_goes_well():
    gone, broken = "Got 1 result, configured to fail if != 0", {"attributes": {"dbt.code": "b"}}
    for more in ({}, broken):  # Bad data, and new code whose test fails.
        bad_nights = [bad(day, gone, failing=5, failures=1) for day in (2, 3)]
        for run in bad_nights:
            run["spans"][3] |= more
        runs = [good(0), good(1), *bad_nights]
        (problem,) = problems(*runs)
        (spell,) = problem["times"]
        assert (spell["since"], spell["last"]) == (at(2, 20), at(3, 20))
        assert spell["runs"] == [r["summary"]["id"] for r in reversed(bad_nights)]
        assert "over" not in spell
        assert (problem["failed"], problem["held_up"]) == (["silver.orders"], ["mart.sales", "board"])
        (again,) = problems(*runs, good(4), bad(5, gone, failing=5, failures=1) if not more else good(5))
        assert again["times"][-1]["over"] == at(4, 21)
        assert (again["id"], len(again["times"])) == (problem["id"], 1 if more else 2)


def test_everything_that_asks_the_same_silent_service_is_one_problem():
    said = "HTTPConnectionPool(host='files.shop.svc.cluster.local', port=80): Max retries exceeded: {}"
    loads = [
        span(
            n,
            f"load {at}",
            0,
            n,
            kind="load",
            writes=[f"raw.{at}"],
            status="failed",
            status_reason=said.format(at),
        )
        for n, at in ((2, "orders"), (3, "rates"))
    ]
    asks = [span(2, "ask", 0, 1, kind="task", status="failed", status_reason=said.format("ask"))]
    other = span(2, "count", 0, 1, kind="task", status="failed", status_reason="TypeError: not a number")
    found = problems(
        night(0, loads, 3, status="failed"),
        night(0, asks, 1, name="report", status="failed"),
        night(0, [other], 1, name="stock", status="failed"),
    )
    assert {p["text"]: len(p["times"][0]["runs"]) for p in found} == {
        "files did not answer": 2, "An error in the code of count": 1,
    }  # fmt: skip


@pytest.mark.parametrize(
    "clearance, said",
    [("secret", "Tax office did not answer"), ("internal", "files.tax.example did not answer")],
)
def test_a_source_that_does_not_answer_has_its_name_where_that_may_be_seen(clearance, said):
    why = {"kind": "task", "status": "failed", "status_reason": "Timed out: https://files.tax.example/rates"}
    runs = [
        night(0, [span(2, f"load {n}", 0, 1, **why)], 1, name=n, status="failed") for n in ("sales", "stock")
    ]
    office = {"stage": "source", "name": "Tax office", "sensitivity": "confidential"}
    tables = {**TABLES, "system:tax": office | {"address": "https://files.tax.example/rates"}}
    assert [p["text"] for p in problems(*runs, tables=tables, clearance=clearance)] == [said]


@pytest.mark.parametrize("said", [
    'connection to server at "db" failed: FATAL:  password authentication failed for user "loader"',
    'FATAL:  role "loader" does not exist',
    'connection to server at "db" failed: FATAL:  role "loader" is not permitted to log in',
    "250001 (08001): Failed to connect to DB: Incorrect username or password was specified.",
])  # fmt: skip
def test_a_login_refused_to_several_pipelines_is_one_problem(said):
    refused = {"kind": "command", "status": "failed", "status_reason": f"Database Error\n  {said}"}
    names = ("sales", "stock")
    runs = [night(0, [span(2, f"build {n}", 0, 1, **refused)], 1, name=n, status="failed") for n in names]
    (problem,) = problems(*runs)
    assert (problem["kind"], len(problem["times"][0]["runs"])) == ("permission", 2)


@pytest.mark.parametrize(("said", "text"), [
    # DuckDB
    ('Binder Error: Referenced column "total" not found in FROM clause!', "asks for total, which"),
    ("Catalog Error: Table with name mart.rates does not exist!", "mart.rates does not exist"),
    ("Conversion Error: Could not convert string … to INT32", "orders stopped on bad data"),
    ('IO Error: Could not set lock on file "/data/shop.duckdb": Conflicting lock', "Database locked"),
    # Snowflake
    ("Object 'mart.rates' does not exist or not authorized.", "mart.rates does not exist"),
    ("invalid identifier 'total'", "asks for total, which"),
    # Databricks
    ("The table or view `mart.rates` cannot be found. [TABLE_OR_VIEW_NOT_FOUND]", "rates does not exist"),
    # BigQuery and Postgres
    ("Bad int64 value: …", "orders stopped on bad data"),
    ("Could not serialize access to table shop:mart.sales due to concurrent update", "Database locked"),
    ("canceling statement due to lock timeout", "Database locked"),
])  # fmt: skip
def test_each_database_has_its_own_words_for_the_same_failure(said, text):
    (cause,) = last(good(0), good(1), bad(2, said))["causes"]
    assert text in cause["text"]


def test_a_problem_is_over_when_another_pipeline_has_built_all_of_its_tables():
    """As when nothing ties a run of dbt to the Airflow run that started it."""

    def build(day, *tables, **more):
        model = span(2, f"step of night {day}", 0, 5, writes=list(tables), step=f"{day}/step", **more)
        return night(day, [model], 5, name=f"pipeline {day}", status=more.get("status", "ok"))

    broken = build(0, "silver.orders", "raw.rates", status="failed")
    (problem,) = problems(broken, build(1, "silver.orders"))
    assert "over" not in problem["times"][0]
    (problem,) = problems(broken, build(1, "silver.orders"), build(2, "raw.rates"))
    assert problem["times"][0]["over"] == at(2, 5)


def test_a_problem_is_over_when_another_pipeline_has_passed_the_test():
    def check(day, status, name="unique_orders_id"):
        step = span(2, name, 0, 5, kind="test", checks=["silver.orders"], step=f"{day}/{name}", status=status)
        return night(day, [step], 5, name=f"pipeline {day}", status=status)

    (problem,) = problems(check(0, "failed"), check(1, "ok", "not_null_orders_id"))
    assert "over" not in problem["times"][0]
    (problem,) = problems(check(0, "failed"), check(1, "ok", "not_null_orders_id"), check(2, "ok"))
    assert problem["times"][0]["over"] == at(2, 5)


def test_a_table_that_never_came_after_good_runs_does_not_wait_now():
    tables = TABLES | {"legacy.sales": {"status": "unknown"}, "mart.sales": {"status": "ok"}}
    runs = [good(0), good(1), good(2), good(3), bad(4, "division by zero")]
    for run, rows in zip(runs, (100, 101, 99, 100, 8), strict=True):
        run["spans"][1]["rows"] = rows
    graph = make_graph(tables, [*LINKS, ("silver.orders", "legacy.sales")])
    found = add_answers(runs, graph, START + timedelta(days=4, hours=1))
    assert found["problems"][0]["held_up"] == ["mart.sales", "board"]
    assert "legacy.sales" not in {c["node"] for c in found["carried"]}
    (problem,) = add_answers(runs[4:], graph, START + timedelta(days=4, hours=1))["problems"]
    assert "legacy.sales" in problem["held_up"]  # It may come once this has gone well for the first time.


def test_a_problem_that_another_try_got_over_held_nothing_up():
    gone = 'relation "mart.rates" does not exist'
    first = span(3, "try 1", 0, 4, parent=2, kind="attempt", status="failed", status_reason=gone)
    second = span(4, "try 2", 6, 9, parent=2, kind="attempt")
    run = night(0, [span(2, "validate", 0, 9, kind="task"), first, second], 9)
    (problem,) = problems(run)
    assert problem["times"][0]["over"] == at(0, 9)
    assert problem["held_up"] == []


DAY = 86400


def going(day, second, **slow):
    """A good night as it looks after so many seconds."""
    run, now = good(day, **slow), START + timedelta(days=day, seconds=second)
    for s in run["spans"]:
        if datetime.fromisoformat(s["start"]) > now:
            del s["start"], s["end"]
            s["status"] = "queued"
        elif datetime.fromisoformat(s["end"]) > now:
            del s["end"]
            s["status"] = "running"
    return summarise({"id": run["summary"]["id"]}, run["spans"])


def test_a_load_that_takes_too_long_makes_everything_after_it_late():
    usual = [good(day) for day in range(5)]
    assert late(*usual, going(5, 9), now=5 * DAY + 9) == []
    found = late(*usual, going(5, 40, orders=60), now=5 * DAY + 40)
    assert [x["node"] for x in found] == ["raw.orders", "silver.orders", "mart.sales", "board"]
    assert {x["text"] for x in found} == {"load orders has been running for 40 s, usually 10 s"}
    assert found[1]["usual"] < found[1]["earliest"] <= found[1]["expected"] <= found[1]["latest"]


def test_a_step_that_should_have_started_is_the_reason():
    run = going(5, 40)
    for s in run["spans"][3:]:
        s.pop("start", None), s.pop("end", None)
        s["status"] = "queued"
    run["spans"][0]["status"] = "running"
    del run["spans"][0]["end"]
    found = late(*[good(day) for day in range(5)], run, now=5 * DAY + 40)
    assert found[0]["text"] == "orders has waited 30 s to start"


def in_pods(day, takes=10, now=None):
    """The mart is built by dbt in a pod, whose spans only come once it is done."""
    pod = {"parent": 3, "kind": "pod", "step": "sales/build/pod"}
    parts = [
        span(2, "load", 0, 10, kind="load", writes=["raw.orders"]),
        span(3, "build", 10, 10 + takes, 2, kind="task"),
        span(4, "pod", 10, 10 + takes, **pod),
        span(5, "dbt", 11, 9 + takes, parent=4, kind="command", step="sales/build/pod/dbt"),
        span(6, "sales", 15, 9 + takes, parent=5, step="sales/build/pod/dbt/sales", writes=["mart.sales"]),
    ]
    if now is None:
        return night(day, parts, 10 + takes)
    run = night(day, parts[:3], now)
    for s in (run["spans"][0], *run["spans"][2:]):
        del s["end"]
        s["status"] = "running"
    return summarise({"id": run["summary"]["id"]}, run["spans"])


def test_what_runs_without_telling_is_not_said_to_wait():
    usual = [in_pods(day) for day in range(5)]
    assert late(*usual, in_pods(5, now=18), now=5 * DAY + 18) == []
    found = late(*usual, in_pods(5, now=60), now=5 * DAY + 60)
    assert [x["node"] for x in found] == ["mart.sales", "board"]
    assert {x["text"] for x in found} == {"build of sales has been running for 50 s, usually 10 s"}
    assert found[0]["expected"] > at(5, 60)


def tried(day, *tries, now):
    """The build fails again and again. The last of these tries still runs, if its end is still to come."""
    gone = 'relation "mart.rates" does not exist'
    spans = [span(2, "build", tries[0][0], now, kind="task", writes=["mart.sales"], status="running")]
    for n, (start, end) in enumerate(tries, 3):
        about = {"kind": "attempt", "step": f"sales/build/try {n - 2}"}
        about |= {"status": "running"} if end > now else {"status": "failed", "status_reason": gone}
        spans.append(span(n, f"try {n - 2}", start, end, parent=2, **about))
    if tries[-1][1] <= now:
        spans[0]["status"] = "failed"
    run = night(day, spans, now, status="running")
    for s in run["spans"]:
        if s["status"] == "running":
            del s["end"]
    return summarise({"id": run["summary"]["id"]}, run["spans"])


def test_a_problem_stays_while_its_task_tries_again():
    usual = [night(day, [span(2, "build", 0, 9, kind="task", writes=["mart.sales"])], 9) for day in range(5)]
    moments = [(12, [(0, 10)]), (25, [(0, 10), (20, 30)]), (32, [(0, 10), (20, 30)])]
    found = [answers(*usual, tried(5, *tries, now=now), now=5 * DAY + now)[1] for now, tries in moments]
    assert len({p["id"] for x in found for p in x["problems"]}) == 1
    assert ["over" in p["times"][0] for x in found for p in x["problems"]] == [False] * 3
    texts = [x["late"][0]["text"] for x in found]
    assert texts == ["mart.rates does not exist" + more for more in ("", ". It is trying again", "")]
    assert ["expected" in x["late"][0] for x in found] == [False, True, False]


def test_waiting_for_a_run_that_is_only_slow_is_no_problem():
    def report(day, end, status="ok"):
        wait = span(2, "wait", 1, end, kind="wait", step="report/wait", status=status)
        wait["after"] = [{"trace": good(day)["summary"]["id"], "span": f"{6:016x}", "why": "data"}]
        return night(day, [wait], end, name="report", status=status)

    usual = [run for day in range(5) for run in (good(day), report(day, 27))]
    waits = report(5, 300, "running")
    del waits["spans"][0]["end"], waits["spans"][1]["end"], waits["spans"][1]["after"]
    assert problems(*usual, going(5, 300, orders=400), waits, now=5 * DAY + 300) == []
    (problem,) = problems(*usual, waits, now=5 * DAY + 300)
    assert problem["text"] == "wait waits for raw.orders, which has not come"


def test_runs_that_someone_asked_for_are_never_late():
    asked = [good(day) for day in range(5)]
    for run in asked:
        run["summary"]["trigger"]["kind"] = "backfill"
    assert late(*asked, now=6 * DAY) == []


def test_what_failed_will_not_come_by_itself():
    failed = bad(5, "Got 2 results, configured to fail if != 0", failing=5, failures=2)
    found = late(*[good(day) for day in range(5)], failed, now=5 * DAY + 60)
    assert {x["node"] for x in found} == {"mart.sales", "board"}
    assert all("expected" not in x and x["sure"] == "known" for x in found)
    assert found[0]["text"] == "raw.orders has 2 rows without amount"


def test_a_pipeline_that_did_not_start_is_missed_but_not_on_its_days_off():
    weekdays = [good(day) for day in range(11) if (START + timedelta(days=day)).weekday() < 5]
    assert late(*weekdays, now=11 * DAY + 3600) == []
    assert (START + timedelta(days=11)).weekday() == 5
    found = late(*weekdays, now=13 * DAY + 3600)
    assert found[0]["text"] == "sales should have started 60 min ago"
    assert "expected" not in found[0]


def test_a_pipeline_that_stopped_long_ago_is_due_at_its_next_turn():
    day = 86400.0
    weekdays = Habit([day * n for n in range(1, 20) if n % 7 not in (5, 6)])
    assert weekdays.next(day * 18) == day * 21
    assert weekdays.next(day * 60) == day * 61


def warned(day, rows):
    run = good(day)
    run["spans"][4] |= {"failures": rows} | ({"warned": True} if rows else {})
    return run


def test_a_test_that_only_warns_says_what_it_let_through_and_since_when():
    runs = [warned(day, rows) for day, rows in enumerate([2, 0, 5, 13])]
    [found] = answers(*runs)[1]["warnings"]
    assert (found["node"], found["text"]) == ("silver.orders", "13 rows without amount")
    assert found["since"][:10] == "2026-12-03"
    assert [r["rows"] for r in found["runs"]] == [2, 0, 5, 13]
    assert answers(*runs, warned(4, 0))[1]["warnings"] == []


def test_what_was_built_on_rows_a_test_warns_of_holds_them_too():
    after = [night(2, [span(2, "sales", 0, 5, writes=["mart.sales"])], 5, name="extra")]
    on = {"from": "silver.orders"}
    found = answers(good(0), warned(1, 5))[1]["carried"]
    assert found == [{"node": "board", **on}, {"node": "mart.sales", **on}]
    late = warned(1, 5)
    late["spans"] = late["spans"][:5]  # The mart was not built that night, so it has none of them.
    assert answers(good(0), late)[1]["carried"] == []
    assert answers(good(0), late, *after)[1]["carried"] == found


def test_yesterdays_figures_do_not_hold_the_thin_rows_of_today():
    """Where a failure left them as they were. A run tells its times finer than an answer does."""

    def thin(run, day):
        load = run["spans"][1]
        load |= {"rows": 8 if day == 8 else 100, "start": load["start"].replace("+", ".000700+")}
        return run

    before = [thin(good(day), day) for day in range(8)]
    for tonight, holds in ((good(8), ["board", "mart.sales", "silver.orders"]), (bad(8, "a zero"), [])):
        found = answers(*before, thin(tonight, 8))[1]
        assert [c["node"] for c in found["counts"]] == ["raw.orders"]
        assert [c["node"] for c in found["carried"]] == holds


def test_hidden_names_do_not_change_what_is_over():
    """What is cut from the name of a step is what tells it apart, from its tries and from other steps."""
    hidden = {"sensitivity": "secret"}
    tables = TABLES | {"dash:superset:1": hidden, "customers": hidden, "suppliers": hidden, "task": hidden}

    def tried(day, name, *states):
        task = {"kind": "task", "status": states[-1], "step": f"{name}/move"}
        spans = [span(2, "move", 0, 900, **task)]
        for n, state in enumerate(states, 1):
            about = {"kind": "attempt", "status": state, "step": f"{name}/move/try {n}"}
            spans.append(span(2 + n, f"try {n}", n * 60, n * 60 + 50, parent=2, **about))
        return night(day, spans, 900, name=name, status=states[-1])

    second = tried(0, "load_customers", "failed", "ok")
    later = [tried(0, "load_customers", "failed"), tried(1, "load_suppliers", "ok")]
    for clearance in ("secret", "internal"):
        _, found = answers(second, now=9 * DAY, clearance=clearance, tables=tables)
        assert [bool(p["times"][0].get("over")) for p in found["problems"]] == [True], clearance
        shown, found = answers(*later, now=9 * DAY, clearance=clearance, tables=tables)
        assert [bool(p["times"][0].get("over")) for p in found["problems"]] == [False], clearance
    assert "customers" not in json.dumps(shown) and shown[0]["spans"][1]["kind"] == "task"


def test_a_run_says_the_same_as_the_problem_it_ran_into():
    said = "Timed out: https://files.example/{}"
    loads = [
        span(n, f"load {at}", 0, n, kind="task", status="failed", status_reason=said.format(at))
        for n, at in ((2, "orders"), (3, "rates"))
    ]
    runs = [night(0, loads, 3, status="failed")]
    (problem,) = problems(*runs)
    assert problem["text"] == runs[0]["summary"]["cause"]["text"] == "files.example did not answer"
    assert {c["text"] for c in runs[0]["analysis"]["causes"]} == {problem["text"]}
