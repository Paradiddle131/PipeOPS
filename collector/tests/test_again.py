"""Two pipelines that run every day, what goes wrong with them, and what has to run again after that."""

import gc
import re
from datetime import UTC, datetime, timedelta

import pytest
from conftest import make_graph

from pipeops.analysis import Analysis
from pipeops.answers import add_answers
from pipeops.traces import summarise

FIRST = datetime(2026, 12, 1, 5, tzinfo=UTC)
FILE = "gs://out/sales/<date>.csv"
TABLES = {
    "raw.orders": {"stage": "raw", "kind": "table", "columns": [{"name": "amount"}]},
    "silver.orders": {"stage": "silver", "materialized": "table", "columns": [{"name": "amount"}]},
    "mart.sales": {"materialized": "table"},
    "mart.report": {"materialized": "table"},
    FILE: {"stage": "output", "kind": "dataset"},
}
LINKS = [("raw.orders", "silver.orders"), ("silver.orders", "mart.sales"), ("mart.sales", "mart.report")]
LINKS += [("mart.report", FILE)]
# Each with what it writes and the ones it comes after.
SHOP = {"load": ("raw.orders",), "build": ("silver.orders", "load"), "test": (None, "build")}
SHOP |= {"publish": ("mart.sales", "test")}
REPORT = {"wait": (None,), "report": ("mart.report", "wait"), "send": (FILE, "report")}
KINDS = {"load": "load", "test": "test", "wait": "wait"}


def run(name, tasks, day, hour, broke=None, why=None, by="schedule", **more):
    """One task after the other, ten minutes each. All that come after the one that `broke` don't run."""
    begin, number = FIRST + timedelta(days=day, hours=hour), day * 1000 + sum(map(ord, name))
    at = (begin + timedelta(minutes=10 * n) for n in range(9))
    ids = {task: f"{n:016x}" for n, task in enumerate(tasks, 2)}
    about = {"tool": "airflow", "seen_by": ["airflow"]}
    status, spans, start = "ok", [], next(at)
    for task, (table, *after) in tasks.items():
        status = "ok" if status == "ok" and task != broke else "failed" if status == "ok" else "blocked"
        end = start if status == "blocked" else next(at)
        span = {
            "id": ids[task], "parent": "1" * 16, "name": task, "step": f"{name}/{task}", "status": status,
            "kind": KINDS.get(task, "task"), **about,
            "after": [{"span": ids[a], "why": "order"} for a in after],
        }  # fmt: skip
        if status != "blocked":
            span |= {"start": start.isoformat(), "end": end.isoformat()}
        if status == "failed":
            span |= {"status_reason": why or "It broke", "failures": 1}
        span |= {"writes": [table]} if table else {"checks": ["silver.orders"]} if task == "test" else {}
        if task == "wait":
            shop, last = sum(map(ord, "shop")), f"{len(SHOP) + 1:016x}"
            span["after"] = [{"trace": f"{day * 1000 + shop:032x}", "span": last, "why": "order"}]
        spans.append(span)
        start = end
    date = f"{begin:%Y-%m-%d}"
    root = {
        "id": "1" * 16, "name": name, "step": name, "kind": "pipeline", "start": begin.isoformat(),
        "end": start.isoformat(), "status": "ok" if status == "ok" else "failed", **about,
        "attributes": {"airflow.dag_run.run_id": f"{by}__{date}T00:00:00+00:00"},
    }  # fmt: skip
    top = {"id": f"{number:032x}", "trigger": {"kind": by}, "data_from": f"{date}T00:00:00+00:00"}
    return summarise(top | more, [root, *spans])


def shop(day, broke=None, why=None, **more):
    return run("shop", SHOP, day, 0, broke, why, **more)


def report(day, broke=None, why=None, **more):
    return run("report", REPORT, day, 1, broke, why, **more)


def advice(*runs, tables=TABLES):
    """Every plan as `pipeline how from days`, one line per step."""
    graph = make_graph({at: {"kind": "model"} | about for at, about in tables.items()}, LINKS)
    graph.column_edges = {("raw.orders", "amount", "silver.orders", "amount", "identity")}
    runs = sorted(runs, key=lambda r: r["summary"]["start"])
    return add_answers(runs, graph, FIRST + timedelta(days=60))["again"]


def lines(plan):
    return [
        " ".join([s["pipeline"], s["how"], *s.get("from", []), *(p[8:10] for p in s.get("periods", []))])
        for s in plan["steps"]
    ]


GOOD = [r for day in range(8) for r in (shop(day), report(day))]
NULLS = "Got 1 result, configured to fail if != 0"


def test_bad_data_is_loaded_again_and_all_that_waits_for_it_follows():
    (plan,) = advice(*GOOD, shop(8, "test", NULLS), report(8, "wait", "It took too long"))
    assert plan["first"] == "fix"
    assert lines(plan) == ["shop again load 09", "report again wait 09"]
    assert plan["steps"][0]["commands"] == [
        "airflow tasks clear shop --start-date 2026-12-09 --end-date 2026-12-09"
        " --task-regex load --downstream"
    ]
    assert plan["steps"][0]["tables"] == ["mart.sales", "raw.orders", "silver.orders"]


def test_a_step_that_broke_by_itself_is_where_to_begin():
    (plan,) = advice(*GOOD, shop(8, "publish", "server closed the connection unexpectedly"))
    assert lines(plan) == ["shop again publish 09"]


def test_the_pipeline_that_brought_bad_data_begins():
    """Here the test is the reader's, and the run that loaded the rows went well."""
    checks = {
        "test": (None,),
        **{k: v for k, v in REPORT.items() if k != "wait"},
        "report": ("mart.report", "test"),
    }
    runs = [r for day in range(8) for r in (shop(day), run("report", checks, day, 1))]
    (plan,) = advice(*runs, shop(8), run("report", checks, 8, 1, "test", NULLS))
    assert lines(plan) == ["shop again load 09", "report again test 09"]


def test_a_table_whose_code_took_a_column_away_is_built_again_before_what_reads_it():
    """Taking the change back does not bring the column back by itself."""
    runs = [make(day) for day in range(4) for make in (shop, report)]
    runs[-1] = report(3, "report", 'column "total" does not exist')
    for n, night in enumerate(runs[::2]):
        publish = next(s for s in night["spans"] if s["name"] == "publish")
        publish["attributes"] = {"dbt.code": "b" if n == 3 else "a"}
    (plan,) = advice(*runs)
    assert plan["first"] == "fix"
    assert lines(plan) == ["shop again publish 04", "report again report 04"]

    pipeline, _, build, *_ = runs[-1]["spans"]  # Airflow tries again, but the column is still gone.
    pipeline["status"] = "running"
    del pipeline["end"]
    runs[-1]["spans"].append(build | {"id": "a" * 16, "parent": build["id"], "kind": "attempt"})
    build |= {"status": "queued"}
    runs[-1] = summarise(
        {k: runs[-1]["summary"][k] for k in ("id", "trigger", "data_from")}, runs[-1]["spans"]
    )
    (plan,) = advice(*runs)
    assert lines(plan) == ["shop again publish 04", "report wait report 04"]
    repaired = run("shop", SHOP, 3, 3, by="manual", id="f" * 32)
    assert advice(*runs, repaired) == []


def loaded(day, rows, *again):
    """A good run of the shop with as many rows, and what of it was done again after the report."""
    first = shop(day)
    for number, task in enumerate(again, 20):
        old = next(s for s in first["spans"] if s["name"] == task)
        times = {
            k: (datetime.fromisoformat(old[k]) + timedelta(hours=2)).isoformat() for k in ("start", "end")
        }
        first["spans"].append(old | times | {"id": f"{number:016x}", "rows": 1000} | {"after": []})
    next(s for s in first["spans"] if s["name"] == "load")["rows"] = rows
    return first


def test_a_thin_load_begins_with_what_brings_the_rows():
    days = [r for day in range(9) for r in (loaded(day, 1000), report(day))]
    (plan,) = advice(*days, loaded(9, 100), report(9))
    assert plan["for"] == [{"rows": "raw.orders"}] and plan["first"] == "fix"
    assert lines(plan) == ["shop again load 10", "report again report 10"]


def test_a_load_that_is_done_does_not_come_again_by_itself():
    going = loaded(9, 100)
    going["summary"]["status"] = going["spans"][0]["status"] = going["spans"][-1]["status"] = "running"
    (plan,) = advice(*(loaded(day, 1000) for day in range(9)), going)
    assert lines(plan) == ["shop again load 10"]


def test_a_reader_that_is_still_trying_comes_after_what_it_reads():
    days = [r for day in range(9) for r in (loaded(day, 1000), report(day))]
    trying = report(9)
    trying["summary"]["status"] = trying["spans"][0]["status"] = "running"
    for span, status in zip(trying["spans"][2:], ("running", "queued"), strict=True):
        span["status"] = status
    (plan,) = advice(*days, loaded(9, 100), trying)
    assert lines(plan) == ["shop again load 10", "report wait report 10"]


def test_what_was_built_before_a_load_was_repeated_is_built_again():
    (plan,) = advice(loaded(0, 100, "load", "build"), report(0))
    assert plan["for"] == [{"rows": "raw.orders"}] and "first" not in plan
    assert lines(plan) == ["shop again publish 01", "report again report 01"]
    assert (
        advice(loaded(0, 100, "load", "build", "publish"), report(0))[0]["steps"][0]["pipeline"] == "report"
    )
    assert advice(loaded(0, 1000), report(0)) == []


def test_what_a_later_run_made_up_for_stays_out():
    lost = "server closed the connection unexpectedly"
    assert advice(*GOOD[:4], shop(2, "publish", lost), *GOOD[6:]) == []
    # A day of raw data is only brought by its own run.
    assert (
        advice(*GOOD, shop(8, "load", lost), shop(9), shop(10))[0]["steps"][0]["periods"][0][:10]
        == "2026-12-09"
    )


def test_days_that_never_ran_come_in_one_command_before_what_reads_them():
    days = [r for day in (*range(8), 10, 11) for r in (shop(day), report(day))]
    (plan,) = advice(*days)
    assert [f"{w}" for w in plan["for"]] == ["{'gap': 'report'}", "{'gap': 'shop'}"]
    assert lines(plan) == ["shop fill 09 10", "report fill 09 10"]
    assert plan["steps"][0]["commands"] == [
        "airflow backfill create --dag-id shop --from-date 2026-12-09 --to-date 2026-12-10"
    ]


def test_what_was_built_without_the_missing_day_is_built_and_sent_again():
    runs = [*GOOD, shop(8, "load", "Connection timed out"), report(8), shop(9), report(9)]
    (plan,) = advice(*runs)
    assert lines(plan) == ["shop again load 09", "report again report 09"]
    assert plan["steps"][1]["sent"] == [FILE]
    # Tables that are built anew only need the last run.
    whole = {**TABLES, FILE: {"stage": "output", "kind": "model"}}
    whole["mart.report"] = {"materialized": "incremental"}
    (plan,) = advice(*runs, tables=whole)
    assert lines(plan) == ["shop again load 09", "report again report 10"]
    assert plan["steps"][1]["incremental"] == ["mart.report"]


@pytest.mark.parametrize("by", ["event", "manual"])
def test_a_run_without_a_date_is_named_to_the_api(by):
    """The name of a run by hand holds a time, also when Airflow gave the run no date to find it by."""
    runs = [shop(day, by=by) for day in range(8)] + [shop(8, "load", "Connection timed out", by=by)]
    ((command,),) = [s["commands"] for s in advice(*runs)[0]["steps"]]
    assert "/dags/shop/clearTaskInstances" in command
    assert re.search(rf'"dag_run_id": "{by}__2026-12-09', command)


def test_a_task_whose_name_is_part_of_an_earlier_one_is_named_in_full():
    """Airflow 3 clears every task with `load` in its name, so also the one before it."""
    tasks = {"preload": (None,), **SHOP, "load": ("raw.orders", "preload")}
    runs = [run("shop", tasks, day, 0) for day in range(8)]
    (plan,) = advice(*runs, run("shop", tasks, 8, 0, "load", "Connection timed out"))
    (command,) = plan["steps"][0]["commands"]
    assert command.startswith("curl -X POST $AIRFLOW_URL/api/v2/dags/shop/clearTaskInstances")
    assert '"start_date": "2026-12-09T00:00:00+00:00"' in command
    assert '"task_ids": ["load"], "include_downstream": true' in command


def test_airflow_2_has_other_commands():
    def older(day, *broke):
        ran = shop(day, *broke)
        next(s for s in ran["spans"] if s["kind"] == "pipeline")["attributes"]["airflow.version"] = "2"
        return ran

    days = [older(day) for day in (*range(8), 10)]
    (gap,) = advice(*days)
    assert gap["steps"][0]["commands"] == [
        "airflow dags backfill --start-date 2026-12-09 --end-date 2026-12-10 shop"
    ]
    (plan,) = advice(*days[:8], older(8, "load", "Connection timed out"))
    assert plan["steps"][0]["commands"] == [
        "airflow tasks clear shop --start-date 2026-12-09 --end-date 2026-12-09"
        " --task-regex '^(load)$' --downstream"
    ]


def test_nothing_of_an_earlier_look_stays_in_memory():
    """`pipeops live` does this for weeks."""
    assert advice(*GOOD, shop(8, "test", NULLS), report(8, "wait", "It took too long"))
    gc.collect()
    assert not [o for o in gc.get_objects() if isinstance(o, Analysis)]
