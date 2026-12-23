import json

import pytest
from conftest import EXAMPLE

from pipeops import dbt, openlineage, traces

RESULTS = json.loads((EXAMPLE / "dbt" / "run_results.json").read_text())
REFUSED = 'Database Error\n  FATAL:  password authentication failed for user "loader"'


def event(name: str, at: str, run="run-1", **data) -> str:
    about = {"name": name, "ts": at, "invocation_id": run, "thread": "Thread-1 (worker)"}
    return json.dumps({"info": about, "data": data})


def _as_protobuf(value):
    return float(value) if isinstance(value, int) else value


def log(run=RESULTS["metadata"]["invocation_id"]) -> list[str]:
    """The log that dbt would have written while it made the results of the example."""
    lines = [
        event(
            "MainReportArgs",
            RESULTS["metadata"]["invocation_started_at"],
            run,
            args={"invocation_command": "dbt build"},
        )
    ]
    for result in RESULTS["results"]:
        times = [t[k] for t in result["timing"] for k in ("started_at", "completed_at")] or ["", ""]
        node = {"unique_id": result["unique_id"], "node_started_at": times[0][:-1], "node_finished_at": ""}
        lines.append(event("NodeStart", times[0], run, node_info=node | {"node_status": "started"}))
        ended = {
            "status": result["status"], "message": result["message"], "timing_info": result["timing"],
            "execution_time": result["execution_time"], "thread": result["thread_id"],
            "adapter_response": {k: _as_protobuf(v) for k, v in result["adapter_response"].items()},
            "num_failures": result["failures"] or 0,
        }  # fmt: skip
        done = node | {"node_status": result["status"], "node_finished_at": times[-1][:-1]}
        lines.append(event("NodeFinished", times[-1], run, node_info=done, run_result=ended))
    return [*lines, event("CommandCompleted", RESULTS["metadata"]["generated_at"], run, command="dbt build")]


def read(tmp_path, *lines: str, name="dbt.log") -> traces.Spans:
    (tmp_path / name).write_text("\n".join(lines))
    return traces.from_dbt(EXAMPLE / "dbt", [tmp_path / name])


def test_the_log_says_the_same_as_the_results(tmp_path):
    def told(spans):  # Only the results hold the SQL. A test that did not fail has 0 or no failures.
        return {
            k: {**s, "attributes": None, "called": None, "failures": s.get("failures") or None}
            for k, s in spans.items()
        }

    saved = traces.from_dbt(EXAMPLE / "dbt", [EXAMPLE / "dbt" / "run_results.json"])
    assert told(read(tmp_path, *log())) == told(saved)


def test_a_run_is_followed_while_it_goes(tmp_path):
    lines = log()
    so_far = [*lines[:4], lines[4][:40]]  # One is done, one began, and the last line is half written.
    command, *steps = sorted(read(tmp_path, "+ dbt build", *so_far).values(), key=lambda s: s["parent"] or "")
    assert (command["status"], command["end"]) == ("running", None)
    assert sorted(s["status"] for s in steps if s["kind"] != "wait") == ["ok", "running"]
    runs = dbt.Runs([tmp_path / "dbt.log"])
    assert len(runs.last) == 1


def test_what_dbt_prints_is_enough(tmp_path):
    key = RESULTS["results"][0]["unique_id"]
    node = {"unique_id": key, "node_started_at": "2026-12-22T00:00:01", "node_finished_at": ""}
    over = node | {"node_finished_at": "2026-12-22T00:00:03"}
    spans = read(
        tmp_path,
        event("LogStartLine", "2026-12-22T00:00:01Z", node_info=node | {"node_status": "started"}),
        event(
            "LogModelResult",
            "2026-12-22T00:00:03Z",
            node_info=over | {"node_status": "error"},
            execution_time=2.0,
        ),
        event(
            "RunResultError",
            "2026-12-22T00:00:04Z",
            node_info=over | {"node_status": "None"},
            msg="no such column",
        ),
        event("EndOfRunSummary", "2026-12-22T00:00:04Z"),
    )
    step = spans[f"dbt:run-1/{key}"]
    assert (step["status"], step["status_reason"], step["end"]) == (
        "failed",
        "no such column",
        "2026-12-22T00:00:03Z",
    )
    assert spans["dbt:run-1"]["status"] == "failed"


def task(dag: str, run: str, start: int, end: int, state="COMPLETE") -> openlineage.Job:
    about = {"dagRun": {"dag_id": dag, "run_id": run}, "task": {"task_id": "dbt"}, "taskInstance": {}}
    times = (f"2026-12-22T15:{minute}:00Z" for minute in (start, end))
    job = openlineage.Job(f"airflow:{dag}/{run}/dbt", f"{dag}.dbt", dag, "AIRFLOW", None, *times, state)
    job.outputs, job.facets = {"platform_small.staging.stg_orders"}, {"airflow": about}
    return job


@pytest.mark.parametrize(("asked", "under"), [("sales", "dbt"), ("stock", None)])
def test_a_refused_run_goes_under_the_task_that_gave_the_same_command_before(tmp_path, asked, under):
    call = "/usr/bin/dbt build --select tag:{} --log-path /logs/{}"
    before = [line.replace("dbt build", call.format("sales", 1), 1) for line in log()]
    after = [
        event("MainReportArgs", "2026-12-22T15:50:10Z", args={"invocation_command": call.format(asked, 2)}),
        event("MainEncounteredError", "2026-12-22T15:50:20Z", exc=REFUSED),
    ]
    (tmp_path / "dbt.log").write_text("\n".join(before + after))
    jobs = [
        task("sales", "1", 30, 40),
        task("sales", "2", 50, 51, "FAIL"),
        task("stock", "2", 50, 51, "FAIL"),
    ]
    known = {"platform_small.staging.stg_orders"}
    found = traces.collect(jobs, EXAMPLE / "dbt", [tmp_path / "dbt.log"], known)
    refused = next(s for t in found for s in t["spans"] if s.get("status_reason"))
    assert "password" in refused["status_reason"]
    trace = next(t for t in found if refused in t["spans"])
    assert trace["spans"][0]["name"] == (under or "dbt build")
