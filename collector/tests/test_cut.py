"""Tables that dbt built with --empty or --sample ran well, but must not look as good as others."""

import copy
import json

import pytest
from conftest import EXAMPLE, NOW

from pipeops import cli, dbt

RESULTS = json.loads((EXAMPLE / "dbt/run_results.json").read_text())
NODES = json.loads((EXAMPLE / "dbt/manifest.json").read_text())["nodes"]
SAMPLE = (
    "(select * from \\1 where day >= '2026-12-20T12:31:50.05+00:00' and day < '2026-12-23T12:31:50.05+00:00')"
)


def built(day, sql=None, only=(), **args):
    """The example's run on that day of December. `sql` changes the SQL as dbt 2 does, which says no more."""
    doc = json.loads(json.dumps(RESULTS).replace("2026-12-22T", f"2026-12-{day}T"))
    doc["metadata"]["invocation_id"] = f"{day}" * 16
    doc["args"] = {"which": "build", **args}
    doc["results"] = [r for r in doc["results"] if not only or r["unique_id"].split(".")[2] in only]
    for result in doc["results"]:
        result |= {"status": "pass" if result["unique_id"].startswith("test.") else "success"}
        if sql and (node := NODES.get(result["unique_id"])) and (parents := node["depends_on"]["nodes"]):
            result["compiled_code"] = f"select * from {sql.format(parents[0])}"
    return doc


@pytest.fixture
def said(tmp_path):
    def collect(*docs):
        for n, doc in enumerate(docs):
            (tmp_path / f"{n}.json").write_text(json.dumps(doc))
        files = [tmp_path / f"{n}.json" for n in range(len(docs))]
        args = ["collect", "--dbt", EXAMPLE / "dbt", "--out", tmp_path / "g.json", "--now", NOW, "--runs"]
        assert cli.main([str(a) for a in [*args, *files]]) == 0
        found = json.loads((tmp_path / "g/traces.json").read_text())
        name = lambda at: at.rpartition(".")[2]  # noqa: E731
        counts = {name(c["node"]): c.get("cut") for c in found["counts"]}
        carried = {(name(c["node"]), name(c["from"])): c.get("cut") for c in found["carried"]}
        return counts, carried, found["again"]

    return collect


LIMITED = "(select * from {} where false limit 0)"


@pytest.mark.parametrize(
    "how", [{"empty": True}, {"invocation_command": "dbt build --empty"}, {"sql": LIMITED}]
)
def test_nothing_built_without_data_goes_unmarked(said, how):
    counts, carried, again = said(built(20), built(22, **how))
    models = {n["alias"] for n in NODES.values() if n["resource_type"] == "model"}
    assert {at for at in models if counts.get(at) != "empty"} == set()
    assert carried and set(carried.values()) == {None}
    [plan] = again
    assert "first" not in plan and "dbt build --select" in plan["steps"][0]["commands"][0]


def test_built_from_everything_again_it_is_fine(said):
    assert said(built(20, empty=True), built(22)) == ({}, {}, [])


def test_what_was_not_built_again_still_holds_nothing(said):
    names = {n["name"] for n in NODES.values() if n["resource_type"] == "model"}
    last = max(names, key=lambda n: n.startswith(("fct", "daily", "mart")))
    counts, carried, _ = said(built(20, empty=True), built(21, only=names - {last}))
    assert set(counts) == {last}


def test_dbt_2_says_a_sample_only_in_its_sql():
    code = dbt.CUT["empty"].sub(SAMPLE, f"select * from {LIMITED.format('a.b')} as x")
    doc = {
        "metadata": {},
        "results": [{"unique_id": "model.a.b", "status": "success", "compiled_code": code}],
    }
    [result] = dbt._plain(copy.deepcopy(doc))["results"]
    assert (result["cut"], result["compiled_code"]) == ("sample", "select * from a.b as x")
    assert dbt._plain({**doc, "results": [result]})["results"] == [result]  # It is read twice.


@pytest.mark.parametrize(
    ("settings", "args", "cut", "status"),
    [
        ({"materialized": "table"}, {}, "empty", "success"),
        ({"materialized": "incremental"}, {}, None, "no-op"),
        ({"materialized": "incremental"}, {"full_refresh": True}, "empty", "success"),
        ({"materialized": "incremental", "incremental_strategy": "microbatch"}, {}, "empty", "success"),
    ],
)
def test_a_table_that_only_takes_new_rows_is_as_it_was(settings, args, cut, status):
    doc = built(22, only=["stg_orders"], empty=True, **args)
    key = doc["results"][0]["unique_id"]
    [told] = dbt.told([doc | {"pod": None}], {key: {"config": settings, "depends_on": {"nodes": ["x"]}}})
    assert (told["results"][0]["cut"], told["results"][0]["status"]) == (cut, status)
    [told] = dbt.told([doc | {"pod": None}], {key: {"config": settings, "depends_on": {"nodes": []}}})
    assert told["results"][0]["cut"] is None  # It reads nothing, so there was nothing to leave out.
