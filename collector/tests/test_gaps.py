from datetime import UTC, datetime, timedelta

import pytest

from pipeops.gaps import find_gaps
from pipeops.graph import Graph, day_in

GRAPH = Graph(
    nodes={
        "raw.orders": {"id": "raw.orders", "kind": "table", "stage": "raw"},
        "gold.sales": {"id": "gold.sales", "kind": "model", "stage": "mart", "materialized": "table"},
        "gold.log": {"id": "gold.log", "kind": "model", "stage": "mart", "materialized": "incremental"},
        "gold.hidden": {"id": "gold.hidden", "kind": "table", "stage": "mart", "restricted": True},
        "gs://out/<date>.csv": {"id": "gs://out/<date>.csv", "kind": "dataset", "stage": "output"},
        "gs://out/all.csv": {"id": "gs://out/all.csv", "kind": "dataset", "stage": "output"},
    }
)
FIRST = datetime(2026, 11, 2, tzinfo=UTC)  # A Monday.


def gaps(traces):
    return find_gaps([t["summary"] for t in traces], GRAPH)


def run(at, status="ok", name="shop", tables=tuple(GRAPH.nodes)):
    wrote = [{"node": node, "span": "", "status": status} for node in tables]
    return {"summary": {"name": name, "data_from": at.isoformat(), "tables": wrote}}


def days(*numbers, **about):
    return [run(FIRST + timedelta(days=n), **about) for n in numbers]


HOLE = (0, 1, 2, *range(4, 12))  # The first Thursday never ran.


def left_out(traces):
    return [[at[5:10] for at in gap["none"]] for gap in gaps(traces)]


def lacking(traces):
    return {t["node"]: [at[5:10] for at in t["lacks"]] for g in gaps(traces) for t in g["tables"]}


def test_only_what_each_run_adds_to_still_lacks_a_day_that_never_ran():
    traces = days(*HOLE)
    assert left_out(traces) == [["11-05"]]
    assert lacking(traces) == {"raw.orders": ["11-05"], "gs://out/<date>.csv": ["11-05"]}


def test_a_failed_day_is_lacking_until_it_is_run_again():
    failed = days(0, 1, 2, 4, 5) + days(3, status="failed")
    assert left_out(failed) == [[]]
    assert lacking(failed)["raw.orders"] == ["11-05"]
    assert gaps(failed + days(3)) == []


def test_a_table_is_not_blamed_for_days_before_it_was_there_or_that_do_not_mention_it():
    old = days(*HOLE[:5], tables=["gold.sales"])
    assert left_out(old + days(*HOLE[5:])) == [["11-05"]]
    assert lacking(old + days(*HOLE[5:])) == {}
    assert lacking(days(0, 1, 2, 4, 5) + days(3, tables=["gold.sales"])) == {}


def test_a_run_for_no_known_day_may_have_brought_it():
    by_hand = run(FIRST)
    del by_hand["summary"]["data_from"]
    assert lacking([*days(*HOLE), by_hand]) == {}


@pytest.mark.parametrize(
    "numbers",
    [
        (0, 1, 7, 8),  # too few
        (0, 1, 2, 3, 4, 7, 8, 9, 10, 11),  # never at the weekend
        (0, 7, 14, 21, 22, 23, 24, 25, 26),  # once a week at first
        (0, 3, 4, 9, 11, 17, 18),  # whenever someone asks
    ],
)
def test_nothing_is_missing_that_was_not_promised(numbers):
    assert gaps(days(*numbers)) == []


def test_months_and_hours():
    months = [run(datetime(2026, m, 1, tzinfo=UTC)) for m in (1, 2, 3, 5, 6, 7)]
    assert left_out(months) == [["04-01"]]
    hours = [run(FIRST + timedelta(hours=h)) for h in range(48) if h != 30]
    gap = gaps(hours)[0]
    assert (gap["every"], gap["none"]) == ("hour", ["2026-11-03T06:00:00+00:00"])


def test_a_day_is_not_missing_when_the_clock_changes():
    local = [timedelta(days=n, hours=n >= 3) for n in range(7)]
    assert gaps([run(FIRST + at) for at in local]) == []


@pytest.mark.parametrize(
    "name, day",
    [
        ("gcs__landing__returns_2026-12-10.jsonl__1797962678026793__da52d22c", "2026-12-10T00:00:00Z"),
        ("manual__2026-12-22T18:04:38+00:00", None),
        ("from_2026-12-01_to_2026-12-05", None),
        ("returns_20260231.jsonl", None),
    ],
)
def test_a_file_name_says_which_day_it_is_about(name, day):
    assert day_in(name) == day
