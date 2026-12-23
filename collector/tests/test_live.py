"""Following a platform: what is new shows, what is silent says so, and what is hidden stays hidden."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest
from conftest import EXAMPLE, make_graph

from pipeops import airflow, cli, live, status
from pipeops.config import Config
from pipeops.live import Live, quiet
from pipeops.past import Past

NOW = datetime.now(UTC)


def trace(at, ago_h, tools=("dbt",), name="nightly", state="ok"):
    start = NOW - timedelta(hours=ago_h)
    about = {"id": at, "name": name, "status": state, "start": start.isoformat(), "end": start.isoformat()}
    return {"summary": about, "spans": [{"seen_by": list(tools)}]}


@pytest.fixture
def follow(tmp_path, monkeypatch):
    """The example platform with room for more events, collected on every turn."""
    shutil.copytree(EXAMPLE / "dbt", tmp_path / "dbt")

    def start(*more):
        given = {}
        monkeypatch.setattr(
            live, "follow", lambda args, collect: given.update(args=args, collect=collect) or 0
        )
        files = {
            "--dbt": tmp_path / "dbt", "--config": EXAMPLE / "pipeops.yml", "--events": tmp_path / "events*",
            "--out": tmp_path / "out/shop.json", "--state": tmp_path / "state",
        }  # fmt: skip
        assert cli.main(["live", *(str(x) for pair in files.items() for x in pair), *more]) == 0
        return Live(given["args"], given["collect"])

    return start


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


def test_a_half_written_file_leaves_what_was_there(tmp_path, follow, capsys):
    platform = follow()
    platform.turn()
    before = (tmp_path / "out/shop.json").read_text()
    whole = (tmp_path / "dbt/run_results.json").read_text()
    (tmp_path / "dbt/run_results.json").write_text(whole[:-100])
    platform.turn()
    assert (tmp_path / "out/shop.json").read_text() == before
    assert told(tmp_path)["sources"][-1]["name"] == "PipeOPS"
    (tmp_path / "dbt/run_results.json").write_text(whole)
    platform.turn()
    assert all("problem" not in s for s in told(tmp_path)["sources"])


def test_nothing_secret_is_served_and_nothing_outside_the_graph(tmp_path, follow):
    manifest = json.loads((tmp_path / "dbt/manifest.json").read_text())
    model = next(n for n in manifest["nodes"].values() if n["resource_type"] == "model")
    model["name"] = model["alias"] = "zz_hidden"
    model["config"]["meta"] = model["meta"] = {"sensitivity": "secret"}
    (tmp_path / "dbt/manifest.json").write_text(json.dumps(manifest))
    shutil.copy(EXAMPLE / "openlineage.ndjson.gz", tmp_path / "events.ndjson.gz")
    platform = follow("--audience", "internal")
    platform.turn()
    assert not [p for p in (tmp_path / "out").rglob("*") if p.is_file() and "zz_hidden" in p.read_text()]

    server = ThreadingHTTPServer(("127.0.0.1", 0), live._handler(platform.args))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{server.server_port}/graphs"
    assert json.load(urllib.request.urlopen(f"{at}/index.json"))[0]["live"] is True
    assert json.load(urllib.request.urlopen(f"{at}/shop/live.json"))["files"]
    for path in ("../state/airflow.json", "shop/../../dbt/manifest.json", "%2e%2e/dbt/manifest.json"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{at}/{path}")
    server.shutdown()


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


def test_a_tool_that_misses_runs_it_used_to_know_is_quiet():
    both, one = ("airflow", "otel"), ("airflow",)
    runs = [trace("a", 5, both), trace("b", 4, one), trace("c", 3, one), trace("d", 2, one, name="other")]
    assert quiet(runs, NOW) == {"otel": "Said nothing about the last 2 runs"}
    assert quiet([*runs, trace("e", 1, both)], NOW) == {}


def test_old_runs_stay_and_are_cut_again_when_more_is_hidden(tmp_path):
    past = Past(tmp_path, days=7)
    old, new = trace("a" * 32, 24 * 10), trace("b" * 32, 1)
    past.join([old, new], set(), "secret")
    assert past.join([new], set(), "secret") == ([new], {"a" * 32})
    again = Past(tmp_path, days=7)
    assert again.join([new], {"salaries"}, "internal") == ([new, old], set())
    # one that turned out to be a part of another run is gone
    assert again.join([], {"salaries"}, "internal") == ([], {"a" * 32})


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
