"""Two days next to each other. Rows are taken away on purpose, and the table that misses them is named."""

import json
from argparse import Namespace
from contextlib import nullcontext
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from test_values import Shop

from pipeops import warehouse
from pipeops.asking import Asking, Refused
from pipeops.comparing import NoOtherDay, compare
from pipeops.output import keep_values, write_value
from pipeops.values import Trail

RAW = """
create table raw.sales as select * from (values
  ('a1', 7, timestamptz '2026-12-13 09:00:00+00', 5.00, 'paid', 1),
  ('b1', 7, timestamptz '2026-12-19 09:00:00+00', 10.25, 'paid', 1),
  ('b2', 8, timestamptz '2026-12-19 23:30:00+00', 20.00, 'paid', 1),
  ('b3', 7, timestamptz '2026-12-19 10:00:00+00', 30.00, 'open', 1),
  ('c1', 7, timestamptz '2026-12-20 00:10:00+00', 40.00, 'paid', 1),
  ('c1', 7, timestamptz '2026-12-20 00:10:00+00', 41.00, 'paid', 2),
  ('c2', 8, timestamptz '2026-12-20 12:00:00+00', 50.00, 'paid', 1),
  ('c3', 8, timestamptz '2026-12-20 13:00:00+00', 60.00, 'open', 1))
  t(id, buyer, moment, amount, state, load);
create table raw.buyers as select * from (values (7, 'NL', 'ada@example.com'), (8, 'BE', 'bo@example.com'))
  t(id, country, email);
"""
BUILT = {
    "sales": """
      with ranked as (select *, row_number() over (partition by id order by load desc) as newest
        from shop.raw.sales)
      select id, buyer, cast(moment at time zone 'UTC' as date) as sold_on, amount, state
      from ranked where newest = 1""",
    "buyers": "select id, country, email from shop.raw.buyers",
    "daily": """
      with days as (select distinct sold_on as day from shop.main.sales),
      paid as (select sold_on, sum(amount) as money, count(*) as sales, avg(amount) as mean
        from shop.main.sales where state = 'paid' group by sold_on)
      select d.day, coalesce(p.money, 0) as money, p.sales, p.mean
      from days d left join paid p on p.sold_on = d.day""",
    "lands": """
      select s.sold_on || b.country as id, s.sold_on as day, b.country, count(*) as sales
      from shop.main.sales s join shop.main.buyers b on b.id = s.buyer group by 2, 3""",
}
KEYS = {"sales": "id", "buyers": "id", "daily": "day", "lands": "id"}
DAILY, SALES, LANDED = "shop.main.daily", "shop.main.sales", "shop.raw.sales"


@pytest.fixture
def shop(tmp_path):
    shop = Shop(tmp_path, RAW, BUILT, KEYS)
    shop.project.items["shop.main.lands"]["primary_key"] = ["day", "country"]
    return shop


def beside(shop, column="money", days=None, table=DAILY, clearance="secret", day="2026-12-20", **more):
    now, then = (Trail(shop.project, shop.graph, shop.ask, clearance) for _ in "12")
    now.follow(table, column, {"day": day, **more})
    return compare(now, then, days)


def build(shop, name):
    shop.db.execute(f"create or replace table main.{name} as {BUILT[name]}")


def parted(found):
    return {
        (i["how"], i["table"].split(".", 1)[1]): (i["rows"], i.get("adds"))
        for i in found["parted"]
        if "rows" in i
    }


def test_two_days_are_put_side_by_side_and_what_they_are_made_of_adds_up(shop):
    found = beside(shop)
    assert (found["row"], found["value"], found["not_known"]) == ({"day": "2026-12-19"}, "30.25", [])
    assert parted(found) == {
        ("came_in", "raw.sales"): ([3, 3], ["151", "60.25"]),
        ("left_out", "main.daily"): ([1, 1], ["-60", "-30"]),
    }  # 91 and 30.25
    [left] = [i for i in found["parted"] if i["how"] == "left_out"]
    assert left["cells"] == [{"row": {"id": "c3"}, "value": "60.0"}]
    assert found["steps"][0] == {
        "table": SALES, "column": "amount", "rows": [2, 2], "into": [[DAILY, "money"]],
        "totals": ["91", "30.25"]
    }  # fmt: skip


def test_it_can_be_the_same_day_of_the_week_before(shop):
    assert beside(shop, days=7)["value"] == "5.00"
    with pytest.raises(NoOtherDay):
        beside(shop, days=7, day="2026-12-19")
    with pytest.raises(NoOtherDay):
        beside(shop, day="2026-12-13")


def test_fewer_rows_at_the_source_are_not_called_lost(shop):
    shop.db.execute("delete from raw.sales where id = 'c2'")
    for name in ("sales", "daily"):
        build(shop, name)
    assert parted(beside(shop)) == {
        ("came_in", "raw.sales"): ([2, 3], ["101", "60.25"]),
        ("left_out", "main.daily"): ([1, 1], ["-60", "-30"]),
    }


def test_rows_that_never_reached_a_table_are_named(shop):
    shop.db.execute("delete from main.sales where id = 'c2'")
    build(shop, "daily")
    found = beside(shop)
    assert parted(found)["lost", "main.sales"] == ([1, 0], ["-50", "0"])
    assert parted(found)["came_in", "raw.sales"] == ([3, 3], ["151", "60.25"])
    [lost] = [i for i in found["parted"] if i["how"] == "lost"]
    assert (lost["from"], lost["cells"]) == (LANDED, [{"row": {"id": "c2"}, "value": "50.0"}])


def test_a_whole_day_that_got_lost_is_found_too(shop):
    shop.db.execute("delete from main.sales where id in ('c1', 'c2')")
    build(shop, "daily")
    found = beside(shop)
    assert found["steps"][0]["rows"] == [0, 2]
    assert parted(found)["lost", "main.sales"] == ([2, 0], ["-91", "0"])


def test_a_row_used_twice_and_a_table_not_built_again_are_told_apart(shop):
    shop.db.execute("insert into main.sales select * from main.sales where id = 'c2'")
    before = beside(shop)
    assert [i["adds"] for i in before["parted"] if i["how"] == "not_built"] == [["-50", "0"]]
    build(shop, "daily")
    assert beside(shop)["not_known"] == []
    found = parted(beside(shop))
    assert found["repeated", "main.daily"] == ([1, 0], ["50", "0"])
    assert "not_built" not in {how for how, _ in found}


def test_a_join_that_finds_nothing_loses_rows_nobody_can_place(shop):
    """The country is in the other table, so only the day of such a row is known."""
    at = {"table": "shop.main.lands", "column": "sales", "country": "NL"}
    assert beside(shop, **at)["not_known"] == []
    shop.db.execute("delete from main.buyers where id = 8")
    build(shop, "lands")
    [lost] = [i for i in beside(shop, **at)["parted"] if i["how"] == "lost"]
    assert (lost["rows"], lost["wider"], "adds" in lost) == ([2, 1], True, False)
    assert {c["row"]["id"] for c in lost["cells"]} == {"c2", "c3"}


def test_the_customer_of_an_order_does_not_count_as_a_second_order(shop):
    shop.db.execute("update raw.sales set buyer = 7")
    for name in ("sales", "lands"):
        build(shop, name)
    found = beside(shop, "sales", table="shop.main.lands", country="NL")
    assert {i["how"] for i in found["parted"]} == {"came_in"}


def test_an_average_is_compared_without_saying_what_a_row_adds(shop):
    [came, left] = beside(shop, "mean")["parted"]
    assert (came["rows"], left["rows"]) == ([3, 3], [1, 1])
    assert "adds" not in came and "adds" not in left


def test_rows_that_were_not_all_followed_are_not_counted(shop, monkeypatch):
    monkeypatch.setattr("pipeops.values.SHOWN", 1)
    monkeypatch.setattr("pipeops.values.FEWEST", 1)
    found = beside(shop, "mean")
    assert [step["rows"] for step in found["steps"]] == [[2, 2]]
    assert parted(found) == {("left_out", "main.daily"): ([1, 1], None)}
    assert found["not_known"]


def test_where_the_day_cannot_be_followed_it_says_not_known(shop):
    """The day of a sale is that of the last one so far, which no single row of `raw.sales` tells."""
    late = "cast(max(moment) over (order by moment) at time zone 'UTC' as date) as sold_on"
    shop.project.items[SALES]["compiled_code"] = BUILT["sales"].replace(
        "cast(moment at time zone 'UTC' as date) as sold_on", late
    )
    found = beside(shop)
    assert found["not_known"] == [{"table": SALES, "from": LANDED}]
    assert parted(found)["left_out", "main.daily"] == ([1, 1], ["-60", "-30"])


def test_nothing_personal_or_hidden_is_told(shop):
    shop.graph.nodes[SALES]["columns"][0]["pii"] = True  # The id.
    shop.db.execute("delete from main.sales where id = 'c2'")
    build(shop, "daily")
    told = json.dumps(beside(shop)["parted"])
    assert "c2" not in told and "c3" not in told
    assert '"rows": [1, 0]' in told

    shop.graph.nodes[LANDED]["sensitivity"] = "secret"
    found = beside(shop, clearance="internal")
    assert "raw.sales" not in json.dumps(found)


def test_a_comparison_goes_when_what_it_shows_becomes_personal(shop, tmp_path):
    now, then = (Trail(shop.project, shop.graph, shop.ask, "internal") for _ in "12")
    found = now.follow(DAILY, "money", {"day": "2026-12-20"})
    found["against"] = compare(now, then, None)
    at, head = tmp_path / "shop", ("shop", datetime(2026, 12, 22, tzinfo=UTC), "internal")
    path = write_value(at, found, *head)
    keep_values(at, shop.graph, *head)
    assert path.exists()
    shop.graph.nodes[SALES]["columns"][0]["pii"] = True
    keep_values(at, shop.graph, *head)
    assert not path.exists()


def test_the_canvas_can_ask_for_it(shop, tmp_path, monkeypatch):
    monkeypatch.setattr(warehouse, "connect", lambda *_: nullcontext(shop.ask))
    args = Namespace(
        out=tmp_path / "shop.json", log=tmp_path / "log.jsonl", platform="shop", audience="internal",
        warehouse="", repo=None,
    )  # fmt: skip
    asking = Asking(args)
    asking.learn(shop.graph, shop.project, [], set())
    [hit] = asking.answer({"text": "91"})["hits"]
    first = asking.answer(hit)["id"]
    for _ in "12":
        assert asking.answer({"beside": first})["id"] == first
    doc, listed = (
        json.loads((tmp_path / f"shop/{n}.json").read_text()) for n in (f"values/{first}", "values")
    )
    assert [v["value"] for v in listed["values"]] == ["91.00", "30.25"]
    assert doc["against"]["id"] == listed["values"][1]["id"]
    with pytest.raises(Refused, match="no such number"):
        asking.answer({"beside": first, "days": 7} | {"beside": doc["against"]["id"]})
    for question in ({"beside": "../../x"}, {"beside": first, "days": 3}):
        with pytest.raises(Refused):
            asking.answer(question)


def test_rows_with_two_factors_count_once():
    from pipeops.values import _product

    parts = {("t", "pieces", "1"): Decimal(6), ("t", "price", "1"): Decimal(6)}
    assert _product(parts, Decimal(6)) and not _product(parts, Decimal(12))
