"""Rows a test refuses: found by its rule in the table as it is now, and nothing closed or personal told."""

import json

import pytest
from test_asking import asked  # noqa: F401
from test_values import Shop

from pipeops import record
from pipeops.audience import names_to_cut
from pipeops.refusing import NotTold, refused
from pipeops.values import Trail

VISITS = "shop.main.visits"
RAW = """
    create table raw.stores (code varchar);
    insert into raw.stores values ('NL-1'), ('BE-1');
    create table raw.visits (id int, day date, store varchar, kind varchar, minutes int, email varchar);
    insert into raw.visits values
        (1, '2026-12-01', 'NL-1', 'shop', 10, 'ada@example.com'), (2, '2026-12-02', null, 'shop', 5, null),
        (3, '2026-12-02', null, 'web', -4, 'bob@example.com'), (4, '2026-12-03', 'XX-9', 'fair', 90, null),
        (5, '2026-12-03', 'XX-9', 'shop', 8, 'ada@example.com'), (5, '2026-12-04', 'BE-1', 'shop', 8, null)
"""


@pytest.fixture
def shop(tmp_path):
    built = {
        "stores": "select code from shop.raw.stores",
        "visits": "select id, day, store, kind, minutes, email from shop.raw.visits",
    }
    return Shop(tmp_path, RAW, built, {"visits": "id", "stores": "code"})


def add(shop, kind, column=None, name="a_test", asks=(), where=None, on="visits", **told):
    about = {"name": kind, "kwargs": told | ({"column_name": column} if column else {})}
    nodes = [*(f"model.{t}" for t in asks), f"model.{on}"]
    shop.project.tests.append({
        "name": name, "test_metadata": about, "column_name": column, "attached_node": f"model.{on}",
        "depends_on": {"nodes": nodes}, "config": {"where": where},
    })  # fmt: skip


def rows(shop, name="a_test", clearance="secret", skip=0):
    trail = Trail(shop.project, shop.graph, shop.ask, clearance)
    found = refused(trail, VISITS, name, names_to_cut(shop.graph, clearance), skip)
    out = zip(found.hits, found.beside, found.times, strict=True)
    return [(dict(h.row)["id"], *beside.values(), *([n] if n > 1 else [])) for h, beside, n in out]


@pytest.mark.parametrize(
    ("kind", "column", "told", "expected"),
    [
        ("not_null", "store", {}, [("3",), ("2",)]),
        ("unique", "id", {}, [("5", 2)]),
        ("unique", "minutes", {}, [("5", "8", 2)]),
        ("unique", "store", {}, [("5", "XX-9"), ("4", "XX-9")]),
        ("accepted_values", "kind", {"values": ["shop", "web"]}, [("4", "fair")]),
        ("accepted_values", "minutes", {"values": [10, 5, 8], "quote": False}, [("4", "90"), ("3", "-4")]),
        ("relationships", "store", {"asks": ["stores"], "field": "code"}, [("5", "XX-9"), ("4", "XX-9")]),
        ("accepted_range", "minutes", {"min_value": 0, "max_value": 60}, [("4", "90"), ("3", "-4")]),
        ("expression_is_true", None, {"expression": "minutes > 0 or kind = 'fair'"}, [("3", "web", "-4")]),
        ("expression_is_true", "minutes", {"expression": ">= 0"}, [("3", "-4")]),
        ("unique_combination_of_columns", None, {"combination_of_columns": ["day", "kind"]}, []),
        ("unique_combination", None, {"columns": ["store", "minutes"], "where": "id > 3"}, []),
        ("unique_combination", None, {"columns": ["day", "store"]}, [("3", "2026-12-02", None),
                                                                    ("2", "2026-12-02", None),
                                                                    ("5", "2026-12-03", "XX-9"),
                                                                    ("4", "2026-12-03", "XX-9")]),
        ("not_null", "store", {"where": "day > '2026-12-02' or id = 2"}, [("2",)]),
    ],
)  # fmt: skip
def test_each_rule_gives_the_rows_it_refuses(shop, kind, column, told, expected):
    add(shop, kind, column, **told)
    assert rows(shop) == expected


def test_a_row_that_lost_its_name_is_known_by_what_else_is_in_it(shop):
    shop.db.execute("update main.visits set id = null where id in (1, 3, 4)")
    add(shop, "not_null", "id")
    assert rows(shop) == [(None, "2026-12-01", "NL-1", "shop"), (None, "2026-12-02", None, "web"),
                          (None, "2026-12-03", "XX-9", "fair")]  # fmt: skip
    assert not any("email" in sql for sql in shop.asked)


def test_rows_with_the_same_key_are_followed_by_what_the_test_is_about(shop):
    shop.db.execute("insert into main.visits values (4, '2026-12-03', 'YY-8', 'fair', 90, null)")
    add(shop, "relationships", "store", asks=["stores"], field="code")
    trail = Trail(shop.project, shop.graph, shop.ask, "secret")
    values = []
    for hit in refused(trail, VISITS, "a_test", None).hits:
        found = Trail(shop.project, shop.graph, shop.ask, "secret")
        values.append(found.follow_row(hit.table, hit.column, hit.key, None, hit.value)["asked"]["value"])
    assert sorted(values) == ["XX-9", "XX-9", "YY-8"]


def test_a_few_at_a_time_and_how_many_there_are(shop):
    shop.db.execute(
        "insert into main.visits select i, '2026-12-05', null, 'shop', 1, null from range(10, 40) r(i)"
    )
    add(shop, "not_null", "store")
    first, last = rows(shop), rows(shop, skip=30)
    assert (len(first), first[0], last) == (10, ("39",), [("3",), ("2",)])
    trail = Trail(shop.project, shop.graph, shop.ask, "secret")
    assert refused(trail, VISITS, "a_test", None).all == 32


@pytest.mark.parametrize(
    "test",
    [
        {"kind": "not_null", "column": "email"},
        {"kind": "unique", "column": "store", "where": "email like 'ada%'"},
        {"kind": "not_null", "column": "store", "where": "id in (select id from raw.visits)"},
        {"kind": "not_null", "column": "store", "where": "day > '{{ var('since') }}'"},
        {"kind": "not_null", "column": "store", "where": "cast(visits as varchar) like '%ada%'"},
        {"kind": "not_null", "column": "store", "where": "true) or (true"},
        {"kind": "expression_is_true", "expression": "length(email) > 3"},
        {"kind": "expression_is_true", "expression": "count(*) > 3"},
        {"kind": "accepted_range", "column": "minutes", "min_value": "length(email)"},
        {"kind": "somebody_elses", "column": "store"},
    ],
)
def test_personal_columns_other_tables_and_unknown_rules_tell_nothing(shop, test):
    add(shop, **test)
    with pytest.raises(NotTold):
        rows(shop)
    assert not shop.asked


def test_what_is_closed_answers_like_what_does_not_exist(shop):
    add(shop, "relationships", "store", name="to_stores", asks=["stores"], field="code")
    add(shop, "not_null", "store", name="stores_not_null")
    assert rows(shop, "to_stores", "internal")
    for level in ("confidential", "secret"):
        shop.graph.nodes["shop.main.stores"]["sensitivity"] = level
        with pytest.raises(NotTold):
            rows(shop, "to_stores", "internal")
        assert rows(shop, "to_stores")
    shop.graph.nodes["shop.raw.stores"]["sensitivity"] = "secret"
    with pytest.raises(NotTold):  # Its own name would confirm that of the hidden table.
        rows(shop, "stores_not_null", "internal")
    assert rows(shop, "[withheld]_not_null", "internal")
    shop.graph.nodes[VISITS]["sensitivity"] = "confidential"
    before = len(shop.asked)
    for name in ("[withheld]_not_null", "nope"):
        with pytest.raises(NotTold):
            rows(shop, name, "internal")
    assert len(shop.asked) == before


def test_a_refused_row_can_be_followed_and_is_on_record(asked, shop):  # noqa: F811
    add(shop, "not_null", "store")
    question = {"in": VISITS, "refused": "a_test"}
    status, found = asked(question)
    assert (status, found["all"], found["rows"][0]["row"]) == (200, 2, {"id": "3"})
    _, followed = asked({"hit": found["rows"][0]["hit"]})
    assert (followed["column"], followed["row"]) == ("store", {"id": "3"})
    steps = json.loads(next((asked.args.out.parent / "shop/values").glob("*.json")).read_text())["steps"]
    assert steps[-1]["table"] == "shop.raw.visits"
    [seen, _] = record.read(asked.args.log)[0]
    assert (seen["did"], seen["table"], seen["test"], seen["rows"]) == ("rows", VISITS, "a_test", 2)

    shown = asked(question | {"refused": "nope"})
    shop.graph.nodes[VISITS]["sensitivity"] = "secret"
    assert asked(question) == shown == (409, {"error": "These rows can't be shown"})
    for skip in (-1, 100, "1", True, None):
        assert asked(question | {"skip": skip}) == (409, {"error": "That is not a question"})
