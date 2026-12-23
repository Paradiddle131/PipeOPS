import json

import pytest
from conftest import EXAMPLE

from pipeops.config import Config
from pipeops.dbt import (
    Latest,
    Runs,
    _add_tests,
    _columns,
    _place,
    _place_unnamed,
    _promise,
    _table,
    address,
    collect,
    target_folder,
)
from pipeops.graph import ConfigError, Graph


@pytest.mark.parametrize(
    ("folders", "name", "expected"),
    [
        (["staging", "payments"], "stg_cards", ("staging", "payments")),
        (["finance", "marts"], "revenue", ("marts", "finance")),
        (["marts"], "revenue", ("marts", None)),
        (["finance"], "stg_cards", ("staging", "finance")),
        (["finance"], "revenue", ("finance", "finance")),
        ([], "int_cards", ("intermediate", None)),
        ([], "revenue", ("models", None)),
    ],
)
def test_folders_name_the_layer_and_the_domain_in_either_order(folders, name, expected):
    path = "/".join(["models", *folders, f"{name}.sql"])
    item = {"name": name, "original_file_path": path, "resource_type": "model"}
    assert _place({**item, "fqn": ["shop", *folders, name]}, Config()) == expected


def test_a_seed_is_raw_unless_its_folder_says_otherwise():
    item = {"name": "codes", "resource_type": "seed"}
    for folder, expected in (("terminology", ("seeds", "terminology")), ("silver", ("silver", None))):
        item |= {"original_file_path": f"seeds/{folder}/codes.csv", "fqn": ["shop", folder, "codes"]}
        assert _place(item, Config()) == expected


@pytest.mark.parametrize(
    ("file", "fqn", "expected"),
    [
        ("marts/ledger/ledger.sql", ["marts", "ledger", "ledger"], "ledger"),
        ("marts/ledger_v2.sql", ["marts", "ledger", "v2"], None),
    ],
)
def test_a_table_may_be_called_after_its_folder(file, fqn, expected):
    item = {"name": "ledger", "original_file_path": f"models/{file}", "resource_type": "model"}
    assert _place({**item, "fqn": ["shop", *fqn]}, Config()) == ("marts", expected)


def test_a_folder_that_names_no_layer_goes_before_what_is_made_from_it():
    graph = Graph()
    for at, stage in (("days", None), ("periods", None), ("checks", None), ("totals", "intermediate")):
        graph.nodes[at] = {"id": at, "stage": stage}
    for edge in (("days", "periods"), ("periods", "totals"), ("totals", "checks")):
        graph.link(*edge, ["dbt"])
    _place_unnamed(graph)
    assert [n["stage"] for n in graph.nodes.values()] == [
        "intermediate",
        "intermediate",
        "mart",
        "intermediate",
    ]


def test_without_any_layer_what_comes_first_and_last_tells_them_apart():
    graph = Graph()
    for at in ("clean", "joined", "report", "alone"):
        graph.nodes[at] = {"id": at, "stage": None, "kind": "model"}
    graph.nodes["landed"] = {"id": "landed", "stage": "raw", "kind": "table"}
    for edge in (("landed", "clean"), ("clean", "joined"), ("joined", "report"), ("landed", "alone")):
        graph.link(*edge, ["dbt"])
    _place_unnamed(graph)
    assert [n["stage"] for n in graph.nodes.values()] == ["staging", "intermediate", "mart", "mart", "raw"]


def test_a_skipped_test_keeps_what_it_found_before(tmp_path):
    files = []
    for day, status in (("01", "pass"), ("02", "skipped")):
        result = {"unique_id": "test.shop.a", "status": status, "timing": [], "execution_time": 1}
        about = {"generated_at": f"2026-01-{day}T00:00:00Z", "invocation_id": day}
        files.append(tmp_path / f"{day}.json")
        files[-1].write_text(json.dumps({"metadata": about, "args": {}, "results": [result]}))
    assert Runs(files).last["test.shop.a"]["state"] == "pass"
    assert Latest().needed(files, since=1e12)[0] == files[0]


def test_the_project_folder_will_do_and_a_wrong_one_says_what_to_run(tmp_path):
    (tmp_path / "target").mkdir()
    with pytest.raises(ConfigError, match="dbt parse"):
        target_folder(tmp_path)
    (tmp_path / "target" / "manifest.json").write_text(json.dumps({}))
    assert target_folder(tmp_path) == target_folder(tmp_path / "target") == tmp_path / "target"


@pytest.mark.parametrize(("groups", "expected"), [(1, "sales"), (2, "analytics")])
def test_a_group_names_the_domain_only_where_there_is_more_than_one(groups, expected):
    item = {"name": "orders", "original_file_path": "models/gold/orders.sql", "resource_type": "model"}
    item |= {"fqn": ["shop", "gold", "orders"], "config": {"group": "analytics"}, "tags": ["gold", "sales"]}
    assert _table("model.shop.orders", item, Config(), groups, {"sales", "stock"})["domain"] == expected


@pytest.mark.parametrize(("others", "expected"), [({"stock"}, "sales"), (set(), None)])
def test_a_tag_names_the_domain_only_where_there_is_more_than_one(others, expected):
    item = {"name": "orders", "original_file_path": "models/gold/orders.sql", "resource_type": "model"}
    item |= {"fqn": ["shop", "gold", "orders"], "tags": ["gold", "incremental", "sales"]}
    assert _table("model.shop.orders", item, Config(), 0, {"sales", None, *others})["domain"] == expected


def test_a_column_knows_what_its_tests_promise():
    shop = {"schema": "main", "database": "shop"}
    items = {k: {**shop, "name": k, "alias": k, "resource_type": "model"} for k in ("orders", "customers")}

    def said(name, state=None, **kwargs):
        test = {
            "name": f"{name}_orders",
            "attached_node": "orders",
            "depends_on": {"nodes": ["customers", "orders"] if "to" in kwargs else ["orders"]},
        }
        return _promise(test | {"test_metadata": {"name": name, "kwargs": kwargs}}, items, state)

    node = {"columns": [{"name": "status"}, {"name": "customer_id"}]}
    promises = [
        ("STATUS", said("accepted_values", "error", values=["paid", 1])),
        ("customer_id", said("relationships", "pass", to="ref('customers')", field="id")),
        ("gone", said("unique")),
        (None, said("unique_combination_of_columns", "warn", combination_of_columns=["Day", "shop"])),
    ]
    _add_tests(node, promises)
    status, customer = node["columns"]
    assert status["tests"] == [{"is": "accepted_values", "state": "fail", "values": ["paid", "1"]}]
    assert customer["tests"] == [
        {"is": "relationships", "state": "pass", "to": "shop.main.customers", "asks": ["shop.main.customers"]}
    ]
    together = {"is": "unique_combination_of_columns", "state": "warn", "columns": ["day", "shop"]}
    together["test"] = "unique_combination_of_columns_orders"  # Its rows can be asked for.
    assert node["tests"] == [{"is": "unique", "columns": ["gone"]}, together]


def test_a_column_that_only_the_project_describes_is_not_there():
    def described(name, **meta):
        return {"name": name, "description": f"The {name}.", "meta": meta}

    item = {
        "columns": {c["name"]: c for c in (described("ID"), described("day"), described("mail", pii=True))}
    }
    catalog = {"columns": {"id": {"type": "int"}, "amount": {"type": "numeric"}}}
    assert [c["name"] for c in _columns(item, catalog)] == ["id", "amount", "mail"]  # A label always counts.
    assert [c["name"] for c in _columns(item, {})] == ["id", "day", "mail"]


def test_a_policy_tag_marks_a_personal_column_also_where_it_was_left_empty():
    tags = {"salary": ["projects/p/policyTags/1"], "ref": [""], "day": [], "home.city": ["t"], "note": None}
    item = {"columns": {name: {"name": name, "policy_tags": t} for name, t in tags.items()}}
    item["columns"]["ref"]["meta"] = {"pii": False}  # The stricter one counts.
    item["columns"]["late"] = {"name": "late", "config": {"policy_tags": [""]}}
    catalog = {"columns": {n: {"type": "x"} for n in ("salary", "ref", "day", "home", "note", "late")}}
    marked = {c["name"] for c in _columns(item, catalog) if c.get("pii")}
    assert marked == {"salary", "ref", "home", "late"}


def test_a_mark_on_either_side_of_a_table_that_is_model_and_source_counts(tmp_path):
    manifest = json.loads((EXAMPLE / "dbt" / "manifest.json").read_text())
    model = next(n for n in manifest["nodes"].values() if n["name"] == "stg_orders")
    column = {"name": "order_id", "policy_tags": ["t"]}
    source = {**model, "resource_type": "source", "source_name": "again", "identifier": model["alias"]}
    manifest["sources"]["source.x.again.stg_orders"] = {**source, "columns": {"order_id": column}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    nodes = collect(tmp_path, [], Config()).nodes
    assert [c["name"] for c in nodes[address(model)]["columns"] if c.get("pii")] == ["order_id"]
