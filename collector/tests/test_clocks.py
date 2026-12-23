"""A tool whose clock is ahead must not have the last word until time catches up with it."""

import json
from datetime import timedelta

import pytest
from conftest import EXAMPLE, NOW
from test_odd_inputs import event

from pipeops import cli, live
from pipeops.clocks import Clocks, of_jobs, of_spans
from pipeops.graph import parse_time
from pipeops.openlineage import Job

RESULTS = json.loads((EXAMPLE / "dbt/run_results.json").read_text())
TABLE, HOUR = "stg_orders", timedelta(hours=1)


def ran(status, at, run):
    """dbt built one table in the last second before that time, by its own clock."""
    [result] = [r for r in RESULTS["results"] if r["unique_id"] == f"model.corner_shop.{TABLE}"]
    times = {"started_at": (at - timedelta(seconds=1)).isoformat(), "completed_at": at.isoformat()}
    about = RESULTS["metadata"] | {"invocation_id": run * 32, "generated_at": at.isoformat()}
    about["invocation_started_at"] = times["started_at"]
    timing = [{"name": "execute", **times}]
    return {**RESULTS, "metadata": about, "results": [{**result, "status": status, "timing": timing}]}


@pytest.fixture
def collect(tmp_path):
    def run(*docs):
        files = [tmp_path / f"{n}.json" for n in range(len(docs))]
        for file, doc in zip(files, docs, strict=True):
            file.write_text(json.dumps(doc))
        cli._say.cache_clear()
        args = ["collect", "--dbt", EXAMPLE / "dbt", "--now", NOW, "--out", tmp_path / "g.json", "--runs"]
        assert cli.main([str(a) for a in [*args, *files]]) == 0
        [node] = [n for n in json.loads((tmp_path / "g.json").read_text())["nodes"] if n["name"] == TABLE]
        traces = json.loads((tmp_path / "g/traces.json").read_text())
        return node, traces

    return run


@pytest.mark.parametrize("ahead", [5 * HOUR, timedelta(days=3650)])
def test_a_failure_after_a_result_from_the_future_shows(collect, capsys, ahead):
    good, bad = ran("success", NOW - 2 * HOUR + ahead, "a"), ran("error", NOW - HOUR, "b")
    node, traces = collect(good, bad)
    assert node["status"] == "failed" and "over" not in traces["problems"][0]["times"][0]
    assert max(t["end"] for t in traces["traces"]) <= NOW.isoformat()
    assert "dbt: its clock is " in capsys.readouterr().err


def test_a_failure_from_the_future_shows_too(collect):
    node, _ = collect(ran("success", NOW - 2 * HOUR, "a"), ran("error", NOW + 5 * HOUR, "b"))
    assert (node["status"], parse_time(node["last_run_at"])) == ("failed", NOW)


def test_what_went_by_the_same_clock_keeps_its_order(collect):
    fixed = collect(ran("error", NOW + 4 * HOUR, "a"), ran("success", NOW + 5 * HOUR, "b"))
    assert fixed[0]["status"] == "ok"
    starts = {t["status"]: parse_time(t["end"]) for t in fixed[1]["traces"]}
    assert starts["ok"] - starts["failed"] == HOUR


def test_a_right_clock_changes_nothing(collect, capsys):
    node, _ = collect(ran("error", NOW - HOUR, "a"), ran("success", NOW + timedelta(seconds=20), "b"))
    assert node["status"] == "ok" and "clock" not in capsys.readouterr().err


def job(run, start, end, state="COMPLETE", source="openlineage"):
    start, end = ((NOW + d * HOUR).isoformat() for d in (start, end))
    return Job(run, "load", "load", None, start=start, end=end, state=state, outputs={"t"}, source=source)


def test_live_knows_when_a_run_came_and_remembers_it(tmp_path):
    clocks = Clocks(tmp_path / "clocks.json")

    def look(minutes, *jobs):
        now = NOW + timedelta(minutes=minutes)
        clocks.look()
        clocks.right(of_jobs(list(jobs), lambda job: None), now)
        clocks.done(now)
        return [round((parse_time(job.end) - NOW) / HOUR, 1) for job in jobs]

    look(-1)
    failed = lambda: job("a", -1, -0.5, "FAIL")  # noqa: E731
    assert look(0, failed(), job("b", 2, 3)) == [-0.5, 0]  # It has just come in, so it is later.
    assert clocks.problem("openlineage") == "Its clock is 3 h ahead"
    assert look(240, failed(), job("b", 2, 3)) == [-0.5, 0]  # By now that is no longer in the future.
    clocks = Clocks(tmp_path / "clocks.json")
    assert look(300, failed(), job("b", 2, 3)) == [-0.5, 0]
    assert look(3000, failed(), job("b", 2, 3)) and clocks.problem("openlineage") is None


def test_only_the_tool_with_that_clock_is_moved():
    spans = {
        "pod": {"key": "pod", "parent": "airflow:d/r", "seen_by": ["otel"], "start": "2026-12-23T10:00:00Z",
                "end": "2026-12-23T11:00:00Z"},
    }  # fmt: skip
    right = job("airflow:d/r", -1, -0.5, source="airflow")
    clocks = Clocks()
    clocks.look()
    clocks.right([*of_jobs([right], lambda j: j.run_id), *of_spans(spans)], NOW)
    assert parse_time(right.end) == NOW - HOUR / 2
    assert parse_time(spans["pod"]["end"]) == NOW and set(clocks.ahead) == {"otel"}


def test_the_canvas_says_whose_clock_it_is(follow, tmp_path):
    ahead = live.datetime.now(live.UTC) + 5 * HOUR
    (tmp_path / "events.ndjson").write_text(json.dumps(event("r", "COMPLETE", ahead.isoformat())) + "\n")
    follow().turn()
    told = json.loads((tmp_path / "out/shop/live.json").read_text())["sources"]
    assert [s["problem"] for s in told if s["name"] == "OpenLineage"] == ["Its clock is 5 h ahead"]
