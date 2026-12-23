import json
import os

import pytest
import yaml
from conftest import EXAMPLE, NOW

from pipeops import marks
from pipeops.cli import build
from pipeops.config import Config
from pipeops.graph import ConfigError, Graph
from pipeops.values import personal_columns


def graph(**tables: list[dict]) -> Graph:
    return Graph({at.replace("__", "."): {"columns": columns} for at, columns in tables.items()})


def marked(found: Graph) -> set[str]:
    return {f"{at}.{c['name']}" for at, n in found.nodes.items() for c in n["columns"] if c.get("pii")}


def contract(path, properties: list[dict], table: str = "pay", **server: str):
    doc = {"kind": "DataContract", "servers": [server], "schema": [{"name": table, "properties": properties}]}
    path.write_text(yaml.safe_dump(doc))
    return path


def test_a_contract_marks_all_that_it_does_not_call_open(tmp_path):
    said = {
        "who": "personal",
        "IBAN": "Restricted",
        "day": "public",
        "sum": "Internal",
        "note": None,
        "x": "odd",
    }
    columns = [{"name": name, "classification": word} for name, word in said.items()]
    columns.append({"name": "home", "properties": [{"name": "city", "classification": "personal"}]})
    columns.append({"name": "kin", "items": {"classification": "personal"}})
    columns.append({"name": "Boss", "physicalName": "boss_ref", "classification": "personal"})
    found = graph(
        shop__main__pay=[{"name": "who", "pii": False}, {"name": "day", "pii": True}, {"name": "sum"}]
    )
    assert marks.add(found, [contract(tmp_path / "pay.yaml", columns)]) == []
    names = {c["name"] for c in found.nodes["shop.main.pay"]["columns"] if c.get("pii")}
    assert names == {"who", "iban", "day", "x", "home", "kin", "boss_ref"}


def test_a_contract_is_about_the_table_in_its_schema_or_else_all_with_that_name(tmp_path):
    file = contract(tmp_path / "pay.yaml", [{"name": "who", "classification": "pii"}], schema="main")
    found = graph(a__raw__pay=[], a__main__pay=[], a__main__repay=[], exposure__x__pay=[])
    assert marks.add(found, [file]) == []
    assert marked(found) == {"a.main.pay.who"}
    found = graph(a__raw__pay=[], a__dev__pay=[])
    marks.add(found, [file])
    assert marked(found) == {"a.raw.pay.who", "a.dev.pay.who"}
    assert marks.add(graph(a__main__repay=[]), [file]) == ["pay"]


def test_tables_as_bigquery_prints_them(tmp_path):
    def table(name: str, *fields: dict) -> str:
        at = {"projectId": "p", "datasetId": "hr", "tableId": name}
        return json.dumps({"tableReference": at, "schema": {"fields": list(fields)}}, indent=1)

    tag = {"policyTags": {"names": ["projects/p/locations/eu/taxonomies/1/policyTags/2"]}}
    staff = [{"name": "Salary_EUR", **tag}, {"name": "day", "policyTags": {}}]
    staff.append({"name": "home", "fields": [{"name": "city", **tag}]})
    file = tmp_path / "tables.json"
    file.write_text(table("staff", *staff) + "\n" + table("orders", {"name": "id"}) + table("ref", staff[0]))
    found = graph(p__hr__staff=[{"name": "salary_eur"}, {"name": "day"}, {"name": "home"}], p__hr__ref=[])
    assert marks.add(found, [file]) == []
    assert marked(found) == {"p.hr.staff.salary_eur", "p.hr.staff.home", "p.hr.ref.salary_eur"}


@pytest.mark.parametrize("text", ["models: []", "{", "[1]", "a: b: c", ""])
def test_a_file_with_something_else_is_refused(tmp_path, text):
    (tmp_path / "x.yaml").write_text(text)
    with pytest.raises(ConfigError, match=r"x\.yaml"):
        marks.add(Graph(), [tmp_path / "x.yaml"])


def test_what_is_made_from_a_marked_column_is_personal_too(tmp_path):
    config = Config.load(EXAMPLE / "pipeops.yml")
    file = contract(tmp_path / "c.yaml", [{"name": "order_id", "classification": "personal"}], "stg_orders")
    before = personal_columns(build(EXAMPLE / "dbt", [], [], config, NOW)[0])
    after = personal_columns(build(EXAMPLE / "dbt", [], [], config, NOW, marked=[file])[0])
    assert before < after
    assert {at for at, _ in after - before} > {"platform_small.staging.stg_orders"}


def test_a_live_map_waits_for_a_lost_contract_and_keeps_an_old_one(follow, tmp_path):
    """Otherwise what it marks would quietly be shown."""
    file = tmp_path / "c.yaml"
    platform = follow("--marks", str(file))
    platform.turn()
    assert platform.trouble
    assert not (tmp_path / "out/shop.json").exists()
    contract(file, [{"name": "order_id", "classification": "personal"}], "stg_orders")
    os.utime(file, (0, 0))  # Contracts seldom change.
    platform.turn()
    assert platform.trouble is None
    nodes = json.loads((tmp_path / "out/shop.json").read_text())["nodes"]
    orders = next(n for n in nodes if n["name"] == "stg_orders")
    assert [c["name"] for c in orders["columns"] if c.get("pii")] == ["order_id"]


def test_a_mark_reaches_every_table_that_a_union_copies():
    found = graph(
        raw__us=[], raw__uk=[], main__pay=[{"name": "who", "pii": True}, {"name": "key", "pii": True}]
    )
    found.column_edges = {
        ("raw.us", "name", "main.pay", "who", "identity"),
        ("raw.uk", "supplier", "main.pay", "who", "identity"),
        ("raw.us", "day", "main.pay", "key", "transformation"),  # A day is not personal for being in a key.
        ("raw.us", "id", "main.pay", "key", "transformation"),
    }
    made = {("main.pay", "who"), ("main.pay", "key")}
    assert personal_columns(found) == {("raw.us", "name"), ("raw.uk", "supplier"), *made}
