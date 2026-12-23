import json

import pytest

from pipeops.config import Config
from pipeops.dbt import _place, _table, target_folder
from pipeops.graph import ConfigError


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
    item = {"name": "codes", "original_file_path": "seeds/codes.csv", "resource_type": "seed"}
    assert _place({**item, "fqn": ["shop", "terminology", "codes"]}, Config()) == ("seeds", "terminology")
    assert _place({**item, "fqn": ["shop", "silver", "codes"]}, Config()) == ("silver", None)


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
    assert _table("model.shop.orders", item, Config(), groups)["domain"] == expected
