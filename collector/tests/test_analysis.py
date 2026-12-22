"""Nights with a known cause, and what the analysis has to make of them."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import make_graph

from pipeops.answers import add_answers
from pipeops.audience import for_audience, traces_for_audience
from pipeops.traces import summarise

START = datetime(2026, 12, 1, 5, tzinfo=UTC)
TABLES = {
    "raw.orders": {"stage": "raw", "columns": [{"name": "amount"}]},
    "raw.rates": {"stage": "raw", "columns": [{"name": "rate"}]},
    "silver.orders": {"stage": "silver", "columns": [{"name": "amount"}, {"name": "rate"}]},
    "mart.sales": {},
    "board": {"stage": "consumer"},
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


def night(day, spans, end, name="sales", status="ok", begin=0):
    pipeline = {"kind": "pipeline", "step": name, "status": status}
    spans = [span(1, name, begin, end, parent=None, **pipeline), *spans]
    for s in spans:
        for key in ("start", "end", "queued_at"):
            if key in s:
                s[key] = (START + timedelta(days=day, seconds=s[key])).isoformat()
    number = sum(map(ord, name)) * 1000 + day
    return summarise({"id": f"{number:032x}"}, spans)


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


@pytest.fixture
def last():
    """The answers for the last run, with the graph an audience sees."""

    def last(*runs, clearance="secret", tables=TABLES):
        tables = {at: {"sensitivity": "public"} | about for at, about in tables.items()}
        graph = make_graph(tables, LINKS)
        for node in graph.nodes.values():
            node.setdefault("sensitivity_inherited", "public")
        graph.column_edges = {
            ("raw.orders", "amount", "silver.orders", "amount", "identity"),
            ("raw.rates", "rate", "silver.orders", "rate", "identity"),
        }
        seen = traces_for_audience(list(runs), graph, clearance)
        add_answers(seen, for_audience(graph, clearance))
        return seen[-1]["analysis"]

    return last


def test_a_failed_test_leads_back_to_the_table_the_column_came_from(last):
    found = last(good(0), bad(1, "Got 2 results, configured to fail if != 0", failing=5, failures=2))
    (cause,) = found["causes"]
    assert (cause["node"], cause["kind"], cause["sure"]) == ("raw.orders", "data", "likely")
    assert cause["text"] == "raw.orders has 2 rows without amount"
    assert found["held_up"] == ["mart.sales", "board"]


def test_changed_code_is_blamed_before_the_data(last):
    changed = {"attributes": {"dbt.code": "b"}}
    (cause,) = last(good(0), good(1), bad(2, 'column "total" does not exist', **changed))["causes"]
    assert (cause["node"], cause["kind"], cause["sure"]) == ("silver.orders", "code", "known")


def test_a_second_try_that_only_adds_rows_is_not_changed_code(last):
    run = bad(2, "Got 1 result, configured to fail if != 0", failing=5, failures=1)
    run["spans"].append(run["spans"][3] | {"id": f"{9:016x}", "attributes": {"dbt.code": "adds rows"}})
    (cause,) = last(good(0), good(1), run)["causes"]
    assert (cause["node"], cause["kind"]) == ("raw.orders", "data")


def test_the_reason_may_be_deep_inside_a_task_or_only_in_its_log(last):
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


def test_without_anything_to_go_on_it_says_it_is_a_guess(last):
    (cause,) = last(good(0), bad(1, "something odd"))["causes"]
    assert (cause["node"], cause["kind"], cause["sure"]) == ("silver.orders", "unknown", "guess")


def test_a_slow_step_counts_only_for_what_it_added(last):
    usual = [good(day) for day in range(4)]
    assert "changes" not in last(*usual, good(4))
    assert "changes" not in last(*usual, good(4, rates=9)), "the other load took longer anyway"
    (change,) = last(*usual, good(4, rates=30))["changes"]
    assert (change["what"], change["usual"], change["now"], change["added_s"]) == ("slower", 4, 30, 20)
    assert "changes" not in last(good(0), good(1, rates=30)), "one earlier run is not a habit"


def test_the_slow_path_covers_the_run_and_goes_through_what_it_waited_for(last):
    wait = span(2, "wait for sales", 5, 27, kind="wait", step="report/wait")
    wait["after"] = [{"trace": good(0)["summary"]["id"], "span": f"{1:016x}", "why": "data"}]
    build = span(3, "build", 30, 40, 2, step="report/build", queued_at=27)
    parts = last(good(0), night(0, [wait, build], 40, name="report", begin=5))["slow_path"]
    assert [p["end"] for p in parts[:-1]] == [p["start"] for p in parts[1:]]
    assert parts[-1] == {"span": f"{3:016x}", "start": parts[-1]["start"], "end": parts[-1]["end"]}
    assert parts[-2]["why"] == "queue"
    assert parts[1]["trace"] == good(0)["summary"]["id"]


def test_a_lost_start_does_not_stop_the_answers(last):
    run = good(0)
    del run["spans"][1]["start"]
    assert last(run)["slow_path"]


def test_a_cause_the_audience_may_not_see_leaves_no_trace(last):
    tables = TABLES | {"silver.orders": {"stage": "silver", "sensitivity": "secret"}}
    run = bad(1, "silver.orders is broken")
    found = last(good(0), run, clearance="internal", tables=tables)
    assert [c["text"] for c in found["causes"]] == ["sales failed"]
    assert "orders" not in str(found["causes"])
