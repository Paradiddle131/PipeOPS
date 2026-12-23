import json

import pytest
from conftest import make_graph

from pipeops import grants, reads
from pipeops.values import personal_columns

CUSTOMERS, SALES = "shop.main.customers", "shop.main.daily"
COLUMNS = {
    CUSTOMERS: {"id": "integer", "email": "text", "country": "text"},
    SALES: {"day": "date", "net": "numeric"},
}


class Project:
    dialect, ephemeral, files, types = "postgres", {}, {}, COLUMNS
    columns = {at: list(names) for at, names in COLUMNS.items()}


@pytest.fixture
def graph():
    nodes = {at: {"name": at.split(".")[-1]} for at in COLUMNS}
    for at, node in nodes.items():
        node["columns"] = [{"name": n, "type": t} for n, t in COLUMNS[at].items()]
    nodes |= {"mailing": {"stage": "output"}, "agency": {"stage": "output"}}
    return make_graph(nodes, [(CUSTOMERS, "mailing"), ("mailing", "agency")])


@pytest.fixture
def ask(graph, tmp_path):
    def run(*messages, user="ada", own=()):
        said = [m if isinstance(m, dict) else {"message": f"statement: {m}"} for m in messages]
        base = {"timestamp": "2026-12-22 09:00:00.1 UTC", "user": user, "dbname": "shop", "session_id": "s"}
        log = tmp_path / "log.json"
        log.write_text("\n".join(json.dumps(base | {"error_severity": "LOG"} | m) for m in said))
        return reads.collect([log], graph, Project(), own)

    return run


@pytest.mark.parametrize(
    ("sql", "seen"),
    [
        ("select * from main.customers", ["country", "email", "id"]),
        ("select country, count(*) from main.customers where email like '%x' group by 1", ["country"]),
        ("select count(distinct email) from main.customers", []),
        ("select max(email) from customers", ["email"]),
        ("with c as (select email e from main.customers) select upper(e) from c", ["email"]),
        ("/* a tool */ DECLARE big NO SCROLL CURSOR FOR select id from main.customers;", ["id"]),
    ],
)
def test_only_columns_whose_values_came_out_count_as_seen(ask, sql, seen):
    [read] = ask(sql)["reads"]
    assert (read["table"], read["columns"]) == (CUSTOMERS, seen)
    assert read.get("personal", []) == [c for c in seen if c == "email"]


def test_what_a_query_needs_beside_what_it_shows_is_told_apart(ask):
    """A column that goes breaks a query too when it only chooses rows there, or is added up."""
    [read] = ask("select country, count(distinct id) from main.customers where email like '%x' group by 1")[
        "reads"
    ]
    assert (read["columns"], read["used"]) == (["country"], {"email": "filter", "id": "aggregation"})
    [read] = ask("select sum(net) from main.daily order by max(day)")["reads"]
    assert (read["columns"], read["used"]) == ([], {"day": "sort", "net": "aggregation"})


def test_a_copy_and_an_export_are_named(ask):
    [read] = ask(
        "create table scratch.mine as select email from main.customers",
        "COPY (select id from main.customers) TO STDOUT csv",
        "copy main.customers (country) to stdout",
    )["reads"]
    assert read["copied_to"] == ["shop.scratch.mine"]
    assert read["exported"] == 2
    assert read["columns"] == ["country", "email", "id"]


def test_what_was_refused_was_not_read(ask):
    error = {"error_severity": "ERROR", "message": "permission denied for table customers"}
    [read] = ask("select * from main.customers", error)["reads"]
    assert (read["refused"], read["days"], read["columns"]) == (1, {}, [])


def test_a_query_that_failed_showed_nothing(ask):
    error = {"error_severity": "ERROR", "message": "division by zero"}
    assert ask("select 1/0 from main.customers", error)["reads"] == []


def test_pipelines_are_not_readers(ask):
    dbt = '/* {"app": "dbt"} */ select * from main.customers'
    assert (
        ask(
            dbt,
            "/* pipeops */ select id from main.customers",
            "insert into main.daily select * from main.daily",
        )["reads"]
        == []
    )
    assert ask("select * from main.customers", user="loader", own=["loader"])["reads"] == []


def test_a_query_nobody_can_read_is_counted(ask):
    assert ask("select from from where")["unclear"] == 1


@pytest.fixture
def jobs(graph, tmp_path):
    def run(*listed):
        project = Project()
        project.dialect = "bigquery"
        base = {
            "creation_time": "2026-12-22 09:00:00",
            "user_email": "ada@shop.example",
            "project_id": "shop",
        }
        (tmp_path / "jobs.json").write_text(json.dumps([base | job for job in listed]))
        return reads.collect([tmp_path / "jobs.json"], graph, project)

    return run


def test_bigquery_lists_jobs(jobs):
    label = {"key": "requestor", "value": "looker_studio"}
    took = {"start_time": "2026-12-22T09:00:00.25Z", "end_time": "2026-12-22T09:00:01Z"}
    query = {"query": "select `email` from `shop.main.customers`", "total_bytes_billed": "10485760"}
    [read] = jobs(query | took | {"state": "DONE", "labels": [label]})["reads"]
    assert (read["who"], read["personal"]) == ("ada@shop.example", ["email"])
    assert (read["bytes"], read["seconds"], read["through"]) == (10485760, 0.75, ["looker_studio"])


def test_a_table_of_one_day_belongs_to_the_table_of_all_days(jobs, graph):
    graph.nodes["shop.main.events_*"] = graph.nodes[SALES]
    found = jobs({"query": "select count(*) from `shop.main.events_20261222`"})
    assert [read["table"] for read in found["reads"]] == ["shop.main.events_*"]


def test_a_script_and_its_statements_count_once(jobs):
    statement = "select id from main.customers"
    script = {"query": f"{statement}; select 1", "statement_type": "SCRIPT", "total_bytes_billed": 20}
    found = jobs(script, {"query": statement, "statement_type": "SELECT", "total_bytes_billed": 20})
    assert (found["reads"][0]["bytes"], found["unclear"]) == (20, 0)


@pytest.mark.parametrize(
    "what", ["Table shop:main.customers: User does not", "BigQuery: User has neither fine"]
)
def test_bigquery_can_refuse_a_table_or_a_column_in_it(jobs, what):
    error = {"reason": "accessDenied", "message": f"Access Denied: {what}"}
    [read] = jobs({"query": "select email from main.customers", "error_result": error})["reads"]
    assert (read["table"], read["refused"], read["columns"]) == (CUSTOMERS, 1, [])


def test_a_file_with_personal_data_says_who_gets_it(graph):
    assert grants.given(graph, {}) == [
        {"node": "mailing", "personal": [[CUSTOMERS, "email"]], "to": ["agency"]}
    ]


def test_the_name_in_a_table_of_people_is_personal():
    columns = {"columns": [{"name": "name"}]}
    assert personal_columns(make_graph({"customers": columns, "products": columns}, [])) == {
        ("customers", "name")
    }


def test_the_same_question_with_other_values_is_one_query_without_them(ask):
    [query] = ask(
        "select email from customers where country = 'it''s' and id > 12.5 -- for Bo",
        {"message": "duration: 1500.0 ms"},
        {"message": "duration: 500 ms  statement: select email from customers where country = '' and id > 3"},
        "select id from customers",
    )["queries"]
    assert query["sql"] == "select email from customers where country = ? and id > ?"
    assert (query["times"], query["seconds"], query["tables"]) == (2, 2, [CUSTOMERS])


def test_a_table_named_in_a_query_nobody_can_read_may_be_in_use(ask):
    assert ask("select from from where Customers")["unsure"] == [("ada", CUSTOMERS)]
