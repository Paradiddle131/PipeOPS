import json
from datetime import timedelta

import pytest
from conftest import NOW, make_graph
from test_analysis import START, good, night, span

from pipeops import status
from pipeops.answers import add_answers
from pipeops.config import Config
from pipeops.openlineage import Job
from pipeops.timetable import plans

HOUR = timedelta(hours=1)


def told(tmp_path, at, **about):
    """What Airflow says about one pipeline whose next run is at that time."""
    dag = {"dag_id": "sales", "next_dagrun_run_after": at and at.isoformat(), **about}
    saved = {
        "asked_at": NOW.isoformat(),
        "dag_runs": [],
        "task_instances": [],
        "tasks": {},
        "pipelines": [dag],
    }
    (tmp_path / "airflow.json").write_text(json.dumps(saved))
    return plans([tmp_path / "airflow.json"])[0]


def state(planned, began, heard=None, config=None):
    """Of a table that the last run of the pipeline wrote in a minute."""
    times = {"start": began.isoformat(), "end": (began + HOUR / 60).isoformat(), "state": "COMPLETE"}
    run = Job("airflow:sales/1", "sales", "sales", "AIRFLOW", **times)
    load = Job("airflow:sales/1/load", "sales.load", "sales", "AIRFLOW", outputs={"a"}, **times)
    graph = make_graph({"a": {}}, [])
    status.apply(graph, [run, load], config or Config(), NOW, heard, planned)
    return graph.nodes["a"]["status"], graph.nodes["a"]["status_reason"]


def test_a_table_is_late_as_soon_as_its_run_is_missing(tmp_path):
    missed = told(tmp_path, NOW - 3 * HOUR)
    assert state(missed, NOW - 20 * HOUR) == ("stale", "sales should have started 3 h ago")
    assert state(missed, NOW - HOUR) == ("ok", None)  # Someone started it by hand.
    assert state(told(tmp_path, NOW - HOUR / 60), NOW - 20 * HOUR) == ("ok", None)  # Any moment now.


def test_a_table_is_not_late_before_its_next_run(tmp_path):
    monthly = told(tmp_path, NOW + 200 * HOUR)
    assert state(monthly, NOW - 500 * HOUR) == ("ok", None)
    assert state({}, NOW - 500 * HOUR)[0] == "stale"


def test_what_airflow_did_not_get_to_say_is_not_known(tmp_path):
    missed = told(tmp_path, NOW - 3 * HOUR)
    assert state(missed, NOW - 20 * HOUR, heard=NOW - 4 * HOUR)[0] == "unknown"
    assert state(missed, NOW - 20 * HOUR, heard=NOW - HOUR)[0] == "stale"


DAY = 86400
TABLES = {
    "raw.orders": {},
    "raw.rates": {},
    "silver.orders": {},
    "mart.sales": {},
    "report": {"stage": "output"},
}


@pytest.fixture
def late(tmp_path):
    def ask(after, now, **about):
        planned = told(tmp_path, START + timedelta(seconds=after), **about)
        graph = make_graph(TABLES, [("mart.sales", "report")])
        found = add_answers([good(0)], graph, START + timedelta(seconds=now), None, planned)["late"]
        return {x["node"]: (x["text"], "earliest" in x) for x in found}

    return ask


def test_one_run_is_enough_to_know_what_is_missing(late):
    assert late(DAY, DAY + 60) == {}
    found = late(DAY, DAY + 7200)
    assert set(found) == set(TABLES)
    assert set(found.values()) == {("sales should have started 2 h ago", True)}


@pytest.mark.parametrize(
    ("about", "text"),
    [
        ({"is_paused": True}, "sales is paused in Airflow"),
        ({"is_stale": True, "has_import_errors": True}, "Airflow cannot read the code of sales"),
        ({"is_stale": True}, "sales is no longer in Airflow"),
    ],
)
def test_what_stops_a_pipeline_is_said_before_its_next_run(late, about, text):
    ahead = late(DAY, DAY - 7200, **about)
    assert set(ahead) == set(TABLES) - {"report"}  # It is not late yet, and may never be.
    assert ahead["mart.sales"] == (text, False)
    assert late(DAY, DAY + 7200, **about)["report"] == (text, False)
    assert late(9 * DAY, DAY, **about) == {}


def test_a_pipeline_that_rests_at_the_weekend_is_not_late_on_a_sunday(tmp_path):
    """Its habit says every day. Airflow knows better."""
    graph = make_graph(TABLES, [])
    now = START + timedelta(days=4, hours=2)
    runs = [good(n) for n in range(3)]
    assert add_answers(runs, graph, now)["late"]
    assert add_answers(runs, graph, now, None, told(tmp_path, START + timedelta(days=5)))["late"] == []


def test_a_table_that_another_pipeline_writes_now_is_not_late(tmp_path):
    graph = make_graph(TABLES, [])
    planned = told(tmp_path, START + timedelta(days=1), is_stale=True)
    moved = night(1, [span(2, "all", 0, 5, writes=list(TABLES))], 5, name="shop")
    now = START + timedelta(days=1, hours=2)
    assert add_answers([good(0), moved], graph, now, None, planned)["late"] == []
