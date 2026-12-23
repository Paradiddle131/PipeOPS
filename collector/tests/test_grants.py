import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import Quiet, make_graph

from pipeops import grants
from pipeops.cli import main
from pipeops.config import Config

CUSTOMERS, SALES, PAY = "shop.main.customers", "shop.main.daily", "shop.main.pay"
RIGHTS = """
create schema main; create schema shut;
create table main.customers (id int, "Email" text); create table main.daily (net int); create table main.pay (net int);
create table shut.hidden (id int); create view main.seen as select id from main.customers;
create role analysts; create role lead in role analysts; create role robot login; create role nobody login;
create role ada login in role lead; create role asks login noinherit in role analysts; create role root login superuser;
create role reads_all login in role pg_read_all_data;
grant usage on schema main to public;
grant select on main.customers to analysts; grant select (id) on main.customers to robot;
grant select on main.daily to public; grant select on shut.hidden to public;
alter table main.customers enable row level security;
"""


@pytest.fixture(scope="session")
def postgres(tmp_path_factory):
    """A real one: only it can tell what its rights add up to."""
    found = [*Path("/usr/lib/postgresql").glob("*/bin"), *filter(None, [shutil.which("initdb")])]
    if not found:
        pytest.skip("no Postgres on this machine")
    tools = max(found, key=str) if found[0].is_dir() else Path(found[0]).parent
    home = Path("/tmp") / f"pipeops-pg-{os.getpid()}"  # A socket needs a short path.
    home.mkdir()
    as_user = {}
    if os.geteuid() == 0:  # Postgres refuses to run as root.
        shutil.chown(home, "postgres")
        as_user = {"user": "postgres", "cwd": "/"}

    def run(tool: str, *args: str, **more) -> None:
        subprocess.run([tools / tool, *args], check=True, capture_output=True, text=True, **as_user, **more)

    try:
        run("initdb", "-D", f"{home}/data", "-A", "trust", "-U", "postgres", "--no-sync")
        run("pg_ctl", "-D", f"{home}/data", "-w", "-l", f"{home}/log", "-o", f"-h '' -k {home}", "start")
        run("createdb", "-h", str(home), "-U", "postgres", "shop")
        run("psql", "-h", str(home), "-U", "postgres", "-v", "ON_ERROR_STOP=1", "shop", input=RIGHTS)
        yield f"postgresql://nobody@/shop?host={home}"
        run("pg_ctl", "-D", f"{home}/data", "-m", "immediate", "stop")
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_postgres_says_who_may_read_through_whatever_role(postgres, tmp_path):
    out = tmp_path / "grants.json"
    assert main(["grants", postgres, "--out", str(out)]) == 0
    saved = json.loads(out.read_text())
    may = {(r["who"], r.pop("table")): {k: v for k, v in r.items() if k != "who"} for r in saved["rights"]}
    assert may["ada", CUSTOMERS] == {"by": ["analysts"], "some_rows": True}
    assert may["asks", CUSTOMERS] == {
        "by": ["analysts"],
        "some_rows": True,
    }  # Has to become one of them first.
    assert may["robot", CUSTOMERS] == {"columns": ["id"], "some_rows": True}
    assert may["nobody", SALES] == {"by": ["everyone"]}
    assert not {("nobody", CUSTOMERS), ("nobody", PAY), ("nobody", "shop.shut.hidden")} & may.keys()
    everything = [a["who"] for a in saved["accounts"] if a.get("everything")]
    assert everything == ["postgres", "reads_all", "root"]


@pytest.fixture
def bigquery(serve, monkeypatch):
    """Two datasets, as BigQuery's API describes them. `answers` is what it says of rights on single tables."""
    readers = [
        {"role": "READER", "specialGroup": "projectReaders"},
        {"role": "WRITER", "groupByEmail": "analysts@shop.example"},
        {"view": {"projectId": "shop", "datasetId": "main", "tableId": "seen"}},
    ]
    answers = {"policy": {"bindings": [{"role": "roles/bigquery.dataViewer", "members": ["allUsers"]}]}}

    class Handler(Quiet):
        def do_GET(self):
            path = self.path.partition("?")[0]
            dataset, table = {"projectId": "shop", "datasetId": "main"}, {"tableId": "customers"}
            if path.endswith("/datasets"):
                self.reply({"datasets": [{"datasetReference": dataset}]})
            elif path.endswith("/tables"):
                self.reply({"tables": [{"tableReference": dataset | table}]})
            elif path.endswith("/customers"):
                tag = {"names": ["projects/shop/locations/eu/taxonomies/1/policyTags/2"]}
                fields = [{"name": "Email", "type": "STRING", "policyTags": tag}]
                self.reply({"tableReference": dataset | table, "schema": {"fields": fields}})
            else:
                self.reply({"datasetReference": dataset, "access": readers})

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.reply(answers["policy"] or {}, 200 if answers["policy"] else 403)

        def reply(self, body, status=200):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

    monkeypatch.setenv("BIGQUERY_EMULATOR_HOST", serve(Handler))
    return answers


def test_bigquery_adds_up_project_dataset_and_table(bigquery, tmp_path):
    policy = tmp_path / "policy.json"
    members = {
        "roles/viewer": ["user:Vera@shop.example"],
        "roles/bigquery.jobUser": ["user:zoe@shop.example"],
    }
    policy.write_text(json.dumps({"bindings": [{"role": r, "members": m} for r, m in members.items()]}))
    saved = grants.fetch("bigquery://shop", policy)
    assert {r["who"]: r.get("by") for r in saved["rights"]} == {
        "vera@shop.example": ["rights on the dataset"],
        "analysts@shop.example": ["rights on the dataset"],
        "everyone": None,
    }
    assert all(r["unsure"] == ["email"] for r in saved["rights"])
    assert {a["who"] for a in saved["accounts"] if a.get("group")} == {"analysts@shop.example", "everyone"}


def test_what_bigquery_does_not_tell_is_said(bigquery):
    bigquery["policy"] = None
    saved = grants.fetch("bigquery://shop")
    assert {"rights on the project (--policy)", "rights on single tables"} <= set(saved["lacks"])
    assert "readers of the project" in [r["who"] for r in saved["rights"]]


@pytest.fixture
def graph():
    columns = [{"name": "id"}, {"name": "email", "pii": True}]
    nodes = {
        CUSTOMERS: {"columns": columns, "sensitivity": "confidential"},
        PAY: {"sensitivity": "secret"},
        SALES: {"sensitivity": "public"},
        "consumer:bot": {"stage": "output"},
        "account:ada": {"stage": "output", "kind": "account"},
    }
    return make_graph(nodes, [(CUSTOMERS, "consumer:bot"), (CUSTOMERS, "account:ada")])


def _add(graph, tmp_path, rights, config=None, accounts=()):
    named = {r["who"]: {"who": r["who"]} for r in rights} | {a["who"]: a for a in accounts}
    file = tmp_path / "grants.json"
    file.write_text(json.dumps({"asked_at": "2026-12-22", "accounts": [*named.values()], "rights": rights}))
    grants.add(graph, file, config or Config())
    return graph.access["rights"]


def test_a_table_is_open_to_more_than_its_label(graph, tmp_path):
    rights = [
        {"who": who, "table": at} for who in ("ada", "ben", "cy", "pipeline") for at in (CUSTOMERS, PAY)
    ]
    rights += [{"who": "robot", "table": CUSTOMERS, "columns": ["id"]}]
    rights += [{"who": "dan", "table": at, "by": ["everyone"]} for at in (CUSTOMERS, SALES)]
    config = Config(
        accounts=["pipeline"],
        cleared={"analysts": "confidential", "ben": "internal", "robot": "internal"},
    )
    found = _add(graph, tmp_path, rights, config, [{"who": "ada", "roles": ["analysts"]}])
    # Nobody said what cy may see, and robot can't get to what makes the table strict.
    assert found["above"] == [[CUSTOMERS, "ben"], [CUSTOMERS, "dan"], [PAY, "ada"], [PAY, "ben"]]
    assert "pipeline" not in json.dumps(found)


def test_personal_data_got_to_whom(graph, tmp_path):
    seen = {"who": "ada", "node": "account:ada", "table": CUSTOMERS, "personal": ["email"]}
    graph.access["reads"] = [seen]
    ada, bot = [
        {"node": at, "personal": [[CUSTOMERS, "email"]], "to": []} for at in ("account:ada", "consumer:bot")
    ]
    grants.add(graph, None, Config())
    assert grants.given(graph, {"consumer:bot": "bot"}) == [bot, ada]
    _add(graph, tmp_path, [{"who": "bot", "table": CUSTOMERS, "columns": ["id"]}])
    assert grants.given(graph, {"consumer:bot": "bot"}) == [ada]  # The warehouse keeps the address from it.
    graph.access["reads"] = [{**seen, "personal": []}]
    assert grants.given(graph, {"consumer:bot": "bot"}) == []
