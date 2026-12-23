import json
from pathlib import Path

import pytest
from conftest import EXAMPLE, make_graph

from pipeops import airflow, keys, openlineage, traces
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


def test_dbts_start_up_is_a_step_of_its_own(run):
    (start_up,) = [s for s in run["spans"] if s["name"] == keys.START_UP]
    assert start_up["kind"] == "wait"
    assert start_up["end"] == min(s["start"] for s in run["spans"] if s["kind"] == "model" and s.get("start"))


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
    steps = [(s["name"], s["status"]) for s in found["load"]["summary"]["steps"]]
    assert steps == [("tidy", "ok"), ("extract", "failed"), ("extract", "ok")]


def test_a_part_of_a_retried_task_keeps_its_name():
    about = {"trace": "t", "tool": "airflow", "status": "ok", "start": "2026-12-22T00:00:00Z", "writes": []}
    part = {"key": "q", "name": "query", "parent": "try", "kind": "query", **about}
    tries = {"key": "try", "name": "try 2", "parent": "task", "kind": "attempt", **about}
    task = {"key": "task", "name": "load", "parent": None, "kind": "task", **about}
    ((_, members),) = traces._trees({s["key"]: s for s in (task, tries, part)})
    assert [s["step"] for s in members] == ["load", "load/try 2", "load/query"]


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


@pytest.fixture
def recorded(tmp_path) -> dict[str, dict]:
    """Two runs saved from a real Airflow: `load` retried one task, and what it published started `report`."""
    (tmp_path / "manifest.json").write_text(json.dumps({"nodes": {}, "sources": {}}))
    jobs = airflow.collect([Path(__file__).parent / "airflow.json"])
    return {t["summary"]["name"]: t for t in traces.collect(jobs, tmp_path, [], set())}


def test_airflows_own_records_tell_waiting_from_working(recorded):
    extract = spans(recorded["load"])["extract[orders]"]
    assert extract["queued_at"] < extract["start"] < extract["end"]
    assert spans(recorded["load"])["try 1"]["status"] == "failed"


def test_every_copy_of_a_mapped_task_is_waited_for(recorded):
    load = spans(recorded["load"])
    waited_for = {a["span"] for a in load["publish"]["after"]}
    assert waited_for == {load["extract[orders]"]["id"], load["extract[customers]"]["id"]}


def test_tasks_that_never_ran_say_why(recorded):
    report = spans(recorded["report"])
    assert (report["send"]["status"], report["optional"]["status"]) == ("blocked", "skipped")
    assert "start" not in report["send"]
    assert report["send"]["after"] == [{"span": report["build"]["id"], "why": "order"}]


def test_a_run_started_by_data_names_the_run_that_published_it(recorded):
    trigger = recorded["report"]["summary"]["trigger"]
    assert trigger == {"kind": "data", "trace": recorded["load"]["summary"]["id"]}


def test_an_order_that_another_link_implies_is_left_out(collect):
    found = collect(
        Pipeline("load", 1).task("a", 1, 2).task("b", 3, 4, after=["a"]).task("c", 5, 6, after=["a", "b"])
    )
    a, b, c = (spans(found["load"])[n] for n in "abc")
    assert b["after"] == [{"span": a["id"], "why": "order"}]
    assert c["after"] == [{"span": b["id"], "why": "order"}]


def test_a_delivery_is_linked_to_what_its_task_read():
    graph = make_graph({"mart.sales": {}, "gs://out/sales.csv": {"layer": "undeclared"}}, [])
    task = {"parent": None, "writes": ["gs://out/sales.csv"]}
    query = {"parent": "task", "reads": ["mart.sales", "ops.locks"]}
    traces.explain_deliveries(graph, {"task": task, "query": query})
    assert graph.edges["mart.sales", "gs://out/sales.csv"]["seen_by"] == ["otel"]
    assert len(graph.edges) == 1


def test_a_failed_task_keeps_its_last_words(recorded):
    (failed,) = [s for s in spans(recorded["report"]).values() if s["name"] == "build"]
    assert failed["status_reason"] == "ValueError: division by zero"
    assert failed["log"]["tail"] == ["ValueError: division by zero"]


def test_the_log_of_a_pod_is_told_apart_from_airflows_own():
    lines = ("::group::Pre Execute", "Filling up", "::endgroup::", "Building pod dbt-1 with")
    lines += (
        "[base] \x1b[91mDatabase Error\x1b[0m",
        "[base]   relation x does not exist",
        "[base]     ^",
    ) * 2
    problem = {"exc_type": "AirflowException", "exc_value": "Pod dbt-1 returned a failure.\nremote_pod: {}"}
    log = [{"event": line, "level": "info"} for line in lines]
    log += [{"event": "Task failed with exception", "level": "error", "error_detail": [problem]}]
    error = "AirflowException: Pod dbt-1 returned a failure."
    assert airflow.last_words(log) == {
        "error": error,
        "log_tail": ["Database Error", "  relation x does not exist"],
        "log_of": 8,
        "pod": "dbt-1",
    }


def test_a_dbt_command_with_nothing_to_build_is_no_run(tmp_path):
    results = json.loads((EXAMPLE / "dbt" / "run_results.json").read_text()) | {"results": []}
    path = tmp_path / "dbt-x1.run_results.json"
    path.write_text(json.dumps(results))
    assert not traces.collect([], EXAMPLE / "dbt", [path], set())
    path.write_text(json.dumps(results | {"error": "Could not connect"}))
    assert len(traces.collect([], EXAMPLE / "dbt", [path], set())) == 1


def test_a_dbt_command_goes_under_the_one_task_it_can_belong_to(tmp_path):
    def task(name: str, start: int, end: int, **more) -> openlineage.Job:
        about = {
            "dagRun": {"dag_id": "shop", "run_id": name},
            "task": {"task_id": "dbt"},
            "taskInstance": more,
        }
        times = (f"2026-12-22T15:{minute}:00Z" for minute in (start, end))
        job = openlineage.Job(
            f"airflow:shop/{name}/dbt", "shop.dbt", "shop", "AIRFLOW", None, *times, "COMPLETE"
        )
        job.outputs, job.facets = {"platform_small.staging.stg_orders"}, {"airflow": about}
        return job

    def roots(*jobs: openlineage.Job, results: Path = EXAMPLE / "dbt" / "run_results.json") -> list[str]:
        known = {"platform_small.staging.stg_orders"}
        found = traces.collect(list(jobs), EXAMPLE / "dbt", [results], known)
        return sorted(t["summary"]["name"] for t in found)

    around, later = task("around", 30, 40), task("later", 50, 55)
    assert roots(around, later) == ["dbt", "dbt"]
    assert roots(around, task("beside", 31, 41)) == ["dbt", "dbt", "dbt build"]

    named = tmp_path / "dbt-x1.run_results.json"
    named.write_text((EXAMPLE / "dbt" / "run_results.json").read_text())
    assert roots(around, task("beside", 31, 41, pod="dbt-x1"), results=named) == ["dbt", "dbt"]

    said = task("around", 30, 40, runs_dbt=True)
    said.outputs = set()
    other = task("beside", 31, 41)
    other.outputs = set()
    assert roots(said, other) == ["dbt", "dbt"]
    said.facets["airflow"]["taskInstance"] = {}  # Python can start dbt without a word about it.
    assert roots(said) == ["dbt"]
    said.start = "2026-12-22T14:00:00Z"  # Something else that happened to run all along is not it.
    said.name, said.facets["airflow"]["task"]["task_id"] = "shop.move", "move"
    assert roots(said) == ["dbt build", "move"]
    # A try is named after its number, so what counts is that its task is named after dbt.
    slow = [task("around", 20 + n, 40, try_number=n) for n in (1, 2)]
    for n, one in enumerate(slow, 1):
        one.run_id, one.outputs, one.start = f"{one.run_id}#{n}", set(), f"2026-12-22T1{n + 2}:00:00Z"
    slow[0].end = "2026-12-22T13:30:00Z"
    assert roots(*slow) == ["dbt"]
    script = openlineage.Job(
        "x1", "load", "load", None, None, later.end, later.end, "COMPLETE", outputs=later.outputs
    )
    assert roots(around, later, script) == ["dbt", "dbt"]
    # It only said when it was done, so the time it took to write is the time of its task.
    (run,) = traces.collect([later, script], EXAMPLE / "dbt", [], later.outputs)
    assert [s["name"] for s in run["spans"] if s.get("writes")] == ["dbt"]

    # Without this, the last try and its own dbt command fail apart, as two problems.
    first, last = (task("around", 20 + n, 40, try_number=n, pod=f"dbt-x{3 - n}") for n in (1, 2))
    first.run_id += "#1"
    last.run_id += "#2"
    (run,) = traces.collect([first, last], EXAMPLE / "dbt", [named], set())
    names = {s["id"]: s["name"] for s in run["spans"]}
    assert next(names[s["parent"]] for s in run["spans"] if s["name"] == "dbt build") == "try 2"


@pytest.mark.parametrize(
    ("then", "expected"),
    [
        ([], "failed"),
        ([("test", "14:06", "ok")], "ok"),
        ([("model", "14:06", "ok")], "ok"),
        ([("model", "14:06", "ok"), ("test", "14:07", "failed")], "failed"),
    ],
)
def test_a_table_is_as_the_last_try_left_it(then, expected):
    def step(n, kind, at, status):
        about = {"writes": ["shop.orders"]} if kind == "model" else {"checks": ["shop.orders"]}
        times = dict.fromkeys(("start", "end"), f"2026-12-22T{at}:00Z")
        return {"id": f"{n}", "parent": "0", "name": kind, "kind": kind, "status": status, **times, **about}

    ran = [("model", "14:00", "ok"), ("test", "14:01", "failed"), *then]
    root = {"id": "0", "name": "shop", "kind": "pipeline", "status": "ok"}
    run = traces.summarise({"id": "x"}, [root, *(step(n, *one) for n, one in enumerate(ran, 1))])
    assert [t["status"] for t in run["summary"]["tables"]] == [expected]


def test_many_quick_queries_show_as_one():
    task = {
        "key": "t",
        "id": "t",
        "trace": "x",
        "parent": None,
        "name": "extract",
        "kind": "task",
        "tool": "airflow",
    }
    task |= {
        "status": "ok",
        "start": "2026-12-22T00:00:00Z",
        "end": "2026-12-22T00:01:00Z",
        "seen_by": ["otel"],
    }
    task |= {"writes": [], "after": []}
    query = task | {"parent": "t", "name": "SELECT", "kind": "query", "tool": "postgres"}
    times = [(1, 1), (2, 2), (3, 3), (4, 9)]
    queries = [
        query
        | {
            "key": f"q{a}",
            "id": f"q{a}",
            "start": f"2026-12-22T00:00:0{a}Z",
            "end": f"2026-12-22T00:00:0{b}Z",
        }
        for a, b in times
    ]
    ((root, members),) = traces._trees({s["key"]: s for s in [task, *queries]})
    _, quick, slow = traces._trace(root, members)["spans"]
    assert (quick["name"], quick["folded"], quick["end"]) == ("3 quick queries", 3, "2026-12-22T00:00:03Z")
    assert slow["name"] == "SELECT"


def test_an_export_names_the_file_it_delivered():
    about = {"bucket": "deliveries", "filename": "sales/2026-12-21.csv", "sql": "select 1"}
    export = {"operator_name": "PostgresToGCSOperator", "state": "success", "rendered_fields": about}
    assert airflow._delivered(export) == "gs://deliveries/sales/2026-12-21.csv"
    assert airflow._delivered(export | {"state": "failed"}) is None


def test_a_task_that_calls_dbt_is_known_by_its_command():
    def runs(**fields):
        return airflow._runs_dbt({"rendered_fields": fields})

    assert runs(bash_command="cd /repo && uv run dbt build --select a")
    assert runs(cmds=["dbt"], arguments=["--quiet", "test"])
    assert not runs(bash_command="python load.py my-dbt build")
    assert not runs()


def test_a_dbt_command_starts_with_its_process():
    key = keys.dbt("1234")
    common = {"key": key, "kind": "command", "tool": "dbt", "status": "ok", "end": "2026-12-22T00:00:30Z"}
    process = common | {"start": "2026-12-22T00:00:01Z", "seen_by": ["otel"]}
    file = common | {"start": "2026-12-22T00:00:09Z", "seen_by": ["dbt"]}
    assert traces.merge({key: process}, {key: file})[key]["start"] == process["start"]
    assert traces.merge({key: file}, {key: process})[key]["start"] == process["start"]


@pytest.mark.parametrize("order", [1, -1])
def test_what_airflow_recorded_of_a_task_counts_whichever_was_read_first(order):
    def job(source: str, **instance) -> openlineage.Job:
        dag = {"dag_id": "shop", "run_id": "1"}
        about = {"dagRun": dag, "task": {"task_id": "load"}, "taskInstance": {"try_number": 1, **instance}}
        times = "2026-12-22T15:00:00Z", "2026-12-22T15:01:00Z"
        return openlineage.Job(
            source,
            "shop.load",
            "shop",
            "AIRFLOW",
            None,
            *times,
            "FAIL",
            facets={"airflow": about},
            source=source,
        )

    told = [
        job("openlineage", log_url="http://a/1"),
        job("airflow", log_url="http://b/1", log_tail=["No disk"]),
    ]
    (span,) = traces.from_jobs(told[::order]).values()
    assert span["log"] == {"url": "http://b/1", "tail": ["No disk"]}


def test_a_cleared_run_goes_on_after_it_had_ended():
    """Its OpenTelemetry span ended the first time. Until it ends again, only Airflow knows of the second."""
    about = {"kind": "pipeline", "tool": "airflow", "queued_at": "2026-12-21T02:00:00Z"}
    first = about | {"status": "failed", "start": "2026-12-21T02:00:00Z", "end": "2026-12-21T02:10:00Z"}
    now = about | {"status": "running", "start": "2026-12-21T08:00:00Z", "end": None}
    merged = traces.merge({"r": first | {"seen_by": ["otel"]}}, {"r": now | {"seen_by": ["airflow"]}})["r"]
    assert (merged["status"], merged["end"]) == ("running", None)


def test_a_run_says_what_airflow_calls_it_unless_that_names_a_secret_table(collect):
    trace = collect(Pipeline("shop", 1).task("load", 1, 2, writes=["dwh.raw.orders"]))["shop"]
    assert trace["summary"]["run_id"] == "run-1"
    trace["spans"][0]["attributes"]["airflow.dag_run.run_id"] = "again for salaries"
    labels = {"sensitivity": "public", "sensitivity_inherited": "public"}
    secret = {"name": "salaries", "sensitivity": "secret", "sensitivity_inherited": "secret"}
    graph = make_graph({"dwh.raw.orders": labels, "dwh.hr.salaries": secret}, [])
    (cut,) = traces_for_audience([trace], graph, "internal")
    assert "salaries" not in json.dumps(cut)
