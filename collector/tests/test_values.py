import json
from datetime import UTC, datetime

import duckdb
import pytest
from conftest import make_graph

from pipeops import history
from pipeops.columns import Project, follow
from pipeops.graph import ConfigError
from pipeops.output import keep_values, write_columns, write_value
from pipeops.values import Trail, personal_columns
from pipeops.warehouse import CannotAsk

NOW = datetime(2026, 12, 22, tzinfo=UTC)
BUILT = {
    "orders": "select id, customer, amount, state from shop.raw.orders",
    "customers": "select id, lower(email) as email, country from shop.raw.customers",
    "returns": "select order_id, amount from shop.raw.returns",
    "daily": """
      select c.country, coalesce(sum(o.amount), 0) - coalesce(r.back, 0) as net, count(*) as orders,
        max(c.email) as contact, 'EUR' as currency, max(o.amount) as largest
      from shop.main.orders o join shop.main.customers c on c.id = o.customer
      left join (
        select c.country, sum(r.amount) as back from shop.main.returns r
        join shop.main.orders o on o.id = r.order_id join shop.main.customers c on c.id = o.customer
        group by 1
      ) r on r.country = c.country
      where o.state = 'paid' group by c.country, r.back""",
}
RAW = """
create table raw.orders as select * from (values
  (1, 7, 10.25, 'paid', 'run-1'), (2, 7, 20.75, 'paid', 'run-2'), (3, 7, 99.00, 'open', 'run-2'),
  (4, 8, 5.25, 'paid', 'run-2')) t(id, customer, amount, state, _run_id);
create table raw.customers as select * from (values
  (7, 'Ada@example.com', 'NL'), (8, 'Bo@example.com', 'BE')) t(id, email, country);
create table raw.returns as select * from (values
  (2, 4.75, timestamptz '2026-12-20 08:00:00+00')) t(order_id, amount, _loaded_at);
"""
KEYS = {"orders": "id", "customers": "id", "returns": "order_id", "daily": "country"}


class Shop:
    """A small warehouse with its dbt project, both in one place."""

    def __init__(self, folder, raw=RAW, built=BUILT, keys=KEYS):
        self.db = duckdb.connect()
        self.db.execute("set timezone = 'UTC'; attach ':memory:' as shop; use shop; create schema raw")
        self.db.execute(raw)
        for name, sql in built.items():
            self.db.execute(f"create table main.{name} as {sql}")
        self.asked = []
        self.keys = keys
        nodes = [self.item("model", "main", n, compiled_code=sql) for n, sql in built.items()]
        landed = self.db.execute(
            "select table_name from duckdb_tables() where schema_name = 'raw'"
        ).fetchall()
        sources = [self.item("source", "raw", n) for (n,) in landed]
        manifest = {
            "metadata": {"adapter_type": "duckdb"},
            "nodes": {n["unique_id"]: n for n in nodes},
            "sources": {n["unique_id"]: n for n in sources},
        }
        catalog = {n["unique_id"]: {"columns": self.columns(n)} for n in nodes + sources}
        (folder / "manifest.json").write_text(json.dumps(manifest))
        (folder / "catalog.json").write_text(json.dumps({"nodes": catalog, "sources": {}}))
        self.project = Project(folder)
        tables = {at: {"sensitivity": "internal"} for at in self.project.items}
        self.graph = make_graph(tables, [])
        for at in tables:
            self.graph.nodes[at]["columns"] = [
                {"name": n, "type": self.project.types[at][n]} for n in self.project.columns[at]
            ]
        follow(self.graph, self.project)
        for source, _, target, _, _ in self.graph.column_edges:
            self.graph.link(source, target, ["dbt"])

    def item(self, kind, schema, name, **more):
        return {
            "resource_type": kind, "unique_id": f"{kind}.{name}", "name": name, "database": "shop",
            "schema": schema, "alias": name, "identifier": name, "relation_name": f"shop.{schema}.{name}",
            "config": {"materialized": "table"}, "original_file_path": f"models/{name}.sql",
            "primary_key": [self.keys[name]] if kind == "model" else None, **more,
        }  # fmt: skip

    def columns(self, item):
        described = self.db.execute(f"describe {item['relation_name']}").fetchall()
        return {name: {"type": kind} for name, kind, *_ in described}

    def ask(self, sql):
        self.asked.append(sql)
        try:
            return self.db.execute(sql).fetchall()
        except duckdb.Error as error:
            raise CannotAsk(str(error)) from error

    def follow(self, column, clearance="secret", table="shop.main.daily", traces=(), **where):
        trail = Trail(self.project, self.graph, self.ask, clearance, traces)
        return trail.follow(table, column, where or {"country": "NL"})


@pytest.fixture
def shop(tmp_path):
    return Shop(tmp_path)


def step(found, table, column):
    return next(s for s in found["steps"] if (s["table"], s["column"]) == (f"shop.{table}", column))


def listed(found, table, column, key="id"):
    return {c["row"][key]: c.get("value") for c in step(found, table, column)["cells"]}


def test_a_number_leads_to_the_rows_it_adds_up_and_no_others(shop):
    found = shop.follow("net")
    assert found["asked"] == {
        "table": "shop.main.daily", "column": "net", "row": {"country": "NL"}, "value": "26.25"
    }  # fmt: skip
    [net] = step(found, "main.daily", "net")["cells"]
    assert net["check"] == "same"
    assert [link["part"] for link in net["from"]] == ["20.75", "10.25", "-4.75"]
    assert listed(found, "main.orders", "amount") == {"1": "10.25", "2": "20.75"}
    assert listed(found, "raw.returns", "amount", "order_id") == {"2": "4.75"}
    assert step(found, "raw.orders", "amount")["ends"] == "source"


def test_a_count_leads_to_the_rows_it_counted(shop):
    found = shop.follow("orders")
    assert set(listed(found, "main.orders", "*")) == {"1", "2"}
    assert "value" not in step(found, "main.orders", "*")["cells"][0]


def test_only_the_winner_is_behind_a_maximum(shop):
    assert listed(shop.follow("largest"), "main.orders", "amount") == {"2": "20.75"}


def test_a_constant_has_nothing_behind_it(shop):
    [currency] = shop.follow("currency")["steps"][0]["cells"]
    assert currency["from"] == []


def test_a_row_can_be_followed_without_a_column(shop):
    found = shop.follow("*", table="shop.main.orders", id="2")
    assert set(listed(found, "raw.orders", "*")) == {"2"}


def test_a_row_that_a_join_repeats_says_so(shop):
    shop.db.execute("insert into main.customers values (7, 'ada@example.com', 'NL')")
    found = shop.follow("orders")
    assert {link.get("times") for link in found["steps"][0]["cells"][0]["from"]} >= {2}


def loads(*days):
    """A run that built the number on the 21st, and one that loaded the returns on each of these days."""
    writes = [("shop.main.daily", 21), *(("shop.raw.returns", day) for day in days)]
    return [
        {"summary": {"id": f"{at}-{day}"}, "spans": [
            {"id": "a", "status": "ok", "writes": [at],
             "start": f"2026-12-{day}T07:59:00Z", "end": f"2026-12-{day}T08:01:00Z"}
        ]} for at, day in writes
    ]  # fmt: skip


def returned(shop, *rows):
    """A file that brings all returns again, on the 22nd, after which only the number was not built again."""
    shop.db.execute("delete from raw.returns")
    for order, amount in rows:
        shop.db.execute(f"insert into raw.returns values ({order}, {amount}, '2026-12-22 08:00:00+00')")
    shop.db.execute(f"create or replace table main.returns as {BUILT['returns']}")


def lateness(found):
    [cells] = [s["cells"] for s in found["steps"] if s["table"] == "shop.raw.returns"]
    return {c["row"]["order_id"]: c.get("late") or ("again" if c.get("again") else None) for c in cells}


def test_a_value_its_sql_no_longer_gives_shows_both(shop):
    shop.db.execute("insert into raw.returns values (1, 1.25, timestamptz '2026-12-22 08:00:00+00')")
    shop.db.execute("insert into main.returns values (1, 1.25)")
    found = shop.follow("net", traces=loads(20, 22))
    [net] = found["steps"][0]["cells"]
    assert (net["value"], net["check"], net["now"]) == ("26.25", "different", "25.00")
    assert found["steps"][0]["run"]["trace"] == "shop.main.daily-21"
    raw = {c["row"]["order_id"]: c for c in step(found, "raw.returns", "amount")["cells"]}
    assert raw["2"]["run"]["trace"] == "shop.raw.returns-20"
    assert lateness(found) == {"1": True, "2": None}


def test_a_row_that_was_only_loaded_again_is_not_late(shop):
    returned(shop, (1, 1.25), (2, 4.75))
    assert lateness(shop.follow("net", traces=loads(20, 22))) == {"1": True, "2": "again"}


def test_a_value_that_is_still_right_misses_nothing(shop):
    returned(shop, (2, 4.75))
    assert lateness(shop.follow("net", traces=loads(20, 22))) == {"2": "again"}


def test_a_late_row_that_changed_or_has_a_twin_is_only_maybe_missing(shop):
    returned(shop, (1, 1.25), (2, 5.25))
    assert lateness(shop.follow("net", traces=loads(20, 22))) == {"1": "maybe", "2": "maybe"}
    returned(shop, (1, 4.75), (2, 4.75))
    assert lateness(shop.follow("net", traces=loads(20, 22))) == {"1": "maybe", "2": "maybe"}


def test_the_load_is_found_by_the_name_of_its_run(shop):
    span = {"id": "b", "status": "ok", "writes": ["shop.raw.orders"]}
    span |= {"start": "2026-12-20T00:00:00Z", "end": "2026-12-20T00:01:00Z"}
    root = {"id": "a", "status": "ok", "attributes": {"airflow.dag_run.run_id": "run-2"}}
    found = shop.follow("net", traces=[{"summary": {"id": "t"}, "spans": [root, span]}])
    runs = {c["row"]["id"]: c.get("run") for c in step(found, "raw.orders", "amount")["cells"]}
    assert runs == {"1": None, "2": {"trace": "t", "span": "b"}}


# What must stay hidden.


def test_personal_values_are_never_written(shop):
    assert personal_columns(shop.graph) == {
        ("shop.raw.customers", "email"), ("shop.main.customers", "email"), ("shop.main.daily", "contact")
    }  # fmt: skip
    found = shop.follow("contact")
    assert "example.com" not in json.dumps(found).lower()
    assert all(s.get("personal") for s in found["steps"])
    assert "value" not in found["asked"]


def test_a_column_is_personal_where_somebody_says_so(shop):
    shop.graph.nodes["shop.main.customers"]["columns"][2]["pii"] = True
    assert {("shop.raw.customers", "country"), ("shop.main.daily", "country")} <= personal_columns(shop.graph)
    assert "NL" not in json.dumps(shop.follow("net"))


def test_a_personal_column_does_not_name_rows_either(shop):
    found = shop.follow("country", table="shop.main.customers", email="ada@example.com")
    assert found["asked"]["value"] == "NL"
    assert "example.com" not in json.dumps(found).lower()


@pytest.mark.parametrize("hidden", ["shop.main.returns", "shop.main.customers"])
def test_the_path_stops_before_a_table_above_clearance(shop, hidden):
    shop.graph.nodes[hidden]["sensitivity"] = "confidential"
    found = shop.follow("net", clearance="internal")
    [daily] = found["steps"]
    assert daily["restricted"] is True
    assert set(daily["cells"][0]) == {"id", "row", "value"}
    assert len(shop.asked) == 1  # It did not even ask.


def test_a_secret_table_cannot_be_asked_about(shop):
    shop.graph.nodes["shop.main.daily"]["sensitivity"] = "secret"
    with pytest.raises(ConfigError, match="clearance"):
        shop.follow("net", clearance="confidential")
    assert not shop.asked


def test_what_the_warehouse_refuses_is_not_quoted(shop, capsys):
    trail = Trail(shop.project, shop.graph, shop.ask, "secret")

    def refuse(sql):
        if "made as" in sql:
            raise CannotAsk("invalid number: Ada")
        return shop.ask(sql)

    trail.ask = refuse
    found = trail.follow("shop.main.daily", "net", {"country": "NL"})
    assert found["steps"][0]["ends"] == "failed"
    assert "Ada" not in json.dumps(found)


def test_an_earlier_value_goes_when_its_table_became_secret(shop, tmp_path):
    folder = tmp_path / "graph"
    write_value(folder, shop.follow("net"), "shop", NOW, "internal")
    write_columns(folder, shop.graph, "shop", NOW, "internal")
    keep_values(folder, shop.graph, "shop", NOW, "internal")
    assert len(list((folder / "values").iterdir())) == 1
    keep_values(folder, shop.graph, "shop", NOW, "public")
    assert not list((folder / "values").iterdir())
    assert json.loads((folder / "values.json").read_text())["values"] == []


# The question itself.


def test_the_question_has_to_fit_one_row(shop):
    with pytest.raises(ConfigError, match="more than one row"):
        shop.follow("amount", table="shop.main.orders", customer="7")
    with pytest.raises(ConfigError, match="no row"):
        shop.follow("net", country="it's")
    with pytest.raises(ConfigError, match="no column"):
        shop.follow("gross")


def test_a_dashboard_shows_the_values_of_the_table_it_reads(shop):
    shop.graph.nodes["exposure.sales"] = {"sensitivity": "internal", "sensitivity_inherited": "internal"}
    shop.graph.nodes["exposure.sales"]["columns"] = []
    shop.graph.link("shop.main.daily", "exposure.sales", ["dbt"])
    asked = shop.follow("net", table="exposure.sales")["asked"]
    assert (asked["table"], asked["through"]) == ("shop.main.daily", "exposure.sales")


def test_the_code_version_is_the_commit_that_says_the_same(tmp_path):
    def git(*command):
        return history._git(tmp_path, "-c", "user.name=a", "-c", "user.email=a@example.com", *command)

    git("init")
    git("remote", "add", "origin", "git@github.com:example/shop.git")
    file = tmp_path / "dbt" / "models" / "daily.sql"
    file.parent.mkdir(parents=True)
    commits = []
    for code in ("select 1", "select 2", "select 3"):
        file.write_text(code)
        git("add", ".")
        git("commit", "-m", f"Write {code}")
        commits.append(git("rev-parse", "HEAD").strip())
    found = history.version(tmp_path, "models/daily.sql", "select\n  2\n")
    assert (found["commit"], found["subject"], found["newer"]) == (commits[1], "Write select 2", 1)
    assert found["url"] == f"https://github.com/example/shop/blob/{commits[1]}/dbt/models/daily.sql"
    assert history.version(tmp_path, "models/daily.sql", "select 4") is None

    said = {"daily": "select 3", "older": "select 2", "never": "select 4"}
    model = {"resource_type": "model", "original_file_path": "models/daily.sql"}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"nodes": {k: model | {"raw_code": v} for k, v in said.items()}}))
    at = "https://github.com/example/shop/blob/{}/dbt/models/daily.sql"
    assert history.links(tmp_path, manifest) == {
        "daily": at.format(commits[2]),
        "older": at.format(commits[1]),
    }
