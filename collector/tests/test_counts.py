"""Nights with known row counts, and which of them have to look odd."""

import pytest
from test_analysis import TABLES, answers, night, span

from pipeops.counts import DAY, Table
from pipeops.dbt import rows_written
from pipeops.replay import Step

SWINGS = [1000, 5000, 1200, 7000, 900, 4000, 2500, 6100, 1300, 3300, 1000, 5200]
BUILT = TABLES | {"silver.orders": {**TABLES["silver.orders"], "materialized": "table"}}


def run(day, loaded, built):
    return night(day, [
        span(2, "load orders", 0, 10, kind="load", writes=["raw.orders"], rows=loaded),
        span(4, "orders", 10, 20, 2, writes=["silver.orders"], rows=built),
    ], 20)  # fmt: skip


def odd(loaded, built=None):
    """The day, the table, what is usual and what that follows of every odd count, and how it stands now."""
    counts = zip(loaded, built or [n // 2 for n in loaded], strict=True)
    seen, found = answers(*(run(day, *n) for day, n in enumerate(counts)), tables=BUILT)
    return [
        (day, next(s["writes"][0] for s in t["spans"] if s["id"] == c["span"]), c["usual"], c.get("follows"))
        for day, t in enumerate(seen)
        for c in t["analysis"].get("changes", [])
        if c["what"] == "rows"
    ], found["counts"]


def test_only_the_table_where_it_began_is_marked():
    marked, now = odd([1000, 1010, 990, 1000, 1020, 1005, 1000, 995, 100])
    assert marked == [(8, "raw.orders", 1000, None)]
    assert [(c["node"], c["rows"], c["usual"], c["since"][:10]) for c in now] == [
        ("raw.orders", 100, 1000, "2026-12-09")
    ]


def test_a_model_that_loses_a_fifth_shows_though_its_source_swings():
    built = [n // 2 for n in SWINGS]
    built[-1] = int(built[-1] * 0.8)
    assert odd(SWINGS, built)[0] == [(11, "silver.orders", 2599, "raw.orders")]


def test_quiet_weekends_are_usual():
    week = [1000, 1030, 980, 1010, 1000, 120, 95]
    assert odd([*week, *week, *week, *week]) == ([], [])


@pytest.mark.parametrize("a_day", [2, 4, 24])
def test_a_table_written_often_has_quiet_weekends_too(a_day):
    hours = range(0, 24 * 28, 24 // a_day)
    rows = [(300 if h // 24 % 7 > 4 else 1000) + h * 7 % 31 for h in hours]
    rows[-1 - a_day] = 100
    writes = [Step(str(i), {"rows": n}, None, i * DAY / a_day, None, None) for i, n in enumerate(rows)]
    odd = Table("orders", writes).odd
    assert [int(at) for at in odd] == [len(rows) - 1 - a_day]


def test_a_model_need_not_change_with_its_source():
    assert odd([1000] * 9 + [40000], [500] * 10)[0] == [(9, "raw.orders", 1000, None)]


def test_after_an_odd_night_the_next_good_one_is_not_odd_and_the_next_odd_one_is():
    marked, now = odd([*[1000] * 8, 90000, 1000, 1000, 90000, 1000])
    assert [day for day, *_ in marked] == [8, 11]
    assert now == []


def test_what_stays_is_usual_after_four_nights():
    marked, now = odd([*[1000] * 8, *[300] * 7])
    assert [day for day, *_ in marked] == [8, 9, 10, 11]
    assert now == []


def test_a_few_counts_are_not_enough_to_judge():
    assert odd([1000, 1000, 1000, 5]) == ([], [])


@pytest.mark.parametrize(
    ("built", "since", "usual"), [([0, 0], 1, None), ([7, 0], 2, 7), ([0, 7], None, None)]
)
def test_a_table_that_was_built_empty(built, since, usual):
    _, now = odd([10, 10], built)
    found = [(c["node"], c["rows"], c["since"][:10], c.get("usual")) for c in now]
    assert found == ([("silver.orders", 0, f"2026-12-{since:02}", usual)] if since else [])


@pytest.mark.parametrize(
    ("said", "rows"),
    [
        ({"code": "SELECT", "rows_affected": 0}, 0),
        ({"code": "CREATE TABLE", "rows_affected": 1}, 1),
        ({"code": "CREATE VIEW", "rows_affected": 0}, None),
        ({"code": "CREATE VIEW", "rows_affected": -1}, None),
        ({"code": "SUCCESS", "rows_affected": 1}, None),  # Snowflake, for a table of any size
        ({"code": "SUCCESS", "rows_affected": 950}, 950),
        ({"_message": "SUCCESS", "rows_affected": 0}, None),
        ({}, None),
    ],
)
def test_the_rows_dbt_reports(said, rows):
    assert rows_written({"adapter_response": said}) == rows


@pytest.mark.parametrize(
    ("again", "rebuilt", "holds"),
    [
        (1000, [], ["board", "mart.sales", "silver.orders"]),
        (1000, ["silver.orders"], ["board", "mart.sales"]),
        (1000, ["silver.orders", "mart.sales"], []),
        (102, [], []),  # As thin as before.
        (3, [], []),  # It fetches only what is new, so the first rows are still there.
    ],
)
def test_what_was_built_on_a_thin_load_says_so_until_it_is_built_again(again, rebuilt, holds):
    """The run is started again from its load on, once everything is built on the first rows it brought."""
    chain = ["silver.orders", "mart.sales"]
    first = [span(3 + n, at, 10 + n, 11 + n, writes=[at]) for n, at in enumerate(chain)]
    second = [span(7 + n, at, 40 + n, 41 + n, writes=[at]) for n, at in enumerate(rebuilt)]
    load = {"kind": "load", "writes": ["raw.orders"]}
    twice = [span(2, "load", 0, 5, rows=100, **load), span(6, "load", 30, 35, rows=again, **load)]
    _, found = answers(night(0, [*twice, *first, *second], 60))
    assert [c["node"] for c in found["carried"]] == holds
    assert all((c["from"], c["rows"], c["now"]) == ("raw.orders", 100, 1000) for c in found["carried"])


def test_how_many_rows_a_closed_table_got_shows_nowhere_else():
    load = {"kind": "load", "writes": ["raw.orders"]}
    closed = TABLES | {"raw.orders": {"stage": "raw", "sensitivity": "secret"}}
    for clearance, says in (("secret", True), ("internal", False)):
        thin, more = span(2, "load", 0, 5, rows=100, **load), span(6, "load", 30, 35, rows=1000, **load)
        built = span(3, "orders", 10, 11, writes=["silver.orders"])
        _, found = answers(night(0, [thin, built, more], 60), tables=closed, clearance=clearance)
        assert bool(found["carried"]) == bool(found["again"]) == says
