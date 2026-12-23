"""Totals that a chart adds up: found only when that can hardly be chance, and followed through every row."""

from decimal import Decimal

import pytest
import test_asking
from test_values import Shop

from pipeops import values
from pipeops.adding import adds_up
from pipeops.finding import find_totals
from pipeops.graph import ConfigError
from pipeops.values import Over, TooMany, Trail

RAW = """
create table raw.sales as select i as id, date '2026-10-26' + cast(i % 40 as integer) as day,
  ['NL', 'BE', 'DE'][1 + i % 3] as country,
  cast(100 + (i * 7919) % 90007 / 100.0 as decimal(12, 2)) as amount,
  'c' || i % 11 as customer from range(400) t(i);
"""
BUILT = {
    "sales": "select id, day, country, amount, customer from shop.raw.sales",
    "daily": """select day, country, sum(amount) as revenue, count(*) as sold, avg(amount) as usual,
        count(distinct customer) as buyers, sum(amount) / count(*) as each,
        coalesce(sum(amount), 0) * 2 as double,
        max(amount) as largest, sum(sum(amount)) over (order by day, country) as so_far
      from shop.main.sales group by 1, 2""",
    "copy": "with d as (select * from shop.main.daily) select day, country, revenue, buyers from d",
}
DAILY = "shop.main.daily"

# The canvas served with a small warehouse behind it.
shop, asked = test_asking.shop, test_asking.asked


@pytest.fixture
def sold(tmp_path):
    made = Shop(
        tmp_path, RAW, BUILT, {"sales": "id", "daily": ["day", "country"], "copy": ["day", "country"]}
    )
    for item in made.project.items.values():
        item["primary_key"] = made.keys.get(item["name"]) if item["resource_type"] == "model" else None
    return made


def trail(at, clearance="secret"):
    return Trail(at.project, at.graph, at.ask, clearance)


def total(at, where, column="revenue"):
    [(found,)] = at.db.execute(f"select sum({column}) from main.daily where {where}").fetchall()
    return found


def found(at, typed, within=DAILY, clearance="secret"):
    hits = find_totals(trail(at, clearance), str(typed), within).hits
    return [(h.column, dict(h.row), h.over.first, h.over.last) for h in hits]


def test_only_amounts_and_counts_are_added_up(sold):
    adding = {c for c in sold.project.columns[DAILY] if adds_up(sold.project, DAILY, c)}
    assert adding == {"revenue", "sold", "double"}
    assert adds_up(sold.project, "shop.main.copy", "revenue")
    assert not adds_up(sold.project, "shop.main.copy", "buyers")
    assert adds_up(sold.project, "shop.main.sales", "amount")  # Because daily does so.
    assert not adds_up(sold.project, "shop.raw.sales", "id")


@pytest.mark.parametrize(
    ("where", "row", "first", "last"),
    [
        ("country = 'NL'", {"country": "NL"}, "2026-10-26", "2026-12-04"),
        ("true", {}, "2026-10-26", "2026-12-04"),
        ("day >= '2026-11-28'", {}, "2026-11-28", "2026-12-04"),
        ("day >= '2026-11-10' and country = 'BE'", {"country": "BE"}, "2026-11-10", "2026-12-04"),
        ("month(day) = 11", {}, "2026-11-01", "2026-11-30"),
        ("day between '2026-11-09' and '2026-11-15'", {}, "2026-11-09", "2026-11-15"),
    ],
)
def test_a_total_is_found_with_its_days(sold, where, row, first, last):
    assert ("revenue", row, first, last) in found(sold, total(sold, where))


def test_a_total_that_can_be_chance_is_not_told(sold):
    few = find_totals(trail(sold), "44", DAILY)
    assert (few.hits, few.vague, few.summed) == ([], True, True)
    assert found(sold, total(sold, "true", "usual")) == []
    assert found(sold, total(sold, "true") + Decimal("0.07")) == []


def test_nothing_personal_or_hidden_is_added_up(sold):
    typed = total(sold, "country = 'NL'")
    columns = {c["name"]: c for c in sold.graph.nodes[DAILY]["columns"]}
    columns["country"]["pii"] = True
    assert found(sold, typed) == []
    with pytest.raises(ConfigError, match="personal"):
        trail(sold).follow_total(DAILY, "revenue", {"country": "NL"}, Over())
    del columns["country"]["pii"]
    columns["revenue"]["pii"] = True
    assert found(sold, typed) == []
    del columns["revenue"]["pii"]
    sold.graph.nodes[DAILY]["sensitivity"] = "secret"
    assert found(sold, typed, clearance="internal") == []
    with pytest.raises(ConfigError, match="above"):
        trail(sold, "internal").follow_total(DAILY, "revenue", {}, Over())


def test_every_row_of_a_total_is_followed_and_a_small_fault_is_there(sold, monkeypatch):
    sold.db.execute("update main.sales set amount = amount + 1 where id = 111")
    over = Over("day", "2026-10-26", "2026-12-04")
    answer = trail(sold).follow_total(DAILY, "revenue", {"country": "NL"}, over)
    assert Decimal(answer["asked"]["value"]) == total(sold, "country = 'NL'")
    assert answer["asked"]["over"] == {
        "rows": 40, "column": "day", "from": "2026-10-26", "to": "2026-12-04"
    }  # fmt: skip
    daily, sales, raw = answer["steps"]
    assert [len(s["cells"]) for s in answer["steps"]] == [40, 134, 134]
    assert [c["row"]["id"] for c in sales["cells"] if c["check"] == "different"] == ["111"]
    assert sum(c["check"] == "different" for c in daily["cells"]) == 1
    assert not any("partly" in s for s in answer["steps"])

    monkeypatch.setattr(values, "MOST_ADDED", 60)
    monkeypatch.setattr(values, "FEWEST", 1)
    cut = trail(sold).follow_total(DAILY, "revenue", {"country": "NL"}, over)
    assert [s.get("partly") for s in cut["steps"]] == [None, True, True]
    monkeypatch.setattr(values, "MOST_ADDED", 30)
    with pytest.raises(TooMany):
        trail(sold).follow_total(DAILY, "revenue", {"country": "NL"}, over)


def test_a_total_is_asked_for_and_kept(asked, shop):
    net = {"text": "31.50", "in": "board"}
    status, first = asked(net)
    assert (status, first["summed"], first["hits"][0]["over"]) == (200, True, {})
    _, kept = asked({"hit": first["hits"][0]["hit"]})
    assert (kept["value"], kept["over"], kept["row"]) == ("31.50", {"rows": 2}, {})
    assert asked({"beside": kept["id"]})[0] == 409
    assert asked({"text": "26.25"})[1]["summed"] is False
    assert asked({"text": "26.25", "sums": True})[1]["hits"] == []
    assert asked({"text": "1", "sums": "yes"})[0] == 409
