import base64
import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import EXAMPLE, NOW
from test_dbtlog import log

from pipeops import actions, dbttext, github
from pipeops.cli import build, main
from pipeops.config import Config
from pipeops.timetable import plans
from pipeops.traces import from_dbt

NIGHTLY = """
name: Shop nightly
on:
  schedule: [{cron: "17 4 * * *"}]
  workflow_dispatch:
jobs:
  load: {strategy: {matrix: {source: [till, web]}}, steps: [{run: python load.py}]}
  build: {name: Build the tables, needs: load, steps: [{run: uv run dbt --no-version-check build}]}
  publish: {needs: [build], steps: [{run: python publish.py}]}
"""
BUILD = """\ufeff2026-12-22T04:20:09.1000000Z ##[group]Run uv run dbt --no-version-check build
2026-12-22T04:20:09.1000001Z \x1b[36;1muv run dbt --no-version-check build\x1b[0m
2026-12-22T04:20:09.1000002Z   SHOP_PASSWORD: ***
2026-12-22T04:20:09.1000003Z ##[endgroup]
2026-12-22T04:20:10.1234567Z \x1b[0m04:20:10  Running with dbt=1.12.8
2026-12-22T04:20:12.0000000Z \x1b[0m04:20:12  1 of 6 START sql view model staging.stg_orders ........... [RUN]
2026-12-22T04:20:13.0000000Z \x1b[0m04:20:13  1 of 6 OK created sql view model staging.stg_orders ...... [\x1b[32mCREATE VIEW\x1b[0m in 0.98s]
2026-12-22T04:20:13.0000001Z \x1b[0m04:20:13  2 of 6 START test unique_stg_orders_order_id ............. [RUN]
2026-12-22T04:20:13.0000002Z \x1b[0m04:20:13  3 of 6 START test not_null_stg_orders_amount ............. [RUN]
2026-12-22T04:20:14.0000000Z \x1b[0m04:20:14  3 of 6 WARN 7 not_null_stg_orders_amount ................. [\x1b[33mWARN 7\x1b[0m in 0.40s]
2026-12-22T04:20:14.0000001Z \x1b[0m04:20:14  2 of 6 PASS unique_stg_orders_order_id ................... [\x1b[32mPASS\x1b[0m in 0.50s]
2026-12-22T04:20:14.0000002Z \x1b[0m04:20:14  4 of 6 START sql table model intermediate.int_paid_orders  [RUN]
2026-12-22T04:20:16.0000000Z \x1b[0m04:20:16  4 of 6 OK created sql table model intermediate.int_paid_orders  [\x1b[32mSELECT 512\x1b[0m in 1.90s]
2026-12-22T04:20:16.0000001Z \x1b[0m04:20:16  5 of 6 START sql table model marts.daily_sales ........... [RUN]
2026-12-22T04:20:17.0000000Z \x1b[0m04:20:17  5 of 6 ERROR creating sql table model marts.daily_sales .. [\x1b[31mERROR\x1b[0m in 0.70s]
2026-12-22T04:20:17.0000001Z \x1b[0m04:20:17  6 of 6 SKIP relation marts.daily_margin .................. [\x1b[33mSKIP\x1b[0m]
2026-12-22T04:20:17.2000000Z \x1b[0m04:20:17  \x1b[31mCompleted with 1 error, 0 partial successes, and 1 warning:\x1b[0m
2026-12-22T04:20:17.2000001Z \x1b[0m04:20:17  
2026-12-22T04:20:17.2000002Z \x1b[0m04:20:17    Database Error in model daily_sales (models/marts/daily_sales.sql)
2026-12-22T04:20:17.2000003Z   column "amount" does not exist
2026-12-22T04:20:17.2000004Z   LINE 3: where name = 'Someone Real'
2026-12-22T04:20:17.2000005Z   compiled code at target/run/daily_sales.sql
2026-12-22T04:20:17.2000006Z \x1b[0m04:20:17  
2026-12-22T04:20:17.2000007Z \x1b[0m04:20:17  Done. PASS=3 WARN=1 ERROR=1 SKIP=1 TOTAL=6
2026-12-22T04:20:17.4000000Z ##[error]Process completed with exit code 1.
"""  # noqa: E501
ID = "model.corner_shop."


def times(start, end):
    return {"started_at": f"2026-12-22T04:{start}Z", "completed_at": end and f"2026-12-22T04:{end}Z"}


def step(name, start, end, conclusion="success"):
    return {"name": name, "status": "completed", "conclusion": conclusion, **times(start, end)}


def job(number, name, start, end, *steps, conclusion="success", attempt=1):
    return {
        "id": number, "name": name, "run_attempt": attempt, "status": "completed" if end else "in_progress",
        "conclusion": conclusion, "created_at": "2026-12-22T04:19:00Z", "html_url": f"https://ci/{number}",
        **times(start, end), "steps": [step("Set up job", start, start), *steps] if steps else [],
        "runner_name": "someone's laptop",
    }  # fmt: skip


LOADS = [
    job(11, "load (web)", "19:10", "20:00", step("Run python load.py", "19:12", "19:59")),
    job(12, "load (till)", "19:11", "19:40", step("Run actions/checkout@0a1b2c", "19:12", "19:13")),
]
FAILED = job(
    13, "Build the tables", "20:05", "20:18",
    step("Run uv run dbt --no-version-check build", "20:09", "20:17", "failure"),
    step("Tell someone", "20:17", "20:17"), conclusion="failure",
)  # fmt: skip


class GitHub:
    """Answers as GitHub does, and remembers what it was asked."""

    def __init__(self):
        self.files = {"nightly.yml": NIGHTLY, "ci.yml": "on: push\njobs: {lint: {steps: [{run: ruff}]}}"}
        self.jobs = [*LOADS, FAILED, job(14, "publish", "20:18", "20:18", conclusion="skipped")]
        self.logs = {13: BUILD}
        self.run = {
            "id": 7, "event": "schedule", "status": "completed", "conclusion": "failure", "run_attempt": 1,
            "path": ".github/workflows/nightly.yml", "created_at": "2026-12-22T04:19:00Z",
            "updated_at": "2026-12-22T04:20:18Z", "html_url": "https://ci/runs/7",
            "display_title": "Someone's work", "actor": {"login": "someone"},
        }  # fmt: skip
        self.asked, self.commit, self.state = [], "c1", "active"

    def get(self, path, asked=None):
        self.asked.append(path)
        last = path.rpartition("/")[2]
        if path.endswith("/commits/main"):
            return {"sha": self.commit}
        if path == "/repos/shop/data":
            return {"default_branch": "main"}
        if last == "workflows":
            names = {"nightly.yml": "Shop nightly", "ci.yml": ".github/workflows/ci.yml"}
            return {"workflows": [
                {"id": f, "name": n, "path": f".github/workflows/{f}", "state": self.state}
                for f, n in names.items()
            ]}  # fmt: skip
        if "/contents/" in path:
            return {"content": base64.b64encode(self.files[last].encode()).decode()}
        if last == "runs":
            if asked.get("event") == "schedule":
                return {"workflow_runs": [self.run]}
            tried_out = {**self.run, "id": 8, "event": "pull_request"}
            return {"workflow_runs": [self.run, tried_out]}
        return {"jobs": self.jobs}

    def text(self, path):
        self.asked.append(path)
        return self.logs.get(int(path.split("/")[-2]), "")


@pytest.fixture
def hub(monkeypatch):
    fake = GitHub()
    monkeypatch.setattr(github, "get", fake.get)
    monkeypatch.setattr(github, "text", fake.text)
    return fake


def fetch(known=None, config=None):
    return actions.fetch("shop/data", "2026-12-01", config or Config(), known=known)


def collected(tmp_path, saved, config=None):
    path = tmp_path / "actions.json"
    path.write_text(json.dumps(saved))
    graph, ran = build(EXAMPLE / "dbt", [], [], config or Config(), NOW, workflows=[path])
    return graph.nodes, ran


def by_step(ran):
    return {s["step"].partition("/")[2]: s for s in ran[0]["spans"]}


def test_a_workflow_is_a_pipeline_and_its_jobs_are_tasks(hub, tmp_path):
    _, ran = collected(tmp_path, fetch())
    spans, summary = by_step(ran), ran[0]["summary"]
    assert (summary["name"], summary["status"], summary["trigger"]) == (
        "Shop nightly", "failed", {"kind": "schedule"},
    )  # fmt: skip
    assert summary["start"] == "2026-12-22T04:19:10Z"
    assert {n for n, s in spans.items() if s["kind"] == "task"} == {
        "load[till]", "load[web]", "Build the tables", "publish",
    }  # fmt: skip
    assert (
        spans["Build the tables"]["status_reason"] == "the step “uv run dbt --no-version-check build” failed"
    )
    assert spans["publish"]["status"] == "blocked"
    assert [x["why"] for x in spans["Build the tables"]["after"]] == ["order", "order"]
    assert spans["load[till]/checkout"]["kind"] == "operation"
    assert "Build the tables/uv run dbt --no-version-check build" not in spans  # dbt itself is there.


def test_what_dbt_printed_says_which_tables_were_built(hub, tmp_path):
    nodes, ran = collected(tmp_path, fetch())
    spans = by_step(ran)
    assert spans["Build the tables/dbt build"]["start"] == "2026-12-22T04:20:10.123456Z"
    status = {n["name"]: n["status"] for n in nodes.values()}
    assert (status["int_paid_orders"], status["daily_sales"], status["daily_margin"]) == (
        "ok", "failed", "blocked",
    )  # fmt: skip
    assert next(n for n in nodes.values() if n["name"] == "int_paid_orders")["rows"] == 512
    failed = spans["Build the tables/dbt build/daily_sales"]
    assert 'column "amount" does not exist' in failed["status_reason"]
    assert spans["Build the tables/dbt build/not_null_stg_orders_amount"]["failures"] == 7


def test_only_the_lines_that_say_why_are_kept_and_no_names_or_values(hub):
    saved = fetch()
    build = next(j for j in saved["runs"][0]["jobs"] if j["id"] == 13)
    assert any('column "amount" does not exist' in line for line in build["log_tail"])
    for kept_out in ("omeone", "SHOP_PASSWORD", "laptop"):
        assert kept_out not in json.dumps(saved).replace("Tell someone", "")


def test_a_build_of_other_tables_is_not_of_this_platform(hub, tmp_path, capsys):
    hub.logs[13] = BUILD.replace("marts.", "try_marts.").replace("staging.", "try_staging.")
    hub.logs[13] = hub.logs[13].replace("intermediate.", "try_intermediate.")
    nodes, ran = collected(tmp_path, fetch())
    assert ran == [] and all(n["status"] != "failed" for n in nodes.values())
    assert "building other tables than these: Shop nightly" in capsys.readouterr().err


def test_a_job_tried_again_is_one_task_with_two_tries(hub, tmp_path):
    hub.jobs.append(job(23, "Build the tables", "30:00", None, step("dbt", "30:01", None), attempt=2))
    hub.jobs[-1]["conclusion"] = None
    _, ran = collected(tmp_path, fetch())
    assert by_step(ran)["publish"]["status"] == "blocked"  # Still, as far as anyone knows.
    hub.jobs.pop()
    again = job(23, "Build the tables", "30:00", "31:00", step("dbt", "30:01", "30:59"), attempt=2)
    copies = [{**j, "id": j["id"] + 10, "run_attempt": 2} for j in LOADS]  # As GitHub lists what went well.
    published = job(24, "publish", "31:05", "31:09", step("Publish", "31:06", "31:08"), attempt=2)
    hub.jobs += [again, *copies, published]
    hub.run |= {"run_attempt": 2, "conclusion": "success", "updated_at": "2026-12-22T04:31:10Z"}
    _, ran = collected(tmp_path, fetch())
    spans = by_step(ran)
    assert [spans[f"Build the tables/try {n}"]["status"] for n in (1, 2)] == ["failed", "ok"]
    assert spans["publish"]["status"] == "ok" and "publish/try 1" not in spans
    assert sum(s["kind"] == "task" for s in spans.values()) == 4
    assert ran[0]["summary"]["status"] == "ok"


def test_a_run_that_is_going_and_one_that_was_cancelled(hub, tmp_path):
    hub.jobs = [*LOADS, job(13, "Build the tables", "20:05", None, step("x", "20:06", None), conclusion=None)]
    hub.run |= {"status": "in_progress", "conclusion": None}
    _, ran = collected(tmp_path, fetch())
    assert by_step(ran)["Build the tables"]["status"] == ran[0]["summary"]["status"] == "running"
    hub.jobs[-1] |= {"status": "completed", "conclusion": "cancelled", **times("20:05", "20:09")}
    hub.run |= {"status": "completed", "conclusion": "cancelled"}
    _, ran = collected(tmp_path, fetch())
    assert by_step(ran)["Build the tables"]["status_reason"] == "it was cancelled"


def test_only_what_changed_is_asked_for_again(hub):
    saved = fetch()
    hub.asked.clear()
    assert fetch(saved)["runs"] == saved["runs"]
    assert not any("/jobs" in path or "/contents/" in path for path in hub.asked)
    hub.commit = "c2"
    fetch(saved)
    assert sum("/contents/" in path for path in hub.asked) == 2


def test_a_workflow_without_dbt_counts_when_a_rule_names_it(hub, tmp_path):
    hub.files["nightly.yml"] = NIGHTLY.replace("dbt", "python -m build")
    assert fetch()["left_out"] == ["Shop nightly", "ci"]
    rules = Config(jobs=[{"task": "Shop nightly.load[{source}]", "writes": "shop.raw.{source}_orders"}])
    hub.jobs, hub.logs = LOADS[:1], {}
    saved = fetch(config=rules)
    assert saved["left_out"] == ["ci"]
    nodes, _ = collected(tmp_path, saved)
    table = next(at for at, n in nodes.items() if n["name"] == "stg_orders")
    rules.jobs[0]["writes"] = table
    _, ran = collected(tmp_path, saved, rules)
    assert [t["node"] for t in ran[0]["summary"]["tables"]] == [table]


@pytest.mark.parametrize(
    ("text", "builds"),
    [
        ("run: dbt build", True),
        ("run: uv run dbt --warn-error build --fail-fast", True),
        ("run: |\n  cd dbt && dbt deps\n  dbt seed --target prod", True),
        ("run: dbt run-operation drop_old", False),
        ("run: dbt compile", False),
        ("run: dbt-bouncer --only run_results_checks", False),
        ("# dbt build runs elsewhere\nrun: make lint", False),
    ],
)
def test_which_workflows_build(text, builds):
    assert actions.runs_dbt(text) is builds


def test_a_stopped_dbt_says_so_and_keeps_what_it_built():
    lines = list(actions._lines(BUILD.split("2026-12-22T04:20:14.0000002Z")[0]))
    doc = dbttext.documents(lines, "job")[0]
    assert doc["error"] == "dbt was stopped" and len(doc["results"]) == 3


def test_a_newer_dbt_names_a_failed_test_otherwise():
    text = BUILD.replace("Database Error in model daily_sales (", "[ERROR]: in model daily_sales (")
    results = dbttext.documents(list(actions._lines(text)), "job")[0]["results"]
    (failed,) = [r for r in results if r["status"] == "error"]
    assert failed["message"].startswith('column "amount" does not exist')


def test_dbt_can_also_print_json():
    lines = [("2026-12-22T04:20:09Z", line) for line in log("run-7")]
    assert actions._said(lines, FAILED)["dbt"][0]["metadata"]["invocation_id"] == "run-7"


def test_results_come_with_the_job_they_ran_in():
    doc = {"metadata": {"invocation_id": "a", "generated_at": "2026-12-22T04:20:17Z"}, "results": []}
    assert from_dbt(EXAMPLE / "dbt", [{**doc, "pod": None, "within": "job"}])["dbt:a"]["parent"] == "job"


def planned(tmp_path, saved):
    path = tmp_path / "planned.json"
    path.write_text(json.dumps(saved))
    return plans([path])[0].get("Shop nightly")


def test_the_next_run_is_due_after_the_last_one_and_as_late_as_github_was_before(hub, tmp_path):
    hub.run["created_at"] = "2026-12-22T07:17:00Z"  # Three hours late.
    plan = planned(tmp_path, fetch())
    assert (plan.next.isoformat(), plan.grace) == ("2026-12-23T04:17:00+00:00", timedelta(hours=3))
    hub.commit = "c2"
    hub.files["nightly.yml"] = NIGHTLY.replace('* *"}', '* *", timezone: Europe/Amsterdam}')
    assert planned(tmp_path, fetch()).next.isoformat() == "2026-12-23T03:17:00+00:00"
    hub.commit = "c3"
    hub.files["nightly.yml"] = NIGHTLY.replace("schedule:", "schedules:")
    assert planned(tmp_path, fetch()) is None


@pytest.mark.parametrize(
    ("asked_after", "now_after", "expected"),
    [
        (2, 2, ("stale", "Shop nightly should have started 2 h ago")),
        (0.5, 0.5, ("ok", None)),  # GitHub is often late.
        (0.5, 3, ("unknown", "due again since GitHub was last heard")),
    ],
)
def test_a_table_is_late_when_its_workflow_did_not_start(hub, tmp_path, asked_after, now_after, expected):
    hub.logs[13] = BUILD.replace("ERROR creating", "OK created").replace("[31mERROR", "[32mSELECT 9")
    saved = fetch()
    due = datetime(2026, 12, 23, 4, 17, tzinfo=UTC)
    for pipeline in saved["pipelines"]:
        pipeline["asked_at"] = (due + timedelta(hours=asked_after)).isoformat()
    path = tmp_path / "actions.json"
    path.write_text(json.dumps(saved))
    now = due + timedelta(hours=now_after)
    graph, _ = build(EXAMPLE / "dbt", [], [], Config(), now, workflows=[path])
    table = next(n for n in graph.nodes.values() if n["name"] == "int_paid_orders")
    assert (table["status"], table["status_reason"]) == expected


def test_a_workflow_that_github_switched_off_says_so(hub, tmp_path):
    hub.state = "disabled_inactivity"
    assert "no activity for 60 days" in planned(tmp_path, fetch()).stopped


def test_live_asks_github_and_says_when_it_is_silent(hub, follow, monkeypatch):
    following = follow("--actions", "shop/data")
    source = following.github[0]
    source.ask()
    following.turn()
    assert following.files["actions"] == [source.path] and following.trouble is None
    monkeypatch.setattr(github, "get", lambda *_: 1 / 0)
    source.ask()
    following._tell()
    told = json.loads((following.args.out.with_suffix("") / "live.json").read_text())["sources"]
    assert {"name": "GitHub", "problem": "GitHub does not answer"}.items() <= told[0].items()


def test_how_to_run_it_again(hub, tmp_path, monkeypatch):
    def command():
        out = tmp_path / "out" / "shop.json"
        saved = tmp_path / "actions.json"
        saved.write_text(json.dumps(fetch()))
        args = ["--runs", "--now", NOW.isoformat(), "--actions", str(saved), "--out", str(out)]
        assert main(["collect", "--dbt", str(EXAMPLE / "dbt"), *args]) == 0
        plans = json.loads((out.with_suffix("") / "traces.json").read_text())["again"]
        return [c for plan in plans for step in plan["steps"] for c in step.get("commands", [])]

    assert command() == ["gh workflow run nightly.yml --repo shop/data --ref main"]
    hub.files["nightly.yml"] = NIGHTLY.replace("  workflow_dispatch:\n", "")
    assert command() == ["gh run rerun 7 --repo shop/data --failed"]
