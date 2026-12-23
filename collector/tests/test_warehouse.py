import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import make_graph

from pipeops import origins, warehouse
from pipeops.cli import main
from pipeops.dbt import _columns
from pipeops.values import personal_columns
from pipeops.warehouse import GIB, CannotAsk, TooDear


@pytest.fixture
def bigquery(monkeypatch):
    """Answers like BigQuery's API: every query bills 0.4 GiB, or fails when it may not."""
    asked, bills = [], 2 * GIB // 5

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            job = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(job["configuration"]["query"])
            job |= {"status": {"state": "DONE"}, "statistics": {"query": {"totalBytesBilled": str(bills)}}}
            if int(asked[-1]["maximumBytesBilled"]) < bills:
                told = {
                    "reason": "bytesBilledLimitExceeded",
                    "message": "Query exceeded limit for bytes billed: 1",
                }
                job["status"] |= {"errorResult": told, "errors": [told]}
            self.reply(job)

        def do_GET(self):
            schema = {"fields": [{"name": "word", "type": "STRING"}]}
            rows = [{"f": [{"v": "one"}]}, {"f": [{"v": "two"}]}]
            job = {"projectId": "shop", "jobId": "job", "location": "EU"}
            self.reply(
                {"jobComplete": True, "jobReference": job, "schema": schema, "rows": rows, "totalRows": "2"}
            )

        def reply(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("localhost", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("BIGQUERY_EMULATOR_HOST", f"http://localhost:{server.server_port}")
    yield asked
    server.shutdown()


def test_one_question_can_not_bill_more_than_its_limit(bigquery):
    with warehouse.connect("bigquery://shop") as ask:
        assert ask("select 1") == [("one",), ("two",)]
        ask("select 2")
        with pytest.raises(TooDear):
            ask("select 3")
    left = [round(int(q["maximumBytesBilled"]) / GIB, 1) for q in bigquery]
    assert left == [1, 0.6, 0.2]
    assert bigquery[0]["query"] == "/* pipeops */ select 1"


def test_who_asked_what_is_saved_as_it_comes(bigquery, tmp_path):
    out = tmp_path / "queries.json"
    assert main(["bigquery", "shop", "--region", "eu", "--gib", "2", "--out", str(out)]) == 0
    assert "from `shop`.`region-eu`.INFORMATION_SCHEMA.JOBS" in bigquery[0]["query"]
    assert int(bigquery[0]["maximumBytesBilled"]) == 2 * GIB
    assert out.read_text() == "one\ntwo\n"


def test_the_limit_can_be_another(bigquery):
    with warehouse.connect("bigquery://shop?gib=2.5") as ask:
        ask("select 1")
    assert int(bigquery[0]["maximumBytesBilled"]) == 2.5 * GIB


@pytest.mark.parametrize("url", ["mysql://shop", "bigquery://shop?gib=much"])
def test_what_cannot_be_asked_says_so(url):
    with pytest.raises(CannotAsk), warehouse.connect(url):
        pass


def test_bigquery_gets_types_and_texts_it_accepts():
    assert origins.as_type("x", "NUMERIC(12, 2)", "bigquery") == "round(cast(x as NUMERIC), 2)"
    nested = origins.as_type("x", "STRUCT<a NUMERIC(3), b STRING(9)>", "bigquery")
    assert nested == "cast(x as STRUCT<a NUMERIC, b STRING>)"
    assert origins.literal(r"it's a \ here", "bigquery") == r"'it\'s a \\ here'"


def test_fields_inside_a_column_are_part_of_it():
    person = "STRUCT<city STRING, email STRING>"
    listed = {"id": {"type": "INT64"}, "who": {"type": person}, "Who.email": {"type": "STRING"}}
    declared = {
        "who": {"description": "The buyer"},
        "who.city": {"description": "Theirs", "meta": {"pii": True}},
    }
    columns = _columns({"columns": declared}, {"columns": listed | {"<unknown>": {"type": "?"}}})
    assert columns == [
        {"name": "id", "type": "INT64"},
        {"name": "who", "type": person, "description": "The buyer", "pii": True},
    ]
    del columns[1]["pii"]
    assert personal_columns(make_graph({"orders": {"columns": columns}}, [])) == {("orders", "who")}
