import json

import pytest
from conftest import make_graph

from pipeops import undeclared
from pipeops.columns import Project


def named(tmp_path, sql: str, compiled: bool = True, dialect: str = "bigquery") -> list[str]:
    at = {"database": "shop", "schema": "staging", "alias": "orders", "name": "orders"}
    model = {
        **at, "resource_type": "model", "unique_id": "model.shop.orders", "config": {},
        "compiled_code" if compiled else "raw_code": sql,
    }  # fmt: skip
    manifest = {"metadata": {"adapter_type": dialect}, "nodes": {"model.shop.orders": model}, "sources": {}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    graph = make_graph(
        {"shop.raw.lines": {}, "shop.staging.orders": {}}, [("shop.raw.lines", "shop.staging.orders")]
    )
    new = undeclared.add(graph, Project(tmp_path))
    assert set(new) <= {source for source, _ in graph.edges}
    return new


@pytest.mark.parametrize(
    ("sql", "found"),
    [
        ("select * from `shop.erp.Orders`", ["shop.erp.orders"]),
        ("with a as (select 1) select * from a join erp.orders_eu using (id)", ["shop.erp.orders_eu"]),
        ("select * from raw.lines", []),
        ("select * from another_target.lines", []),
        ("select * from raw.lines as l, l.parts", []),
        ("select * from erp.INFORMATION_SCHEMA.TABLES", []),
        ("select * from somewhere", []),
        ("select from from", []),
    ],
)
def test_names_the_tables_dbt_was_not_told_about(tmp_path, sql, found):
    assert named(tmp_path, sql) == found


def test_reads_sql_that_was_never_compiled(tmp_path):
    sql = """{{ config(materialized='table') }}
    select * from {{ ref('lines') }} join `shop.erp.fx` using (day) join {{ target.schema }}.other using (id)
    {% if is_incremental() %} where day > (select max(day) from {{ this }}) {% endif %}"""
    assert named(tmp_path, sql, compiled=False) == ["shop.erp.fx"]
