"""Which answers of an agent used figures that were wrong at the time."""

import json
from datetime import timedelta

from conftest import NOW as START
from conftest import make_graph
from test_metrics import CUSTOMERS, SHOP, layer, simple

from pipeops import metrics, replies
from pipeops.carried import Flaw

ORDERS = "db.shop.orders"


def asked(hours, *names, turn=None, **more):
    at = (START + timedelta(hours=hours)).isoformat()
    return {"called_at": at, "metrics": [*names], "invocation_id": turn, "arguments": {}, **more}


def wrong(tmp_path, flaws, *calls, written=None):
    found = layer(
        simple("revenue", "sum", "price", label="Revenue"), simple("signups", "count", "id", CUSTOMERS)
    )
    graph = make_graph({at: {} for at in SHOP.values()} | {"consumer:agent": {"stage": "output"}}, [])
    metrics.show(graph, "consumer:agent", found.values(), "yaml")
    path = tmp_path / "answers.jsonl"
    path.write_text("\n".join(map(json.dumps, calls)))
    [said] = replies.wrong(graph, replies.collect([path], graph), flaws, written or {})
    return said["given"], [one["metrics"] for one in said["last"]]


def test_an_answer_is_wrong_from_when_it_broke_until_it_was_put_right(tmp_path):
    hour = START.timestamp() + 3600
    calls = [asked(h, "revenue", "signups") for h in (0.5, 1.5, 2.5)]
    lasts, over = Flaw(ORDERS, since=hour), Flaw(ORDERS, since=hour, until=hour + 3600)
    written = {ORDERS: [hour, hour + 3600]}
    assert wrong(tmp_path, [lasts], *calls) == (3, [["Revenue"], ["Revenue"]])
    assert wrong(tmp_path, [over], *calls, written=written) == (3, [["Revenue"]])


def test_a_missing_day_only_spoils_answers_about_it(tmp_path):
    day = START.date()
    flaw = Flaw(ORDERS, lacks=frozenset([START.replace(hour=0).isoformat()]))
    before = {"start_date": "2020-01-01", "end_date": str(day - timedelta(days=1))}
    around = {"start_date": "2020-01-01", "end_date": str(day)}
    calls = asked(30, "revenue", arguments=before), asked(31, "revenue", arguments=around)
    assert wrong(tmp_path, [flaw], *calls) == (2, [["Revenue"]])
    # that day was not over yet
    assert wrong(tmp_path, [flaw], asked(1, "revenue")) == (1, [])


def test_calls_for_one_question_are_one_answer_and_those_that_failed_are_none(tmp_path):
    calls = [
        asked(1, "revenue", turn="a", error="no metric named that"), asked(2, "revenue", turn="b"),
        asked(2.1, "signups", turn="b"), asked(3, "unheard_of"),
    ]  # fmt: skip
    assert wrong(tmp_path, [Flaw(ORDERS), Flaw("db.shop.customers")], *calls) == (1, [["Revenue", "signups"]])


def test_an_answer_from_a_table_that_dbt_built_without_data_is_wrong(tmp_path):
    hour = START.timestamp() + 3600
    for lacks in (["all", "some"], ["some"], ["then"]):
        flaw = Flaw(ORDERS, since=hour, until=hour + 3600, lacks=frozenset(lacks))
        calls = [asked(h, "revenue") for h in (0.5, 1.5, 2.5)]
        written = {ORDERS: [hour, hour + 3600]}
        assert wrong(tmp_path, [flaw], *calls, written=written) == (3, [["Revenue"]])
