import json

import pytest
from conftest import EXAMPLE

from pipeops import openlineage, traces
from pipeops.audience import traces_for_audience
from pipeops.cli import main

HOME = "postgres://warehouse:5432"


@pytest.fixture
def run() -> dict:
    """The one run of the example platform."""
    known = {"platform_small.staging.stg_orders", "platform_small.raw.orders"}
    jobs = openlineage.collect([EXAMPLE / "openlineage.ndjson.gz"], known).jobs
    (trace,) = traces.collect(jobs, EXAMPLE / "dbt", [EXAMPLE / "dbt" / "run_results.json"], known)
    return trace


class Pipeline:
    """Writes the OpenLineage events Airflow sends for one run of a pipeline."""

    def __init__(self, name: str, number: int):
        self.about = {"dagRun": {"dag_id": name, "run_id": f"run-{number}", "run_type": "scheduled"}}
        self.run_id = f"00000000-0000-7000-8000-{number:012d}"
        self.name, self.events, self.count = name, [], 0
        self._send("COMPLETE", 59, self.run_id, name, {"airflowDagRun": self.about}, "DAG")

    def task(self, name, start, end, state="COMPLETE", reads=(), writes=(), after=(), attempt=1):
        self.count += 1
        run_id = self.run_id[:-14] + f"{self.count:02d}" + self.run_id[-12:]
        facets = {
            "airflow": self.about
            | {
                "task": {"task_id": name, "upstream_task_ids": str(list(after)), "downstream_task_ids": "[]"},
                "taskInstance": {"try_number": attempt},
            },
            "parent": {"job": {"name": self.name}, "run": {"runId": self.run_id}},
        }
        data = {
            "inputs": [{"namespace": HOME, "name": t} for t in reads],
            "outputs": [{"namespace": HOME, "name": t} for t in writes],
        }
        self._send("START", start, run_id, f"{self.name}.{name}", facets, "TASK", **data)
        self._send(state, end, run_id, f"{self.name}.{name}", facets, "TASK", **data)
        return self

    def _send(self, state, minute, run_id, name, facets, kind, **data):
        job = {"name": name, "facets": {"jobType": {"integration": "AIRFLOW", "jobType": kind}}}
        run = {"runId": run_id, "facets": facets}
        time = f"2026-12-22T00:{minute:02d}:00Z"
        self.events.append({"eventType": state, "eventTime": time, "run": run, "job": job, **data})


@pytest.fixture
def collect(tmp_path):
    def collect(*pipelines: Pipeline) -> dict[str, dict]:
        (tmp_path / "manifest.json").write_text(json.dumps({"nodes": {}, "sources": {}}))
        file = tmp_path / "events.ndjson"
        file.write_text("\n".join(json.dumps(e) for p in pipelines for e in p.events))
        tables = {"dwh.raw.orders", "dwh.mart.sales"}
        found = traces.collect(openlineage.collect([file], tables).jobs, tmp_path, [], tables)
        return {t["summary"]["name"]: t for t in found}

    return collect


def spans(trace: dict) -> dict[str, dict]:
    return {s["name"]: s for s in trace["spans"]}


def test_work_reported_by_two_tools_is_one_span(run):
    assert len(run["spans"]) == len({s["id"] for s in run["spans"]})
    model = spans(run)["stg_orders"]
    assert model["seen_by"] == ["openlineage", "dbt"]
    assert model["reads"] == ["platform_small.raw.orders"]
    assert model["writes"] == ["platform_small.staging.stg_orders"]


def test_a_model_waits_for_the_tests_of_what_it_reads(run):
    by_id = {s["id"]: s for s in run["spans"]}
    waited_for = [by_id[a["span"]] for a in spans(run)["int_paid_orders"]["after"]]
    assert {s["name"] for s in waited_for if s["kind"] == "test"} >= {"not_null_stg_orders_order_id"}
    assert all(s["end"] <= spans(run)["int_paid_orders"]["start"] for s in waited_for)


def test_a_run_points_at_the_run_that_wrote_what_it_reads(collect):
    found = collect(
        Pipeline("load", 1).task("extract", 1, 2, writes=["dwh.raw.orders"]),
        Pipeline("load_later", 2).task("extract", 9, 10, writes=["dwh.raw.orders"]),
        Pipeline("report", 3).task("build", 5, 6, reads=["dwh.raw.orders"], writes=["dwh.mart.sales"]),
    )
    (link,) = spans(found["report"])["build"]["after"]
    assert link["trace"] == found["load"]["summary"]["id"]
    assert link["span"] == spans(found["load"])["extract"]["id"]
    assert (link["node"], link["derived"]) == ("dwh.raw.orders", True)


def test_a_second_attempt_sits_beside_the_first_inside_its_task(collect):
    found = collect(
        Pipeline("load", 1)
        .task("extract", 1, 2, "FAIL", writes=["dwh.raw.orders"])
        .task("extract", 4, 5, writes=["dwh.raw.orders"], attempt=2)
        .task("tidy", 6, 7, after=["extract"])
    )
    task, first, second = (spans(found["load"])[n] for n in ("extract", "try 1", "try 2"))
    assert (task["status"], first["status"], second["status"]) == ("ok", "failed", "ok")
    assert first["parent"] == second["parent"] == task["id"]
    assert second["after"] == [{"span": first["id"], "why": "retry"}]
    assert spans(found["load"])["tidy"]["after"] == [{"span": task["id"], "why": "order"}]
    assert found["load"]["summary"]["tables"][0]["status"] == "ok"


def test_secret_tables_leave_no_name_behind(tmp_path):
    def write(audience):
        out = tmp_path / f"{audience}.json"
        inputs = ["--dbt", str(EXAMPLE / "dbt"), "--config", str(EXAMPLE / "pipeops.yml")]
        events = ["--events", str(EXAMPLE / "openlineage.ndjson.gz")]
        assert main(["collect", *inputs, *events, "--audience", audience, "--out", str(out)]) == 0
        return json.loads(out.read_text()), "".join(
            f.read_text() for f in (tmp_path / audience).rglob("*.json")
        )

    (graph, everything), (_, shown) = write("secret"), write("internal")
    levels = {n["id"]: n["sensitivity"] for n in graph["nodes"]}
    secret = [n["name"] for n in graph["nodes"] if levels[n["id"]] == "secret" and n["name"] in everything]
    assert secret
    assert not [name for name in secret if name in shown]


def test_a_link_to_a_hidden_step_does_not_say_where_it_leads(collect, shop):
    found = collect(
        Pipeline("load", 1).task("extract", 1, 2, writes=["dwh.raw.orders"]),
        Pipeline("report", 2).task("build", 5, 6, reads=["dwh.raw.orders"], writes=["dwh.mart.sales"]),
    )
    shop.nodes = {
        "dwh.raw.orders": {"id": "dwh.raw.orders", "name": "orders", "sensitivity": "secret"},
        "dwh.mart.sales": {"id": "dwh.mart.sales", "name": "sales", "sensitivity": "public"},
    }
    (report,) = traces_for_audience(list(found.values()), shop, "internal")
    build = spans(report)["build"]
    assert build["after"] == [{"why": "data", "restricted": True}]
    assert "reads" not in build
