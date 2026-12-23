import json

import pytest

from pipeops import kubernetes, otel, sql, traces

RUN = {"airflow.dag_id": "shop", "airflow.dag_run.run_id": "scheduled__2026-12-22T00:00:00+00:00"}
RUN_KEY = "airflow:shop/scheduled__2026-12-22T00:00:00+00:00"
AIRFLOW, DBT, SERVICE = "airflow", "dbt", "loader"


class Trace:
    """Writes the spans of one trace the way the OpenTelemetry collector does."""

    def __init__(self, file):
        self.file, self.count, self.id = file, 0, "a" * 32

    def span(
        self, name, start, end, inside=None, by=AIRFLOW, side=1, scope="", error=None, pod=None, **about
    ):
        self.count += 1
        resource = {"service.name": by} | ({"k8s.pod.name": pod} if pod else {})
        span = {
            "traceId": self.id, "spanId": f"{self.count:016x}", "parentSpanId": inside or "", "name": name,
            "kind": side, "startTimeUnixNano": str(int(start * 1e9)), "endTimeUnixNano": str(int(end * 1e9)),
            "attributes": self._list(about), "status": {"code": 2, "message": error} if error else {},
        }  # fmt: skip
        found = {"scope": {"name": scope}, "spans": [span]}
        line = {"resourceSpans": [{"resource": {"attributes": self._list(resource)}, "scopeSpans": [found]}]}
        with self.file.open("a") as out:
            out.write(json.dumps(line) + "\n")
        return span["spanId"]

    def task(self, name, start, end, inside, state="success", attempt=1):
        about = RUN | {
            "airflow.task_id": name,
            "airflow.task_instance.map_index": -1,
            "airflow.task_instance.try_number": attempt,
        }
        queue = self.span(
            f"task_run.{name}", start, end, inside, **about | {"airflow.task_instance.state": state}
        )
        return self.span(f"worker.{name}", start + 2, end + 1, queue, scope="airflow.sdk.runner", **about)

    @staticmethod
    def _list(about):
        kinds = {int: "intValue", str: "stringValue"}
        return [
            {"key": k, "value": {kinds[type(v)]: str(v) if isinstance(v, int) else v}}
            for k, v in about.items()
        ]


@pytest.fixture
def trace(tmp_path):
    return Trace(tmp_path / "spans.jsonl")


def by_name(trace, pods=()):
    spans = otel.collect([trace.file])
    for span in spans.values():
        span["pod"] = span.get("pod") or (span["tool"] == "airflow" and pods and "build-x1") or None
    spans = spans | kubernetes.collect(list(pods), spans)
    traces._move_into_pods(spans)
    return {s["name"]: s | {"above": spans.get(s["parent"], {}).get("name")} for s in spans.values()}


def test_a_task_waits_in_the_queue_and_then_runs(trace):
    root = trace.span("dag_run.shop", 0, 60, **RUN)
    trace.task("load", 1, 10, root)
    task = by_name(trace)["load"]
    assert [task[k][14:19] for k in ("queued_at", "start", "end")] == ["00:01", "00:03", "00:11"]
    assert (task["above"], task["status"]) == ("shop", "ok")


def test_a_request_is_one_step_that_says_what_it_loaded(trace):
    worker = trace.task("load", 1, 10, None)
    step = trace.span("task.execute", 3, 9, worker, scope="airflow.sdk.runner")
    ask = trace.span("POST", 4, 9, step, side=3, **{"http.url": "http://loader/extract"})
    serve = trace.span("POST /extract", 4, 9, ask, SERVICE, 2, **{"http.route": "/extract", "rows": 7})
    bucket = {"http.url": "http://gcs/upload/storage/v1/b/staging/o", "http.request.body.size": 90}
    trace.span("POST", 5, 6, serve, SERVICE, 3, **bucket, **{"http.method": "POST"})
    insert = {"db.statement": 'INSERT INTO "raw"."orders" VALUES (%s)', "db.name": "shop"}
    trace.span("INSERT", 6, 7, serve, SERVICE, 3, **insert)
    spans = by_name(trace)
    load = spans["loader /extract"]
    assert (load["kind"], load["above"], load["rows"], load["bytes"]) == ("load", "load", 7, 90)
    assert load["writes"] == ["shop.raw.orders"]
    assert (
        spans["upload to gs://staging"]["above"] == spans["insert into raw.orders"]["above"] == load["name"]
    )


def test_a_failure_deep_inside_a_task_is_told_on_the_task(trace):
    worker = trace.task("load", 1, 10, None, state="failed")
    trace.span("task.execute", 3, 9, worker, scope="airflow.sdk.runner", error="connection refused")
    task = by_name(trace)["load"]
    assert (task["status"], task["status_reason"]) == ("failed", "connection refused")


def test_dbt_starts_with_its_process_and_its_nodes_have_their_own_names(trace):
    worker = trace.task("build", 1, 30, None)
    process = trace.span("dbt build", 5, 28, worker, DBT)
    command = trace.span("dbt.invocation", 15, 27, process, DBT, command="build", invocation_id="i-1")
    model = {"unique_id": "model.shop.orders", "node_outcome": "success"}
    where = {"database": "shop", "schema": "mart", "identifier": "orders"}
    trace.span("model.shop.orders", 20, 26, command, DBT, **model, **where)
    spans = by_name(trace)
    assert spans["orders"]["key"] == "dbt:i-1/model.shop.orders"
    assert (spans["orders"]["writes"], spans["orders"]["above"]) == (["shop.mart.orders"], "dbt build")
    assert [spans["dbt starts up"][k][14:19] for k in ("start", "end")] == ["00:05", "00:20"]


def test_what_a_killed_pod_had_sent_is_found_inside_it(trace, tmp_path):
    trace.task("build", 1, 30, None, state="failed")
    model = {"unique_id": "model.shop.orders", "node_outcome": "success"}
    trace.span("model.shop.orders", 20, 26, "f" * 16, DBT, pod="build-x1", **model)
    labels = {
        "dag_id": "shop", "task_id": "build", "try_number": "1",
        "run_id": kubernetes._label("scheduled__2026-12-22T00:00:00+00:00"),
    }  # fmt: skip
    at = "1970-01-01T00:00:{:02d}Z".format
    killed = {"exitCode": 137, "reason": "OOMKilled", "startedAt": at(6), "finishedAt": at(27)}
    pod = {
        "kind": "Pod",
        "metadata": {"name": "build-x1", "namespace": "jobs", "labels": labels, "creationTimestamp": at(3)},
        "spec": {"nodeName": "node-1", "containers": [{"image": "dbt:1"}]},
        "status": {
            "containerStatuses": [{"name": "base", "state": {"terminated": killed}}],
            "conditions": [{"type": "PodScheduled", "status": "True", "lastTransitionTime": at(4)}],
        },
    }
    file = tmp_path / "pods.json"
    file.write_text(json.dumps({"type": "ADDED", "object": pod}, indent=1) + json.dumps({"items": []}))
    spans = by_name(trace, [file])
    assert (spans["orders"]["above"], spans["pod"]["above"]) == ("pod", "build")
    assert (spans["pod"]["status"], spans["pod"]["status_reason"]) == ("failed", "OOMKilled, exit code 137")
    waits = ("find a node", "start container", "wrap up the pod")
    assert [spans[k]["start"][17:19] for k in waits] == ["03", "04", "27"]


def test_a_service_talking_to_itself_is_not_a_run(trace):
    trace.span("GET /health", 0, 1, by=SERVICE, side=2)
    assert otel.collect([trace.file]) == {}


VIEW = "/* x */ create view a.v as (with s as (select 1) select * from raw.a, s)"
NEW = '"db"."a"."t__dbt_tmp"'
FILLED = f'create table {NEW} (n int); insert into {NEW} select 1 from "db"."raw"."a"'


@pytest.mark.parametrize(
    ("statement", "name", "reads", "writes"),
    [
        ("select 1", sql.HOUSEKEEPING, [], []),
        ("SELECT * FROM raw.a JOIN raw.b USING (id)", "select from raw.a", ["db.raw.a", "db.raw.b"], []),
        (VIEW, "create a.v", ["db.raw.a"], ["db.a.v"]),
        (FILLED, "create a.t", ["db.raw.a"], ["db.a.t"]),
        ("CREATE TABLE IF NOT EXISTS a.t (n int)", sql.HOUSEKEEPING, [], []),
        ("COPY (SELECT * FROM a.t) TO STDOUT", "copy a.t", ["db.a.t"], []),
        ("copy a.t (n) from stdin", "copy a.t", [], ["db.a.t"]),
        ("select * from pg_catalog.pg_tables", sql.HOUSEKEEPING, [], []),
    ],
)
def test_a_statement_in_a_few_words(statement, name, reads, writes):
    assert sql.describe(statement, "db") == (name, reads, writes)


def test_a_run_that_was_cleared_keeps_its_id(trace):
    for trace.id, begin in (("a" * 32, 0), ("b" * 32, 100)):
        root = trace.span("dag_run.shop", begin, begin + 60, **RUN)
        trace.task("load", begin + 1, begin + 10, root, attempt=begin // 100 + 1)
    assert (by_name(trace)["shop"]["trace"], by_name(trace)["load"]["above"]) == ("a" * 32, "shop")


def test_a_run_that_has_not_ended_still_holds_its_tasks(trace):
    trace.task("load", 1, 10, "e" * 16)
    trace.task("build", 11, 20, "e" * 16)
    spans = by_name(trace)
    assert (spans["shop"]["status"], spans["shop"]["end"]) == ("unknown", None)
    assert spans["load"]["above"] == spans["build"]["above"] == "shop"


def test_a_task_stopped_while_it_waits_elsewhere_holds_that_wait(trace):
    about = {"airflow.task_instance.map_index": 1, "airflow.task_instance.try_number": 1}
    trace.span("trigger.arrival", 1, 90, "e" * 16, **RUN, **about, **{"airflow.task_id": "arrival"})
    spans = by_name(trace)
    assert (spans["deferred"]["above"], spans["arrival"]["above"]) == ("arrival", "shop")
    assert (spans["arrival"]["key"], spans["arrival"]["status"]) == (f"{RUN_KEY}/arrival[1]#1", "unknown")
