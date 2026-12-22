"""Which change broke a run: not the last merge, but one that runs took up and that reaches what failed."""

from datetime import timedelta

import pytest
from conftest import make_graph
from test_analysis import LINKS, START, TABLES, bad, good

from pipeops.answers import add_answers
from pipeops.suspects import Suspects

FAILED = {"failing": 5, "failures": 2}
MESSAGE = "Got 2 results, configured to fail if != 0"


def landed(name, day, columns=("*",), node="silver.orders", **touch):
    at = (START + timedelta(days=day)).isoformat()
    touch = {"node": node, "how": "query", "sure": "known", "columns": list(columns), **touch}
    return {"id": name, "commit": name, "state": "merged", "at": at, "touches": [touch]}


def with_code(run, code):
    for s in run["spans"]:
        if s.get("writes") == ["silver.orders"]:
            s["attributes"] = {"dbt.code": code}
    return run


def cause(changes, codes, *runs):
    graph = make_graph({at: {"sensitivity": "public", **about} for at, about in TABLES.items()}, LINKS)
    graph.column_edges = {("raw.orders", "amount", "silver.orders", "amount", "identity")}
    versions = {
        (c["commit"], "silver.orders"): (*codes[c["commit"]], c["at"])
        for c in changes
        if c["commit"] in codes
    }
    said = add_answers(list(runs), graph, START, Suspects(changes, versions, graph))
    (found,) = runs[-1]["analysis"]["causes"]
    assert said["problems"][0].get("changes") == found.get("changes")
    return found


def test_the_change_that_runs_took_up_is_named_and_not_the_last_one():
    changes = [landed("one", 0.5, ["amount"]), landed("two", 1.5, ["amount"])]
    codes = {"one": ("a", "b"), "two": ("b", "c")}
    found = cause(changes, codes, good(0), good(1), with_code(bad(2, MESSAGE, **FAILED), "b"))
    assert (found["node"], found["kind"], found["changes"]) == ("silver.orders", "code", ["one"])


def test_a_release_can_carry_several_and_end_with_one_that_changes_no_data():
    changes = [landed("one", 0.5, ["amount"]), landed("two", 0.6, ["rate"]), landed("three", 0.7, ["amount"])]
    codes = {"one": ("a", "b"), "two": ("b", "c"), "three": ("c", "d")}
    quiet = {**landed("four", 0.8), "touches": []}
    codes["four"] = ("d", "e")
    found = cause([*changes, quiet], codes, good(0), with_code(bad(1, MESSAGE, **FAILED), "e"))
    assert found["changes"] == ["three", "one"]


@pytest.mark.parametrize("columns", [["rate"], None])
def test_a_change_to_another_column_leaves_the_data_to_blame(columns):
    changes = [landed("one", 0.5, columns)] if columns else [{**landed("one", 0.5), "touches": []}]
    found = cause(changes, {"one": ("a", "b")}, good(0), with_code(bad(1, MESSAGE, **FAILED), "b"))
    assert (found["node"], found["kind"]) == ("raw.orders", "data")
    assert "changes" not in found


def test_code_that_is_on_no_branch_is_still_blamed_but_no_change_is():
    run = with_code(bad(3, MESSAGE, **FAILED), "by hand")
    found = cause([landed("one", 0.5, ["amount"])], {"one": ("0", "a")}, good(1), good(2), run)
    assert found["kind"] == "code" and "changes" not in found


def test_on_the_second_bad_night_it_is_still_the_same_change():
    changes = [landed("one", 0.5, ["amount"])]
    bads = [with_code(bad(day, MESSAGE, **FAILED), "b") for day in (1, 2)]
    assert cause(changes, {"one": ("a", "b")}, good(0), *bads)["changes"] == ["one"]


def test_a_load_without_a_code_goes_by_the_time():
    changes = [landed("old", 0.5, node="raw.orders", how="load", sure="likely")]
    changes += [landed("new", 1.5, node="raw.orders", how="load", sure="likely")]
    found = cause(changes, {}, good(0), good(1), bad(2, MESSAGE, **FAILED))
    assert (found["node"], found["changes"]) == ("raw.orders", ["new"])
