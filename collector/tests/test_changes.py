import json
import subprocess
from pathlib import Path

import pytest
from conftest import make_graph
from test_metrics import model, simple

from pipeops import metrics
from pipeops.audience import changes_for_audience
from pipeops.breaks import say
from pipeops.changes import Changes, Sources, arrived, first_runs
from pipeops.config import Config
from pipeops.keys import code_name
from pipeops.reach import tables, uses
from pipeops.repo import Repo

ORDERS = "select id, amount, {{ day('at') }} as day from {{ source('raw', 'orders') }}"
SALES = "select day, sum(amount) as total, count(*) as orders from {{ ref('orders') }} group by day"
FILES = {
    "dbt/dbt_project.yml": "name: shop\nvars: {limit: 5}\n",
    "dbt/macros/dates.sql": "{% macro day(c) %}cast({{ c }} as date){% endmacro %}",
    "dbt/models/orders.sql": ORDERS,
    "dbt/models/sales.sql": SALES,
    "dbt/models/top.sql": "select * from {{ ref('sales') }} limit {{ var('limit') }}",
    "dbt/models/terms.sql": "{% for m in graph.nodes %}select 1{% endfor %}",
    "dbt/models/models.yml": "models: [{name: sales, description: Sales}]",
    "dbt/seeds/zones.csv": "id,name\n1,North\n",
    "dags/shop_daily.py": "limit = 5\n",
    "load/till.py": '"""Loads the till."""\npages = 1\n',
}
TABLES = {"orders": "model", "sales": "model", "top": "model", "terms": "model", "zones": "seed"}


class Shop:
    def __init__(self, path: Path):
        self.path, self.versions, self.time = path / "repo", path / "versions", 0
        self.path.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("Start", **FILES)
        (path / "manifest.json").write_text(
            json.dumps({"metadata": {"project_name": "shop", "adapter_type": "postgres"}})
        )
        nodes = {f"w.s.{n}": {"dbt_id": f"{kind}.shop.{n}"} for n, kind in TABLES.items()}
        links = [("w.raw.orders", "w.s.orders"), ("w.s.orders", "w.s.sales"), ("w.s.sales", "w.s.top")]
        self.graph = make_graph({"w.raw.orders": {"stage": "raw"}, **nodes}, links)
        for node in self.graph.nodes.values():
            node["sensitivity_inherited"] = "public"
        self.github, self.config = {}, Config(code=[{"file": "load/{what}.py", "writes": "ds:raw.orders"}])

    def git(self, *command: str) -> str:
        self.time += 60
        when = f"2026-12-20T10:{self.time // 60:02}:00+00:00"
        env = {
            "GIT_COMMITTER_DATE": when,
            "GIT_AUTHOR_DATE": when,
            "HOME": str(self.path),
            "PATH": "/usr/bin:/bin",
        }
        who = ["-c", "user.name=Someone", "-c", "user.email=someone@example.com"]
        done = subprocess.run(["git", *who, *command], cwd=self.path, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(self, message: str, **files: str | None) -> str:
        for name, text in files.items():
            path = self.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink() if text is None else path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def compile(self, commit: str, config: dict | None = None, **queries: str) -> None:
        """What `dbt compile` would have written for the dbt folder of this commit."""
        nodes = {
            f"model.shop.{name}": {
                "unique_id": f"model.shop.{name}", "resource_type": "model", "name": name, "alias": name,
                "database": "w", "schema": "s", "compiled_code": sql, "columns": {},
                "config": (config or {}).get(name, {}),
                "depends_on": {"nodes": []},
            }
            for name, sql in queries.items()
        }  # fmt: skip
        folder = self.versions / self.git("rev-parse", f"{commit}:dbt")
        folder.mkdir(parents=True)
        about = {"project_name": "shop", "adapter_type": "postgres"}
        (folder / "manifest.json").write_text(json.dumps({"metadata": about, "nodes": nodes, "sources": {}}))

    def reader(self) -> Changes:
        sources = Sources(Repo(self.path), self.github, self.versions, "main")
        return Changes(sources, self.path.parent, self.graph, {"shop_daily"}, self.config)

    def touched(self) -> dict[str, dict]:
        """By the last change, which table is touched and how."""
        return {t["node"].split(".")[-1]: t for t in self.reader().collect()[0].get("touches", [])}


@pytest.fixture
def repo(tmp_path: Path) -> Shop:
    return Shop(tmp_path)


def test_a_change_to_a_query_touches_its_own_table_only(repo: Shop):
    repo.commit("Count less", **{"dbt/models/sales.sql": SALES.replace("count(*)", "count(id)")})
    assert repo.touched() == {"sales": {"node": "w.s.sales", "how": "query", "sure": "likely"}}


def test_comments_and_layout_touch_nothing(repo: Shop):
    repo.commit("Say more", **{"dbt/models/sales.sql": "-- By day.\n" + SALES.replace(" from", "\n  from")})
    assert repo.reader().collect() == []


def test_a_macro_touches_the_tables_that_use_it(repo: Shop):
    macro = "{% macro day(c) %}cast({{ c }} at time zone 'UTC' as date){% endmacro %}"
    repo.commit("Days in UTC", **{"dbt/macros/dates.sql": macro})
    assert repo.touched() == {
        "orders": {"node": "w.s.orders", "how": "macro", "sure": "likely", "via": "day"}
    }


def test_a_setting_touches_the_tables_that_read_it(repo: Shop):
    repo.commit("Show ten", **{"dbt/dbt_project.yml": "name: shop\nvars: {limit: 10}\n"})
    assert repo.touched()["top"]["via"] == "limit"
    assert list(repo.touched()) == ["top"]


def test_a_seed_and_what_is_made_from_the_whole_project(repo: Shop):
    repo.commit("South", **{"dbt/seeds/zones.csv": "id,name\n1,South\n"})
    assert repo.touched()["zones"]["how"] == "seed"
    repo.commit("Describe", **{"dbt/models/models.yml": "models: [{name: sales, description: Sales by day}]"})
    assert repo.touched() == {"terms": {"node": "w.s.terms", "how": "project", "sure": "guess"}}


def test_settings_with_braces_in_them_are_not_the_query(repo: Shop):
    config = "{{ config(tags=['a'], post_hook=\"{{ grant() }}\") }}\n"
    repo.commit("Grant", **{"dbt/models/sales.sql": config + SALES})
    assert repo.touched()["sales"]["how"] == "config"


def test_files_outside_dbt_name_a_pipeline_or_a_table(repo: Shop):
    repo.commit("Run more", **{"dags/shop_daily.py": "limit = 6\n"})
    assert repo.reader().collect()[0]["runs"] == ["shop_daily"]
    repo.commit("Load more", **{"load/till.py": "pages = 2\n"})
    assert repo.touched()["orders"] == {"node": "w.raw.orders", "how": "load", "sure": "likely"}
    before = len(repo.reader().collect())
    repo.commit("Explain", **{"load/till.py": '"""Loads the till, page by page."""\npages = 2  # Two.\n'})
    assert len(repo.reader().collect()) == before


def test_compiled_queries_say_which_columns_and_drop_what_gives_the_same(repo: Shop):
    old = {
        "orders": "select id, amount from w.raw.orders",
        "sales": "with x as (select * from w.s.orders) select id, sum(amount) as total from x group by id",
        "top": "select id from w.s.orders where id > 1 and amount > 0",
    }
    start = repo.git("rev-parse", "HEAD")
    new = repo.commit("Tidy", **{"dbt/macros/dates.sql": "{% macro day(c) %}{{ c }}::date{% endmacro %}",
                                 "dbt/models/sales.sql": SALES + " "})  # fmt: skip
    repo.compile(start, **old)
    renamed = old["sales"].replace(" x ", " orders ").replace("from x", "from orders")
    repo.compile(new, orders="select id, amount * 2 as amount from w.raw.orders", sales=renamed,
                 top="select id from w.s.orders where (amount > 0) and id > 1")  # fmt: skip
    assert repo.touched() == {
        "orders": {"node": "w.s.orders", "how": "macro", "sure": "known", "via": "day", "columns": ["amount"]}
    }


def test_a_left_join_on_a_unique_key_only_brings_columns(repo: Shop):
    old = "select o.id, o.amount from w.raw.orders as o"
    totals = "(select id, max(day) as day from w.raw.days group by id)"
    start = repo.git("rev-parse", "HEAD")
    new = repo.commit("Add the day", **{"dbt/models/orders.sql": ORDERS + " limit 9"})
    repo.compile(start, orders=old)
    repo.compile(
        new,
        orders=f"select o.id, o.amount, d.day from w.raw.orders as o left join {totals} as d on d.id = o.id",
    )
    assert repo.touched()["orders"]["columns"] == ["day"]


def test_an_open_pull_request_shows_what_it_reaches_adds_and_breaks(repo: Shop):
    base = repo.git("rev-parse", "HEAD")
    repo.git("checkout", "-q", "-b", "feature")
    head = repo.commit("Rename", **{"dbt/models/orders.sql": ORDERS.replace("amount", "amount as euros"),
                                    "dbt/models/staging/late.sql": "select 1 from {{ ref('orders') }}",
                                    "dbt/models/fines.sql": "select 1 from {{ ref('late') }}"})  # fmt: skip
    repo.git("checkout", "-q", "main")
    repo.compile(
        base, orders="select id, amount from w.raw.orders", sales="select sum(amount) as t from w.s.orders"
    )
    repo.compile(head, orders="select id, amount as euros from w.raw.orders",
                 sales="select sum(amount) as t from w.s.orders",
                 late="select 1 as one from w.s.orders")  # fmt: skip
    repo.graph.column_edges = {("w.s.orders", "amount", "w.s.sales", "t", "aggregation")}
    pull = {"number": 7, "title": "Rename", "state": "open", "updated_at": "2026-12-21T10:00:00Z", "url": "u"}
    repo.github = {"pulls": [{**pull, "head": head, "base": base, "checks": {"state": "failed", "ran": 2}}]}
    [change] = repo.reader().collect()
    assert (change["id"], change["state"], change["checks"]["state"]) == ("pull-7", "open", "failed")
    assert change["reaches"] == ["w.s.sales", "w.s.top"]
    assert change["adds"] == [
        {"name": "fines", "stage": "mart", "reads": [], "after": ["late"], "sensitivity": "confidential"},
        {"name": "late", "stage": "staging", "reads": ["w.s.orders"], "sensitivity": "confidential"},
    ]
    assert change["breaks"] == [{"node": "w.s.sales", "from": "w.s.orders", "column": "amount"}]


def test_columns_that_go_come_or_get_another_name_and_who_reads_them(repo: Shop):
    base = repo.git("rev-parse", "HEAD")
    head = repo.commit("Rename", **{"dbt/models/orders.sql": ORDERS.replace("amount", "amount as euros")})
    rest = {
        "sales": "select sum(amount) as t from w.s.orders",
        "top": "select * from w.s.orders",
        "terms": "select no_such_function( from w.s.orders",
    }
    repo.compile(base, orders="select id, amount, note, 1 as one from w.raw.orders", **rest)
    grows = {"orders": {"materialized": "incremental"}}
    new = "select id, amount as euros, 1 as one, 2 as two from w.raw.orders"
    repo.compile(head, grows, orders=new, **rest)
    report, account = "report:1", "account:ann"
    repo.graph.link("w.s.orders", "w.s.terms", ["dbt"])
    for at in (report, account, "report:2"):
        repo.graph.nodes[at] = {"id": at, "stage": "output"}
        repo.graph.link("w.s.orders", at, ["bi"])
    repo.graph.column_edges = {("w.s.orders", "note", report, "*", "identity")}
    repo.graph.access = {"reads": [{"who": "Ann", "table": "w.s.orders", "columns": ["amount"]}]}
    [change] = repo.reader().collect()
    orders = {"node": "w.s.orders"}
    unsure = ["report:2", "w.s.terms"]
    assert [c for c in change["columns"] if c["node"] == "w.s.orders"] == [
        {**orders, "column": "note", "is": "gone", "readers": [report, "w.s.top"], "unsure": unsure,
         "grows": "fails"},
        {**orders, "column": "amount", "is": "renamed", "to": "euros", "grows": "fails",
         "readers": [account, "w.s.sales", "w.s.top"], "unsure": unsure},
        {**orders, "column": "two", "is": "new", "grows": "missing"},
    ]  # fmt: skip
    # Its own code stays the same, but `select *` hands on what is left.
    assert [(c["column"], c["is"]) for c in change["columns"] if c["node"] == "w.s.top"] == [
        ("note", "gone"), ("amount", "renamed"), ("two", "new"),
    ]  # fmt: skip
    assert [(b["node"], b["column"]) for b in change["breaks"]] == [
        ("w.s.sales", "amount"), (report, "note"), (account, "amount"),
    ]  # fmt: skip


def test_after_a_run_a_column_can_still_be_as_it_was(tmp_path: Path):
    place = {"database": "w", "schema": "s", "name": "orders"}
    catalog = {
        "metadata": {"generated_at": "2026-12-21T00:00:00Z"},
        "nodes": {"m": {"metadata": place, "columns": dict.fromkeys(["ID", "NOTE", "BACK"], {})}},
    }
    (tmp_path / "catalog.json").write_text(json.dumps(catalog))

    def change(at: str, **columns: str) -> dict:
        found = [{"node": "w.s.orders", "column": c, "is": how} for c, how in columns.items()]
        return {"first_run": {"at": at}, "columns": found}

    changes = [change("2026-12-20T09:00:00Z", back="new"),
               change("2026-12-20T08:00:00Z", back="gone", note="gone", old="gone", late="new", id="new"),
               change("2026-12-22T00:00:00Z", x="new")]  # fmt: skip
    arrived(changes, tmp_path)
    assert [c["column"] for ch in changes for c in ch["columns"] if c.get("not_yet")] == ["note", "late"]


def test_a_merge_is_one_change_with_its_number_and_title(repo: Shop):
    repo.git("checkout", "-q", "-b", "feature")
    for limit in (6, 7):
        repo.commit("Step", **{"dbt/dbt_project.yml": f"name: shop\nvars: {{limit: {limit}}}\n"})
    repo.git("checkout", "-q", "main")
    repo.git(
        "merge", "-q", "--no-ff", "-m", "Merge pull request #12 from me/feature\n\nShow seven", "feature"
    )
    [change] = repo.reader().collect()
    assert (change["number"], change["title"]) == (12, "Show seven")


def test_reach_follows_only_the_changed_columns():
    graph = make_graph({n: {} for n in "abcd"}, [("a", "b"), ("a", "c"), ("b", "d")])
    graph.column_edges = {
        ("a", "x", "b", "x", "identity"), ("a", "y", "c", "y", "identity"), ("b", "x", "d", "*", "filter"),
    }  # fmt: skip
    assert tables(uses(graph), {"a": ["x"]}) == ["a", "b", "d"]
    assert sorted(tables(uses(graph), {"a": ["*"]})) == ["a", "b", "c", "d"]


def ran(number: int, minute: int, sql: str) -> dict:
    span = {"status": "ok", "start": f"2026-12-20T12:{minute:02}:00Z", "writes": ["t"]}
    return {
        "summary": {"id": f"{number:032}"},
        "spans": [{**span, "attributes": {"dbt.code": code_name(sql)}}],
    }


def test_a_merge_counts_as_live_only_when_a_run_has_its_code():
    change = {"id": "c", "commit": "c", "state": "merged", "at": "2026-12-20T12:10:00Z",
              "touches": [{"node": "t", "how": "query"}]}  # fmt: skip
    runs = [ran(1, 0, "old"), ran(2, 20, "old")]
    waiting, live, guessed = dict(change), dict(change), dict(change)
    codes = {("c", "t"): (code_name("old"), code_name("new"), change["at"])}
    first_runs([waiting], runs, codes)
    assert waiting["not_yet"] and "first_run" not in waiting
    first_runs([live], [*runs, ran(3, 40, "new")], codes)
    assert live["first_run"]["trace"].endswith("3") and live["first_run"]["sure"] == "known"
    first_runs([guessed], [*runs, ran(3, 40, "new")], {})
    assert guessed["first_run"]["sure"] == "likely"


def test_a_new_table_is_as_strict_as_its_label_or_as_what_it_reads(repo: Shop):
    repo.graph.nodes["w.raw.orders"] |= {
        "dbt_id": "source.shop.raw.orders",
        "sensitivity_inherited": "secret",
    }
    repo.config.unlabelled = "public"
    about = "models: [{name: told, config: {meta: {sensitivity: internal}}}]\n"
    sources = "sources: [{name: hr, meta: {sensitivity: secret}, tables: [{name: pay}]}]\n"
    queries = {
        "free": "select 1 from {{ ref('orders') }}",
        "raw": "select 1 from {{ source('raw', 'orders') }}",
        "told": "select 1 from {{ ref('raw') }}",
        "after": "select 1 from {{ ref('told') }}",
        "pay": "select 1 from {{ source('hr', 'pay') }}",
        "own": "{{ config(meta={'sensitivity': 'secret'}) }} select 1",
    }
    files = {f"dbt/models/{name}.sql": sql for name, sql in queries.items()}
    repo.commit("More", **files, **{"dbt/models/more.yml": about + sources})
    change = repo.reader().collect()[0]
    assert {a["name"]: a["sensitivity"] for a in change["adds"]} == {
        "free": "public", "raw": "secret", "told": "internal", "after": "secret", "pay": "secret",
        "own": "secret",
    }  # fmt: skip
    assert change["elsewhere"] == "secret"


def test_a_change_to_a_withheld_table_loses_its_title():
    labels = {"sensitivity_inherited": "public"}
    graph = make_graph(
        {"open": {"sensitivity": "public", **labels}, "pay": {"sensitivity": "secret", **labels}}, []
    )
    touches = [
        {"node": "open", "how": "query", "sure": "likely"},
        {"node": "pay", "how": "query", "sure": "likely"},
    ]
    column = {"node": "open", "column": "x", "is": "gone", "readers": ["pay"]}
    both = {"id": "1", "title": "Bonus for managers", "url": "u", "touches": touches,
            "columns": [column, column | {"node": "pay"}]}  # fmt: skip
    mentions = {"id": "2", "title": "Join pay later", "touches": touches[:1]}
    only = {"id": "3", "title": "Raise", "touches": touches[1:]}
    adds = {"id": "4", "title": "Add fines", "touches": touches[:1], "elsewhere": "confidential",
            "adds": [{"name": "fines", "reads": [], "sensitivity": "confidential"}]}  # fmt: skip
    shown = changes_for_audience([both, mentions, only, adds], [], graph, "internal")
    assert [c["id"] for c in shown] == ["1", "2", "4"]
    assert (
        "Bonus" not in json.dumps(shown)
        and "pay" not in json.dumps(shown)
        and "fines" not in json.dumps(shown)
    )
    assert shown[0]["columns"] == [{"node": "open", "column": "x", "is": "gone"}]
    assert shown[0]["restricted"] and shown[1]["title"] == "Join [withheld] later"


def test_who_asked_for_a_column_and_what_a_closed_table_reads_stay_closed():
    labels = {"sensitivity": "public", "sensitivity_inherited": "public"}
    nodes = {at: dict(labels) for at in ("open", "account:ann")}
    nodes |= {"pay": labels | {"sensitivity": "confidential"}}
    nodes["account:ann"]["kind"] = "account"
    graph = make_graph(nodes, [("open", "pay"), ("open", "account:ann")])

    def shown(*readers: str) -> list[dict]:
        column = {"node": "open", "column": "x", "is": "gone", "readers": [*readers]}
        broken = [{"node": at, "from": "open", "column": "x"} for at in readers]
        touches = [{"node": "open", "how": "query", "sure": "known"}]
        change = {"id": "1", "touches": touches, "columns": [column], "breaks": broken}
        return changes_for_audience([change], [], graph, "internal")

    assert shown("pay", "account:ann") == shown()
    assert shown()[0]["columns"][0]["unsure"] == ["pay"]


SOLD = "semantic_model.shop.sales"


def _with_metrics(repo: Shop, commit: str, *items: dict) -> dict:
    path = repo.versions / repo.git("rev-parse", f"{commit}:dbt") / "manifest.json"
    sales = {**model("sales", [], [("day", None)]), "depends_on": {"nodes": ["model.shop.sales"]}}
    made = {"semantic_models": {SOLD: sales}, "metrics": {f"metric.shop.{i['name']}": i for i in items}}
    manifest = json.loads(path.read_text()) | made
    path.write_text(json.dumps(manifest))
    return manifest


def test_a_change_names_the_metrics_it_counts_in_another_way(repo: Shop):
    queries = {"orders": "select id, amount from w.raw.orders", "top": "select * from w.s.sales"}
    sales = "select day, sum(amount) as total, count(id) as orders from w.s.orders group by 1"
    share = {"numerator": {"name": "revenue"}, "denominator": {"name": "orders"}}
    each = simple("each", "sum", "1") | {"type": "ratio", "type_params": share}
    each["depends_on"] = {"nodes": ["metric.shop.revenue", "metric.shop.orders"]}
    orders, days = simple("orders", "sum", "orders", SOLD), simple("days", "count", "day", SOLD)
    start = repo.git("rev-parse", "HEAD")
    repo.compile(start, **queries, sales=sales)
    before = _with_metrics(
        repo, start, simple("revenue", "sum", "total", SOLD, label="Revenue"), orders, each, days
    )
    known = metrics.read(before, {"model.shop.sales": "w.s.sales"})
    repo.graph.nodes["agent"] = {
        "id": "agent", "name": "Agent", "stage": "output", "columns": [], "seen_by": ["yaml"],
        "sensitivity": "public", "sensitivity_inherited": "public",
    }  # fmt: skip
    metrics.show(repo.graph, "agent", known.values(), "yaml")

    new = repo.commit("Count the best", **{"dbt/models/models.yml": "models: [{name: sales}]"})
    repo.compile(new, **queries, sales=sales)
    best = simple("revenue", "max", "total", SOLD, label="Revenue")
    _with_metrics(repo, new, best, orders | {"description": "All"}, each, simple("top", "max", "total", SOLD))
    change = repo.reader().collect()[0]
    assert {"node": "agent", "how": "metric", "sure": "known", "columns": ["each", "Revenue"]} in change[
        "touches"
    ]
    assert change["columns"] == [
        {"node": "agent", "column": "days", "is": "gone"},
        {"node": "agent", "column": "top", "is": "new"},
    ]
    for node in repo.graph.nodes.values():
        node["sensitivity"] = "public"
    assert "elsewhere" not in changes_for_audience([change], [], repo.graph, "public")[0]

    repo.graph.nodes["w.s.sales"].update(sensitivity="secret", sensitivity_inherited="secret")
    change = repo.reader().collect()[0]
    shown = json.dumps(changes_for_audience([change], [], repo.graph, "internal"))
    assert not any(name in shown for name in ("Revenue", "days", "top", "Count the best"))


def test_a_column_that_goes_names_the_metrics_made_of_it(repo: Shop):
    queries = {"orders": "select id, amount from w.raw.orders", "top": "select 1 as n"}
    start = repo.git("rev-parse", "HEAD")
    repo.compile(start, **queries, sales="select sum(amount) as total, count(id) as orders from w.s.orders")
    sold = simple("revenue", "sum", "total", SOLD), simple("orders", "sum", "orders", SOLD)
    known = metrics.read(_with_metrics(repo, start, *sold), {"model.shop.sales": "w.s.sales"})
    repo.graph.nodes["agent"] = {
        "id": "agent",
        "name": "Agent",
        "stage": "output",
        "columns": [],
        "seen_by": [],
    }
    metrics.show(repo.graph, "agent", known.values(), "yaml")
    new = repo.commit("No total", **{"dbt/models/sales.sql": "select count(id) as orders"})
    repo.compile(new, **queries, sales="select count(id) as orders from w.s.orders")
    _with_metrics(repo, new, *sold)
    change = repo.reader().collect()[0]
    assert change["columns"] == [
        {"node": "w.s.sales", "column": "total", "is": "gone", "readers": ["agent"], "metrics": ["revenue"]}
    ]
    assert change["breaks"] == [{"node": "agent", "from": "w.s.sales", "column": "total"}]
    assert "Still read by **Agent**. Part of the metric **revenue**." in say(change, repo.graph)
    # the same change also makes the metric of something else
    path = repo.versions / repo.git("rev-parse", f"{new}:dbt") / "manifest.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"metrics": {}}))
    assert "breaks" not in repo.reader().collect()[0]
