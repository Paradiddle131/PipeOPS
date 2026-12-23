"""Following a platform: what is new shows, what is silent says so, and what is hidden stays hidden."""

import json
import shutil
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

import pytest
from conftest import EXAMPLE, make_graph

from pipeops import airflow, live, status
from pipeops import past as past_runs
from pipeops.config import Config
from pipeops.live import quiet
from pipeops.past import Past

NOW = datetime.now(UTC)


def trace(at, ago_h, tools=("dbt",), name="nightly", state="ok"):
    start = NOW - timedelta(hours=ago_h)
    about = {"id": at, "name": name, "status": state, "start": start.isoformat(), "end": start.isoformat()}
    return {"summary": about, "spans": [{"seen_by": list(tools)}]}


def told(tmp_path):
    return json.loads((tmp_path / "out/shop/live.json").read_text())


def test_only_what_changed_gets_a_new_version(tmp_path, follow):
    platform = follow()
    platform.turn()
    before = told(tmp_path)["files"]
    assert {"graph", "traces", "columns"} <= before.keys()
    platform.collected -= live.AGAIN + 1
    platform.turn()
    assert told(tmp_path)["files"] == before

    results = tmp_path / "dbt/run_results.json"
    doc = json.loads(results.read_text())
    broken = next(
        r for r in doc["results"] if r["unique_id"].startswith("model.") and r["status"] == "success"
    )
    broken["status"] = "error"
    results.write_text(json.dumps(doc))
    platform.turn()
    after = told(tmp_path)["files"]
    assert after["graph"] != before["graph"]
    assert after["columns"] == before["columns"]


def test_a_run_of_a_few_tables_keeps_what_earlier_runs_said_of_the_others(tmp_path, follow):
    platform = follow()
    platform.turn()
    before = {n["id"]: n["status"] for n in json.loads((tmp_path / "out/shop.json").read_text())["nodes"]}
    results = tmp_path / "dbt/run_results.json"
    doc = json.loads(results.read_text())
    doc["metadata"] |= {"invocation_id": "few", "generated_at": NOW.isoformat()}
    doc["results"] = [r for r in doc["results"] if r["unique_id"].startswith("model.")][:1]
    results.write_text(json.dumps(doc))
    platform.turn()
    after = {n["id"]: n["status"] for n in json.loads((tmp_path / "out/shop.json").read_text())["nodes"]}
    assert after == before


def test_two_dbt_runs_between_two_looks_both_count(tmp_path, follow):
    platform = follow()
    results = tmp_path / "dbt/run_results.json"
    doc = json.loads(results.read_text())
    for n in range(3):
        doc["metadata"] |= {"invocation_id": f"run-{n}", "generated_at": NOW.isoformat()}
        results.write_text(json.dumps(doc))
        platform.keep_often()
    results.write_text("{")
    platform.keep_often()
    assert sorted(p.name for p in (tmp_path / "state/results").iterdir()) == ["run-0", "run-1", "run-2"]


def test_a_half_written_file_leaves_what_was_there(tmp_path, follow, capsys):
    platform = follow()
    platform.turn()
    before = (tmp_path / "out/shop.json").read_text()
    whole = (tmp_path / "dbt/run_results.json").read_text()
    (tmp_path / "dbt/run_results.json").write_text(whole[:-100])
    platform.turn()
    platform.turn()
    assert capsys.readouterr().err.count("Could not read") == 1
    assert (tmp_path / "out/shop.json").read_text() == before
    assert told(tmp_path)["sources"][-1]["name"] == "dbt"
    (tmp_path / "dbt/run_results.json").write_text(whole)
    platform.turn()
    assert all("problem" not in s for s in told(tmp_path)["sources"])


def test_nothing_secret_is_served_and_nothing_outside_the_graph(serve, tmp_path, follow):
    manifest = json.loads((tmp_path / "dbt/manifest.json").read_text())
    model = next(n for n in manifest["nodes"].values() if n["resource_type"] == "model")
    model["name"] = model["alias"] = "zz_hidden"
    model["config"]["meta"] = model["meta"] = {"sensitivity": "secret"}
    (tmp_path / "dbt/manifest.json").write_text(json.dumps(manifest))
    shutil.copy(EXAMPLE / "openlineage.ndjson.gz", tmp_path / "events.ndjson.gz")
    platform = follow("--audience", "internal")
    platform.turn()
    assert not [p for p in (tmp_path / "out").rglob("*") if p.is_file() and "zz_hidden" in p.read_text()]

    at = f"{serve(live._handler(platform.args))}/graphs"
    assert json.load(urllib.request.urlopen(f"{at}/index.json"))[0]["live"] is True
    assert json.load(urllib.request.urlopen(f"{at}/shop/live.json"))["files"]
    for path in ("../state/airflow.json", "shop/../../dbt/manifest.json", "%2e%2e/dbt/manifest.json"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{at}/{path}")


def test_a_silent_airflow_makes_what_is_due_again_unknown_and_nothing_late():
    ran = (NOW - timedelta(hours=30)).isoformat()
    built = {"stage": "mart", "run": {"at": ran, "state": "success"}, "last_success": {"at": ran}}
    graph, config = make_graph({"daily": built}, []), Config(late_after_hours=26)
    status.apply(graph, [], config, NOW, heard=NOW - timedelta(hours=20))
    daily = graph.nodes["daily"]
    assert (daily["status"], daily["status_reason"]) == ("unknown", "due again since Airflow was last heard")
    status.apply(graph, [], config, NOW, heard=NOW - timedelta(hours=1))
    assert daily["status"] == "stale"  # It was late before Airflow went silent.


def test_airflow_is_silent_after_a_while_or_when_its_scheduler_stopped(tmp_path, monkeypatch):
    beat = {"scheduler": {"latest_scheduler_heartbeat": NOW.isoformat()}}
    monkeypatch.setattr(airflow.Api, "_sign_in", lambda api: None)
    monkeypatch.setattr(airflow.Api, "now", lambda api: NOW)
    monkeypatch.setattr(airflow.Api, "get", lambda api, path, **_: beat)
    monkeypatch.setattr(airflow, "connect", airflow.Api)
    empty = {"dag_runs": [], "task_instances": [], "tasks": {}, "asked_at": ""}
    monkeypatch.setattr(airflow, "fetch", lambda *_: empty)
    source = live.AirflowSource("http://airflow", tmp_path, 14)
    source.ask()
    assert not source.problem

    def refuse(*_, **__):
        raise ConnectionError("refused")

    monkeypatch.setattr(airflow, "fetch", refuse)
    source.ask()
    assert not source.problem  # Once is a hiccup.
    source.answered -= live.SILENT + 1
    assert (source.problem, source.heard) == ("Airflow does not answer", NOW)

    monkeypatch.setattr(airflow, "fetch", lambda *_: empty)
    beat["scheduler"]["latest_scheduler_heartbeat"] = (NOW - timedelta(minutes=5)).isoformat()
    source.ask()
    assert (source.problem, source.heard) == ("Airflow's scheduler has stopped", NOW - timedelta(minutes=5))


def test_what_was_kept_before_a_restart_makes_nothing_late(tmp_path, monkeypatch, follow):
    kept = {"dag_runs": [], "task_instances": [], "tasks": {}, "asked_at": NOW.isoformat()}
    platform = follow("--airflow", "http://airflow")
    source = live.AirflowSource("http://airflow", tmp_path, 14)
    source._keep(kept)
    platform.airflow = [source := live.AirflowSource("http://airflow", tmp_path, 14)]
    assert (platform._silent_since(), source.problem) == (NOW, None)
    beat = NOW.isoformat(), kept, NOW
    monkeypatch.setattr(source, "_fetch", lambda _: beat)
    source.ask()
    assert platform._silent_since() is None


def test_a_sign_in_that_ran_out_is_renewed_without_a_word(tmp_path, monkeypatch, capsys):
    signed_in = []

    class Api:
        def __init__(self, _):
            signed_in.append(self)

        def get(self, _):
            if self is signed_in[0] and len(asked) > 1:
                raise urllib.error.HTTPError("", 401, "Unauthorized", None, None)
            asked.append(self)
            return {"scheduler": {"latest_scheduler_heartbeat": NOW.isoformat()}}

        def now(self):
            return NOW

    asked: list[Api] = []
    monkeypatch.setattr(airflow, "connect", Api)
    empty = {"dag_runs": [], "task_instances": [], "tasks": {}, "asked_at": ""}
    monkeypatch.setattr(airflow, "fetch", lambda *_: empty)
    source = live.AirflowSource("http://airflow", tmp_path, 14)
    for _ in range(3):
        source.ask()
    assert (len(signed_in), len(asked), capsys.readouterr().err) == (2, 3, "")


def test_a_tool_that_misses_runs_it_used_to_know_is_quiet():
    both, one = ("airflow", "otel"), ("airflow",)
    runs = [trace("a", 5, both), trace("b", 4, one), trace("c", 3, one), trace("d", 2, one, name="other")]
    assert quiet(runs, NOW) == {"otel": "Said nothing about the latest runs"}
    assert quiet([*runs, trace("e", 1, both)], NOW) == {}


def test_old_runs_stay_and_are_cut_again_when_more_is_hidden(tmp_path, monkeypatch):
    monkeypatch.setattr(past_runs, "OF_EACH", 0)
    past = Past(tmp_path, days=7)
    old, new = trace("a" * 32, 24 * 10), trace("b" * 32, 1)

    def show(past, found, hidden, audience):
        shown = past.show(*past.join(found), hidden, audience)
        past.shown_to[audience] = hidden
        return shown

    show(past, [old, new], set(), "secret")
    assert show(past, [new], set(), "secret") == ([new], {"a" * 32})
    assert show(past, [new], {"salaries"}, "internal") == ([new, old], set())  # The others still have theirs.
    assert show(past, [new], set(), "secret") == ([new], {"a" * 32})
    again = Past(tmp_path, days=7)
    assert show(again, [new], {"salaries"}, "internal") == ([new, old], set())
    # one that turned out to be a part of another run is gone
    assert show(again, [], {"salaries"}, "internal") == ([], {"a" * 32})


def test_the_last_runs_of_each_pipeline_count_as_recent(tmp_path):
    monthly = [trace(f"{n:032}", 24 * 30 * n, name="monthly") for n in range(1, 14)]
    daily = [trace(f"{n:031}d", 24 * n) for n in range(1, 20)]
    past = Past(tmp_path, days=14)
    past.join([*monthly, *daily])
    recent, older = past.join(daily[:13])
    assert [t["summary"]["name"] for t in recent].count("monthly") == past_runs.OF_EACH
    assert len(older) == (13 - 10) + (19 - 13)
    assert "monthly" not in {t["summary"]["name"] for t in past.join(daily[:13], {"monthly"})[0]}


def test_a_run_does_not_fall_apart_at_the_edge_of_the_window(tmp_path):
    whole, piece = trace("a" * 32, 24 * 15), trace("b" * 32, 24 * 15, name="dbt build")
    whole["spans"] = [{"id": "1", "kind": "pipeline"}, {"id": "2", "kind": "command", "parent": "1"}]
    piece["spans"] = [{"id": "2", "kind": "command"}]

    def names(past, *found):
        return [t["summary"]["name"] for t in past.join(list(found))[0]]

    past = Past(tmp_path, days=14)
    assert names(past, piece) == ["dbt build"]  # Before Airflow answered.
    assert names(past, whole) == ["nightly"]
    assert names(past, piece) == names(Past(tmp_path, days=14), piece) == ["nightly"]
    marked = trace("a" * 32, 24 * 15, name="marked since")
    marked["spans"] = [{"id": "1", "kind": "pipeline", "by_hand": "failed"}]
    assert names(past, marked) == ["marked since"]


def test_what_lasts_longer_than_the_window_keeps_when_it_began(tmp_path):
    def look(since, *earlier, count="2026-12-01"):
        times = [{"since": since}, *earlier]
        found = {
            "problems": [{"id": "x", "times": times}], "warnings": [],
            "counts": [{"node": "orders", "since": count}],
        }  # fmt: skip
        Past(tmp_path / "runs", days=14).lasts(found, "secret")
        return times[0]["since"], found["counts"][0]["since"]

    tmp_path.joinpath("runs").mkdir()
    assert look("2026-12-01") == ("2026-12-01", "2026-12-01")
    assert look("2026-12-05", count="2026-12-06") == ("2026-12-01", "2026-12-01")
    over = {"since": "2026-12-01", "over": "2026-12-07"}
    assert look("2026-12-09", over)[0] == "2026-12-09"  # Another time.


def test_messages_name_nothing_their_readers_may_not_know(tmp_path, follow, monkeypatch):
    """The page shows everything, the messages go to people who may see less."""
    results = tmp_path / "dbt/run_results.json"
    doc = json.loads(results.read_text())
    models = [r for r in doc["results"] if r["unique_id"].startswith("model.")]
    for model in models[:2]:
        model.update(status="error", message="Database Error: relation does not exist")
    results.write_text(json.dumps(doc))
    manifest = json.loads((tmp_path / "dbt/manifest.json").read_text())
    hidden = manifest["nodes"][models[0]["unique_id"]]
    hidden["name"] = hidden["alias"] = "zz_hidden"
    hidden["config"]["meta"] = hidden["meta"] = {"sensitivity": "secret"}
    (tmp_path / "dbt/manifest.json").write_text(json.dumps(manifest))

    platform = follow("--tell", "http://127.0.0.1:9/", "--link", "http://map")
    teller, said = platform.args.teller, []
    monkeypatch.setattr(teller, "_post", lambda text: said.append(text) or True)
    platform.turn()
    assert teller.audience == "internal"
    assert "zz_hidden" in (tmp_path / "out/shop/traces.json").read_text()
    teller.send(datetime.now(UTC))
    teller.send(datetime.now(UTC) + timedelta(minutes=2))
    assert said
    kept = "\n".join([*said, (tmp_path / "state/told.json").read_text()])
    assert "zz_hidden" not in kept
    assert "zz_hidden" not in (tmp_path / "pipeops.log.jsonl").read_text()
