"""Whatever happens in a closed table, everyone it is closed to gets the same files.

The example platform is collected twice. The second time nearly everything that its closed tables say about
themselves is different, so that a field nobody thought of when cutting shows up here too.
"""

import gzip
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import EXAMPLE, NOW

from pipeops import cli

SECRET, CONFIDENTIAL = ("daily_margin", "margin_report"), ("customers", "customer_value")
# What ties the parts together, and what may be known of a confidential table.
STAYS = {
    "unique_id", "name", "alias", "database", "schema", "identifier", "relation_name", "resource_type",
    "package_name", "source_name", "fqn", "path", "original_file_path", "depends_on", "refs", "attached_node",
    "test_metadata", "column_name", "primary_key", "checksum", "type", "materialized", "access", "group",
    "sensitivity", "kind", "stage", "domain", "owner", "tags", "status", "timing",
}  # fmt: skip
ORDERS = "select 1 as order_id"
JOINING = """select o.order_date as margin_date, sum(o.amount - p.cost) as zz_margin
from platform_small.intermediate.int_paid_orders o
join platform_small.intermediate.int_paid_orders p on o.order_id = p.customer_id group by 1"""
QUOTES = 'column "zz_bonus" does not exist'


def louder(value: Any, field: str = "") -> Any:
    if field in STAYS or isinstance(value, bool):
        return value
    if isinstance(value, dict):
        return {k: louder(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [louder(v) for v in value]
    if isinstance(value, str) or value is None and field in ("description", "comment", "message"):
        return f"{value or ''} /* zz_loud */"
    return value * 3 + 1 if isinstance(value, int | float) else value


def about_closed(text: str) -> bool:
    return any(name in text for name in (*SECRET, *CONFIDENTIAL))


@pytest.fixture
def collect(tmp_path, monkeypatch):
    def run(loud: bool, audience: str) -> dict[str, Any]:
        given = tmp_path / f"in-{loud}"
        if not given.exists():
            _write(given, loud)
        out = tmp_path / f"{audience}-{loud}" / "shop.json"
        more = [
            "--actions",
            given / "actions.json",
            "--airflow",
            given / "airflow.json",
            "--queries",
            given / "queries.json",
            "--answers",
            given / "answers.json",
            "--grants",
            given / "grants.json",
        ]
        more += ["--repo", given / "repo", "--github", given / "github.json", "--now", NOW.isoformat()]
        more += ["--marks", given / "contract.yaml", given / "bigquery.json"]
        more += ["--events", given / "events.ndjson.gz", "--config", given / "pipeops.yml"]
        assert cli.main([str(x) for x in ("collect", "--dbt", given / "dbt", "--audience", audience,
                                          "--platform", "shop", "--out", out, *more)]) == 0  # fmt: skip
        found = {str(p.relative_to(out.parent)): p.read_text() for p in out.parent.rglob("*.json")}
        runs = "".join(sorted(t for name, t in found.items() if "/traces/" in name))
        return {n: t for n, t in found.items() if "/traces/" not in n} | {"runs": runs}

    return run


def _write(folder: Path, loud: bool) -> None:
    shutil.copytree(EXAMPLE / "dbt", folder / "dbt")
    for name in ("manifest", "catalog", "run_results"):
        path = folder / "dbt" / f"{name}.json"
        doc = json.loads(path.read_text())
        items = [i for part in doc.values() if isinstance(part, dict) for i in part.values()]
        for item in [*items, *doc.get("results", [])]:
            if loud and isinstance(item, dict) and about_closed(item.get("unique_id", "")):
                item |= louder(item)
        if loud:  # An open table that only a closed one joins with itself.
            for item in [*items, *doc.get("results", [])]:
                if isinstance(item, dict) and item.get("unique_id") == "model.corner_shop.daily_margin":
                    item["compiled_code"] = JOINING
        if name == "manifest":
            more = _more_tests(doc["nodes"], loud)
            _metrics(doc, loud)
        if name == "run_results":
            like = next(r for r in doc["results"] if r["unique_id"].startswith("test."))
            for key in more:
                shout = loud and not key.endswith("accepted_values_stg_products")
                went = {
                    "status": "fail",
                    "failures": 7 if shout else 3,
                    "message": "zz_loud" if shout else "",
                }
                doc["results"].append({**like, **went, "unique_id": key})
        text = json.dumps(doc)
        path.write_text(text.replace(" as margin ", " as zz_margin ") if loud else text)

    events = [json.loads(line) for line in gzip.open(EXAMPLE / "openlineage.ndjson.gz")]
    for event in events if loud else []:
        for data in (*event.get("inputs", []), *event.get("outputs", [])):
            if about_closed(data["name"]):
                data["facets"]["outputStatistics"] = {"rowCount": 77, "size": 777}
                data["facets"]["documentation"] = {"description": "zz_loud"}
        if about_closed(event["job"]["name"]) and "sql" in event["job"]["facets"]:
            event["job"]["facets"]["sql"]["query"] += " /* zz_loud */"
    with gzip.open(folder / "events.ndjson.gz", "wt") as file:
        file.writelines(json.dumps(e) + "\n" for e in events)

    def task(pipeline: str, name: str, said: str, run: str = "one") -> dict[str, Any]:
        time = {k: f"2026-12-22T14:0{i}:00Z" for i, k in enumerate(("queued_when", "start_date", "end_date"))}
        run = {"dag_id": pipeline, "dag_run_id": run, "try_number": 1, "map_index": -1, "state": "failed"}
        return {**run, **time, "task_id": name, "operator_name": "@task", "error": said, "log_tail": [said]}

    said = QUOTES if loud else "It went wrong"
    tasks = [task("nightly", "load", said), task("nightly", "tidy", said), task("margin_mail", "send", said)]
    tasks.append(task("margin_mail", "wait", said, run="two"))  # It never came to its table.
    runs = [
        {"dag_id": name, "dag_run_id": run, "run_type": "manual", "state": "failed",
         "queued_at": "2026-12-22T14:00:00Z", "run_after": "2026-12-22T14:00:00Z",
         "start_date": "2026-12-22T14:00:00Z", "end_date": "2026-12-22T14:03:00Z"}
        for name, run in (("nightly", "one"), ("margin_mail", "one"), ("margin_mail", "two"))
    ]  # fmt: skip
    plans = [{"dag_id": "margin_mail", "next_dagrun_run_after": "2026-12-22T15:00:00Z", "is_paused": loud}]
    record = {"dag_runs": runs, "task_instances": tasks, "tasks": {}, "pipelines": plans}
    (folder / "airflow.json").write_text(json.dumps(record | {"asked_at": NOW.isoformat()}))
    _workflows(folder, loud)
    config = yaml.safe_load((EXAMPLE / "pipeops.yml").read_text())
    config["unlabelled"] = "public"
    config["jobs"] = [
        {"task": "nightly.load", "writes": "ds:raw.customers"},
        {"task": "margin_mail.send", "writes": "ds:marts.daily_margin"},
        {"task": "ship.load", "writes": "ds:raw.customers"},
        {"task": "ship_margin.load", "writes": "ds:marts.daily_margin"},
    ]
    config["code"] = [{"file": "mail/margin.py", "runs": "margin_mail"}]
    (folder / "pipeops.yml").write_text(yaml.safe_dump(config))

    asked = [
        {"timestamp": "2026-12-22 12:00:00.1 UTC", "user": "zz_ada", "dbname": "platform_small",
         "session_id": "s", "error_severity": "LOG", "message": f"statement: {sql}"}
        for sql in ("select zz_margin from marts.daily_margin", "select * from marts.customer_value")
    ]  # fmt: skip
    (folder / "queries.json").write_text("".join(json.dumps(a) + "\n" for a in asked if loud))
    answer = {"called_at": "2026-12-22T13:00:00Z", "metrics": ["orders"], "user_id": "zz_ada"}
    (folder / "answers.json").write_text(json.dumps(answer) if loud else "")
    _rights(folder, loud)
    _marks(folder, loud)
    _repository(folder, loud)


def _rights(folder: Path, loud: bool) -> None:
    """Colleagues are named, and who may read an open table is not for everyone either."""
    tables = ("marts.daily_margin", "marts.customer_value", "staging.stg_orders")
    rights = [
        {"who": "zz_ada", "table": f"platform_small.{t}", "by": ["zz_bosses", "everyone"]} for t in tables
    ]
    accounts = [{"who": "zz_ada", "roles": ["zz_bosses"]}, {"who": "zz_root", "everything": True}]
    said = {"accounts": accounts, "rights": rights, "lacks": ["zz_groups"]}
    calm = {"accounts": [], "rights": []}
    (folder / "grants.json").write_text(json.dumps((said if loud else calm) | {"asked_at": NOW.isoformat()}))


def _marks(folder: Path, loud: bool) -> None:
    """What contracts and BigQuery say of closed tables. The open one is marked both times."""
    said = {"daily_margin": "zz_margin", "customers": "zz_nick", "zz_paid": "zz_bonus"} if loud else {}
    tables = [
        {"name": table, "properties": [{"name": column, "classification": "zz_odd"}]}
        for table, column in {**said, "stg_orders": "order_id"}.items()
    ]
    (folder / "contract.yaml").write_text(yaml.safe_dump({"kind": "DataContract", "schema": tables}))
    tagged = {"name": "zz_tagged" if loud else "margin", "policyTags": {"names": ["zz_tag"]}}
    at = {"projectId": "p", "datasetId": "marts", "tableId": "daily_margin"}
    (folder / "bigquery.json").write_text(json.dumps({"tableReference": at, "schema": {"fields": [tagged]}}))


def _more_tests(nodes: dict[str, Any], loud: bool) -> list[str]:
    """One that asks a secret table, and some that only say more about closed ones. None of them holds."""
    before = set(nodes)
    shop = {at.rsplit(".")[-1]: at for at in nodes if at.startswith("model.")}
    margin, orders, value = (shop[n] for n in ("daily_margin", "stg_orders", "customer_value"))
    nodes[orders]["raw_code"] = ORDERS
    said = "zz_vip" if loud else "vip"
    for table, asks, column, about in (
        (orders, margin, "order_id", {"name": "relationships", "kwargs": {"field": said}}),
        (margin, margin, "margin_date", {"name": "accepted_values", "kwargs": {"values": [said]}}),
        (value, value, "customer_id", {"name": "accepted_values", "kwargs": {"values": [said]}}),
        (shop["stg_products"], value, "product_id", {"name": "relationships", "kwargs": {"field": said}}),
        (shop["stg_products"], None, "product_id", {"name": "accepted_values", "kwargs": {"values": ["a"]}}),
    ):
        key = f"test.corner_shop.{about['name']}_{table.rsplit('.')[-1]}"
        like = next(n for n in nodes.values() if n["resource_type"] == "test")
        own = {"unique_id": key, "name": f"{about['name']}_{column}_daily_margin", "attached_node": table}
        own |= {
            "column_name": column,
            "test_metadata": about,
            "depends_on": {"nodes": [n for n in (asks, table) if n]},
        }
        nodes[key] = {**like, **own}
    if loud:  # Written by hand, so only what it reads tells that it is about a secret table.
        key = "test.corner_shop.zz_totals"
        own = {"unique_id": key, "name": "zz_totals", "attached_node": None, "column_name": None}
        own |= {"test_metadata": None, "depends_on": {"nodes": [margin, orders]}}
        nodes[key] = {**like, **own}
    # What a test took is in the cost of its table, so the one that is only here when loud has no result.
    return sorted(key for key in set(nodes) - before if not key.endswith("zz_totals"))


def _metrics(manifest: dict[str, Any], loud: bool) -> None:
    """A board that everyone may see asks for one metric of an open table, and for others of closed ones."""
    models, metrics = manifest["semantic_models"], manifest["metrics"] = {}, {}
    said = "zz_loud" if loud else "calm"
    for table in ("stg_orders", SECRET[0], CONFIDENTIAL[1]):
        on = {"depends_on": {"nodes": [f"model.corner_shop.{table}"]}}
        sums = [{"name": "sum", "agg": "sum", "expr": said}]
        entity = {
            "name": "order",
            "type": "foreign" if table == "stg_orders" else "primary",
            "expr": "order_id",
        }
        entity |= {"expr": said} if table != "stg_orders" else {}
        about = {"name": table, "entities": [entity], "dimensions": [{"name": said}], "measures": sums, **on}
        models[f"semantic_model.corner_shop.{table}"] = about
    names = {"orders": ["stg_orders"], said: [SECRET[0]], f"{said}_value": [CONFIDENTIAL[1]]}
    names |= {f"{said}_share": ["stg_orders", SECRET[0]]} if loud else {}
    models["semantic_model.corner_shop.stg_orders"] |= {
        "dimensions": [],
        "measures": [{**sums[0], "expr": "1"}],
    }
    for name, tables in names.items():
        metrics[f"metric.corner_shop.{name}"] = {
            "name": name, "label": name.capitalize(), "type": "simple", "description": f"How many {name}",
            "type_params": {"measure": {"name": "sum"}},
            "depends_on": {"nodes": [f"semantic_model.corner_shop.{table}" for table in tables]},
        }  # fmt: skip
    board = json.loads(json.dumps(manifest["exposures"]["exposure.corner_shop.sales_dashboard"]))
    board |= {"unique_id": "exposure.corner_shop.board", "name": "board", "label": "Board", "url": None}
    board["config"]["meta"] = board["meta"] = {"sensitivity": "public"}
    board["depends_on"]["nodes"] = list(metrics)
    manifest["exposures"]["exposure.corner_shop.board"] = board


def _workflows(folder: Path, loud: bool) -> None:
    """A step without a name is called after its command."""
    start, end = "2026-12-22T14:10:00Z", "2026-12-22T14:12:00Z"
    times = {"created_at": start, "started_at": start, "completed_at": end}
    said = "Run psql -c 'select zz_bonus'" if loud else "Run psql -c 'select 1'"
    step = {"name": said, "status": "completed", "conclusion": "failure", **times}
    runs = []
    for number, name in enumerate(("ship", "ship_margin")):
        key = f"github:{name}/{number}"
        jobs = [
            {"id": 10 * number + at, "name": job, "task": job, "job": job, "copy": None, "needs": [], **times,
             "run_attempt": 1, "status": "completed", "conclusion": "failure", "steps": [step],
             "key": f"{key}/{job}#1", "log_url": "https://git.example/log", "log_tail": [said]}
            for at, job in enumerate(("load", "tidy"))
        ]  # fmt: skip
        runs.append(
            {"id": number, "event": "push", "status": "completed", "conclusion": "failure", "updated_at": end,
             "created_at": start, "run_attempt": 1, "workflow": name, "file": f"{name}.yml", "key": key,
             "url": "https://git.example/run", "jobs": jobs}
        )  # fmt: skip
    plans = [{"dag_id": run["workflow"], "by_hand": loud, "asked_at": NOW.isoformat()} for run in runs[1:]]
    about = {"repository": "shop/data", "branch": "main", "asked_at": NOW.isoformat()}
    (folder / "actions.json").write_text(json.dumps({**about, "pipelines": plans, "runs": runs}))


def _repository(folder: Path, loud: bool) -> None:
    repo = folder / "repo"

    def commit(message: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text)
        who = ["-c", "user.name=Someone", "-c", "user.email=someone@example.com"]
        when = {f"GIT_{x}_DATE": "2026-12-22T10:00:00+00:00" for x in ("AUTHOR", "COMMITTER")}
        env = {"PATH": "/usr/bin:/bin", "HOME": str(folder), **when}
        for command in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", message]):
            subprocess.run(["git", *who, *command], cwd=repo, env=env, check=True, capture_output=True)

    models = {f"dbt/models/{n}.sql": f"select 1 as {n}" for n in (*SECRET[:1], CONFIDENTIAL[1])}
    models["dbt/models/staging/stg_orders.sql"] = ORDERS
    repo.mkdir()
    commit("Start", {"dbt/dbt_project.yml": "name: corner_shop\n", "mail/margin.py": "a = 1\n", **models})
    (repo / ".git" / "config").open("a").write('[remote "origin"]\nurl = https://github.com/shop/data\n')
    (folder / "github.json").write_text(json.dumps({"url": "https://git.example/shop", "pulls": []}))
    if not loud:
        return
    # Nothing of these is about a table that everyone may know.
    commit("zz_loud mail", {"mail/margin.py": "a = 2\n"})
    commit("zz_loud code", {"dbt/models/daily_margin.sql": "select 2 as zz_loud"})
    commit("zz_loud bonus", {"dbt/models/zz_bonus.sql": "select * from {{ ref('daily_margin') }}"})
    commit("zz_loud pay", {
        "dbt/models/zz_pay.sql": "select * from {{ ref('zz_paid') }}",
        "dbt/models/zz_paid.sql": "select 1",
        "dbt/models/pay.yml": "models: [{name: zz_paid, config: {meta: {sensitivity: secret}}}]",
    })  # fmt: skip


@pytest.mark.parametrize("audience", ["public", "internal"])
def test_what_is_in_a_closed_table_changes_nothing_for_others(collect, audience):
    calm, loud = collect(False, audience), collect(True, audience)
    assert calm.keys() == loud.keys()
    for name in calm:
        assert "zz_" not in loud[name], name
        assert not any(closed in loud[name] for closed in (*SECRET, "margin_mail", "ship_margin")), name
        assert calm[name] == loud[name], name


def test_an_open_table_keeps_its_other_tests_and_its_sql(collect):
    nodes = {n["name"]: n for n in json.loads(collect(True, "internal")["shop.json"])["nodes"]}
    kinds = [t["is"] for c in nodes["stg_orders"]["columns"] for t in c.get("tests", [])]
    assert sorted(kinds) == ["not_null", "not_null", "unique"]
    assert nodes["stg_orders"]["sql"].startswith("https://github.com/shop/data/blob/")


def test_marks_reach_those_who_may_see_the_table(collect):
    def marked(audience: str) -> set[str]:
        nodes = json.loads(collect(True, audience)["shop.json"])["nodes"]
        return {c["name"] for n in nodes for c in n.get("columns", []) if c.get("pii")}

    assert {"order_id", "zz_margin", "zz_nick", "zz_tagged"} <= marked("secret")
    assert "order_id" in marked("internal")


def test_joins_reach_those_who_may_see_both_tables_and_who_joins_them(collect):
    def joined(audience: str) -> set[tuple[str, str]]:
        nodes = json.loads(collect(True, audience)["shop.json"])["nodes"]
        name = {n["id"]: n["name"] for n in nodes}
        return {(n["name"], name[j["to"]]) for n in nodes for j in n.get("joins", [])}

    closed = {
        *[("stg_orders", other) for other in (*SECRET[:1], *CONFIDENTIAL[1:])],
        ("int_paid_orders",) * 2,
    }
    assert closed <= joined("secret")
    assert not closed & joined("internal")
    assert ("stg_products", "stg_order_lines") in joined("internal")


def test_an_open_metric_stays(collect):
    nodes = {n["name"]: n for n in json.loads(collect(True, "internal")["shop.json"])["nodes"]}
    assert [p["metric"] for p in nodes["Board"]["parts"]] == ["orders"]


def test_rights_reach_only_those_who_may_see_everything(collect):
    assert not [name for name in collect(True, "confidential") if "access" in name]
    rights = json.loads(collect(True, "secret")["shop/access.json"])["rights"]
    assert (rights["everything"], len(rights["given"][0]["tables"])) == (["zz_root"], 3)
    assert ["platform_small.marts.daily_margin", "zz_ada"] in rights["above"]


def test_the_test_above_would_notice(collect):
    """Every file does say more to those who may see everything."""
    calm, loud = collect(False, "secret"), collect(True, "secret")
    assert loud.keys() == {"runs", "shop.json", *(f"shop/{n}.json" for n in (
        "access", "changes", "columns", "traces"))}  # fmt: skip
    same = [name for name in loud if calm[name] == loud[name]]
    assert not same
    assert not [name for name in loud if "zz_" not in loud[name]]


def test_only_the_rows_of_open_tests_can_be_asked_for(collect):
    """Which rows of an open table have no match in a closed one says what is in the closed one."""

    def named(audience: str) -> list[tuple[str, str]]:
        nodes = json.loads(collect(True, audience)["shop.json"])["nodes"]
        tests = [(n["name"], t) for n in nodes for c in n["columns"] for t in c.get("tests", [])]
        return sorted((name, t["is"]) for name, t in tests if "test" in t)

    assert named("internal") == [("stg_products", "accepted_values")]
    assert len(named("secret")) == 5
