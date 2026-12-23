"""Numbers asked for on the canvas: found by what someone sees, and nothing personal or hidden on the way."""

import json
import sys
import threading
import urllib.error
import urllib.request
from argparse import Namespace
from contextlib import nullcontext
from decimal import Decimal
from http.server import ThreadingHTTPServer

import pytest
from test_values import Shop

from pipeops import cli, live, record, warehouse
from pipeops.asking import Asking
from pipeops.finding import find, ranges, words
from pipeops.graph import ConfigError
from pipeops.values import Trail
from pipeops.warehouse import CannotAsk

DAILY, ORDERS, CUSTOMERS = "shop.main.daily", "shop.main.orders", "shop.main.customers"


@pytest.fixture
def shop(tmp_path):
    shop = Shop(tmp_path)
    for at in ("board", "report", "page"):
        shop.graph.nodes[at] = {"id": at, "name": at, "columns": [], "sensitivity": "internal"}
    shop.graph.link(DAILY, "board", ["dbt"])
    shop.graph.link(ORDERS, "report", ["dbt"])
    shop.graph.link("report", "page", ["dbt"])
    return shop


def places(shop, typed, within=None, column=None, clearance="secret"):
    found = find(Trail(shop.project, shop.graph, shop.ask, clearance), typed, within, column)
    return [(h.table.split(".")[-1], h.column, *dict(h.row).values()) for h in found.hits]


@pytest.mark.parametrize(
    ("typed", "low", "high"),
    [
        ("10,599.03", "10599.025", "10599.035"),
        ("€ 10.599,03", "10599.025", "10599.035"),
        ("(12)", "-12.5", "-11.5"),
        ("1.2M", "1150000", "1250000"),
    ],
)
def test_a_number_is_read_as_it_was_rounded(typed, low, high):
    assert ranges(typed) == [(Decimal(low), Decimal(high))]


def test_a_number_that_can_be_read_in_two_ways_is():
    assert [round(high) for _, high in ranges("10.599")] == [11, 10600]
    assert len(ranges("12.5%")) == 2
    assert [ranges(t) for t in ("", "20 Dec", "2026-12-20", "1.2.3", "10,59,03")] == [[]] * 5


def test_a_day_is_looked_for_as_it_is_stored():
    assert words("20 Dec NL") == ["-12-20", "nl"]
    assert words("mei 3rd") == ["-05-03"]
    assert words("december") == ["december"]


def test_a_number_somebody_saw_is_found_in_the_tables_behind_what_people_see(shop):
    assert places(shop, "26.25") == [("daily", "net", "NL")]
    assert places(shop, "26") == [("daily", "net", "NL")]
    assert places(shop, "20.75") == [("daily", "largest", "NL"), ("orders", "amount", "2")]
    assert places(shop, "20.75", "board") == [("daily", "largest", "NL")]
    assert places(shop, "20.75", "page") == [("orders", "amount", "2")]
    assert places(shop, "4.75") == []  # Only in a table that no report reads.


def test_a_row_of_a_column_is_found_by_its_name_or_picked_from_the_last_ones(shop):
    assert places(shop, "", DAILY, "net") == [("daily", "net", "NL"), ("daily", "net", "BE")]
    assert places(shop, "nl", DAILY, "net") == [("daily", "net", "NL")]
    assert places(shop, "2", ORDERS, "amount") == [("orders", "amount", "2")]
    assert places(shop, "2", ORDERS) == [("orders", "*", "2")]
    assert places(shop, "", DAILY) == []


def test_a_guess_at_a_personal_value_is_not_confirmed(shop):
    shop.graph.nodes[DAILY]["columns"][1]["pii"] = True
    assert shop.graph.nodes[DAILY]["columns"][1]["name"] == "net"
    assert places(shop, "26.25") == places(shop, "26.25", DAILY) == places(shop, "26.25", DAILY, "net") == []
    assert places(shop, "ada@example.com", CUSTOMERS) == []
    assert not any("email" in sql.split("order by")[0].split("where")[-1] for sql in shop.asked)


def test_a_hidden_table_answers_like_one_that_does_not_exist(shop):
    shop.graph.nodes[DAILY]["sensitivity"] = "secret"
    assert places(shop, "26.25", clearance="internal") == []
    hidden, unknown = (places(shop, "26.25", at, clearance="internal") for at in (DAILY, "shop.main.nope"))
    assert hidden == unknown == places(shop, "26.25", "board", clearance="internal") == []


def test_a_table_that_gives_no_answer_is_counted(shop):
    shop.db.execute("drop table main.orders")
    found = find(Trail(shop.project, shop.graph, shop.ask, "secret"), "20.75")
    assert (len(found.hits), found.silent) == (1, 1)


def test_without_a_catalog_the_warehouse_tells_which_columns_hold_numbers(shop):
    shop.project.types.clear()
    assert places(shop, "26.25") == [("daily", "net", "NL")]


@pytest.fixture
def asked(shop, tmp_path, monkeypatch):
    """The canvas served with a warehouse behind it."""
    monkeypatch.setattr(warehouse, "connect", lambda *_: nullcontext(shop.ask))
    args = Namespace(
        out=tmp_path / "out/shop.json", log=tmp_path / "log.jsonl", page=tmp_path, platform="shop",
        audience="internal", warehouse="postgresql://", repo=None,
    )  # fmt: skip
    args.asking = Asking(args)
    args.asking.learn(shop.graph, shop.project, [], set())
    server = ThreadingHTTPServer(("127.0.0.1", 0), live._handler(args))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(question, **headers):
        headers = {"Content-Type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}
        at = f"http://127.0.0.1:{server.server_port}/graphs/shop/ask"
        try:
            body = json.dumps(question).encode()
            with urllib.request.urlopen(urllib.request.Request(at, body, headers)) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    ask.args = args
    yield ask
    server.shutdown()


def test_an_answer_is_kept_once_and_on_record(asked):
    status, found = asked({"text": "26.25", "in": "board"})
    [hit] = found["hits"]
    assert (status, hit["column"], hit["row"]) == (200, "net", {"country": "NL"})
    assert not asked.args.log.exists()

    _, first = asked({"hit": hit["hit"]})
    assert (first["value"], first["through"]) == ("26.25", "board")
    _, again = asked({"hit": asked({"text": "26.25", "in": "board"})[1]["hits"][0]["hit"]})
    listed = json.loads((asked.args.out.parent / "shop/values.json").read_text())["values"]
    assert [v["id"] for v in listed] == [first["id"]] == [again["id"]]
    assert [e["column"] for e in record.read(asked.args.log)[0]] == ["net", "net"]


def test_the_reason_for_no_answer_stays_on_this_machine(asked, shop, capsys, monkeypatch):
    def too_dear(_):
        raise warehouse.TooDear("daily would bill a lot")

    [hit] = asked({"text": "26.25"})[1]["hits"]
    shop.graph.nodes[DAILY]["sensitivity"] = "secret"
    hidden = asked(hit)
    shop.graph.nodes[DAILY]["sensitivity"] = "internal"
    shop.db.execute("delete from main.daily")
    assert hidden == asked(hit) == (409, {"error": "That row is gone"})
    shop.db.execute("drop table main.daily")
    assert asked(hit) == (409, {"error": "The warehouse gave no answer"})
    assert asked({"text": "26.25", "in": DAILY}) == asked(hit)
    monkeypatch.setattr(shop, "ask", too_dear)
    assert asked(hit) == (409, {"error": "This would cost more than one question may"})
    assert asked({"text": 5})[0] == asked({"hit": "made-up"})[0] == 409
    assert "daily" in capsys.readouterr().err


def test_another_site_cannot_ask(asked):
    assert asked({"text": "1"}, Origin="http://elsewhere.example")[0] == 403
    assert asked({"text": "1"}, Origin="http://elsewhere.example", Host="elsewhere.example")[0] == 403
    assert asked({"text": "1"}, Content_Type="text/plain")[0] == 403


def test_a_warehouse_that_can_never_answer_is_refused_at_the_start(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "psycopg", None)
    with pytest.raises(ConfigError, match="needs psycopg"):
        cli._try_out("postgresql://localhost/shop")
    with pytest.raises(ConfigError, match="only these"):
        cli._try_out("mysql://localhost/shop")

    def down(url, seconds):
        raise CannotAsk("connection refused")

    monkeypatch.setattr(warehouse, "connect", down)
    cli._try_out("postgresql://localhost/shop")  # It may be back before anyone asks.
    assert "does not answer yet: connection refused" in capsys.readouterr().err
