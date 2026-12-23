import json
import zipfile

import pytest
from conftest import make_graph

from pipeops import datahub, mquery, powerbi
from pipeops.config import Config

SALES = """table Sales
\tlineageTag: 1

\tcolumn Amount
\t\tdataType: decimal
\t\tsourceColumn: Amount

\tcolumn 'Sold on'
\t\tsourceColumn: day

\tcolumn Year = YEAR(Sales[Sold on])

\t/// What came in, [Costs] left out
\tmeasure 'Avg. price' = ```
\t\t\tVAR total = SUM(Sales[Amount]) -- not [Year]
\t\t\tRETURN DIVIDE(total, COUNTROWS(Shops))
\t\t\t```
\t\tformatString: 0

\tpartition Sales = m
\t\tmode: import
\t\tsource =
\t\t\t\tlet
\t\t\t\t    Source = PostgreSQL.Database(Server, "db"),
\t\t\t\t    #"Navigation 1" = Source{[Schema="marts",Item="sales"]}[Data],
\t\t\t\t    Renamed = Table.RenameColumns(#"Navigation 1", {{"amount", "Amount"}})
\t\t\t\tin
\t\t\t\t    Renamed

\tannotation PBI_ResultType = Table
"""
SHOPS = """table Shops
\tcolumn Name
\t\tsourceColumn: Name

\tpartition Shops = m
\t\tsource = Excel.Workbook(File.Contents("C:\\Users\\me\\shops.xlsx")){[Item="Shops",Kind="Sheet"]}[Data]
"""
CALENDAR = """table Calendar
\tcolumn Date
\t\tsourceColumn: [Date]

\tpartition Calendar = calculated
\t\tsource = CALENDAR(DATE(2026, 1, 1), DATE(2026, 12, 31))
"""


def shown(table: str, name: str, kind: str = "Column") -> dict:
    return {"field": {kind: {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}}


@pytest.fixture
def project(tmp_path):
    def write(at: str, said) -> None:
        path = tmp_path / at
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(said if isinstance(said, str) else json.dumps(said))

    write("Shop.SemanticModel/definition/tables/Sales.tmdl", SALES)
    write("Shop.SemanticModel/definition/tables/Shops.tmdl", SHOPS)
    write("Shop.SemanticModel/definition/tables/Calendar.tmdl", CALENDAR)
    write("Shop.SemanticModel/definition/expressions.tmdl", 'expression Server = "wh" meta [Type="Text"]\n')
    write("Week.Report/definition.pbir", {"datasetReference": {"byPath": {"path": "../Shop.SemanticModel"}}})
    pages = "Week.Report/definition/pages"
    write(f"{pages}/pages.json", {"pageOrder": ["b", "a"]})
    write(f"{pages}/a/page.json", {"displayName": "Prices"})
    write(f"{pages}/a/visuals/1/visual.json", {"visual": shown("Sales", "Avg. price", "Measure")})
    write(f"{pages}/b/page.json", {"displayName": "Dates"})
    write(f"{pages}/b/visuals/1/visual.json", {"visual": shown("Calendar", "Date")})
    return tmp_path


def read(*places, tables=("db.marts.sales",)):
    known = make_graph({t: {} for t in tables}, [])
    return datahub.collect({"powerbi": powerbi.collect(list(places))}, known, "postgres", Config())


def test_a_project_says_what_each_page_and_measure_is_made_of(project):
    graph, _ = read(project)
    report = graph.nodes["dashboard:powerbi:Week"]
    assert report["kind"] == "report" and report["seen_by"] == ["powerbi"]
    assert "source_unknown" not in report
    # A calendar is worked out inside the report, so a page of dates misses nothing.
    assert report["parts"] == [
        {"name": "Dates"},
        {"name": "Prices", "tables": ["db.marts.sales", "file:"]},
    ]
    assert graph.nodes["file:"]["parts"] == [{"name": "shops.xlsx"}]
    assert graph.column_edges == {
        ("db.marts.sales", "amount", "dashboard:powerbi:Week", "avg. price", "transformation")
    }


def test_a_report_without_its_model_is_shown_with_its_source_unknown(project):
    live = "Data Source=powerbi://api.powerbi.com/v1.0/myorg/Team;initial catalog={}"
    pbir = project / "Week.Report" / "definition.pbir"
    pbir.write_text(
        json.dumps({"datasetReference": {"byConnection": {"connectionString": live.format("Gone")}}})
    )
    report = read(project)[0].nodes["dashboard:powerbi:Week"]
    assert report["source_unknown"] and report["knowledge"] == "unknown"
    pbir.write_text(
        json.dumps({"datasetReference": {"byConnection": {"connectionString": live.format("shop")}}})
    )
    assert "source_unknown" not in read(project)[0].nodes["dashboard:powerbi:Week"]


def test_a_template_holds_its_model_and_its_pages(tmp_path):
    query = ["let", '  s = GoogleBigQuery.Database(){[Name="db"]}[Data]{[Name="marts"]}[Data]', "in", "  s"]
    partitions = [{"source": {"type": "m", "expression": 'Marts{[Name="sales",Kind="Table"]}[Data]'}}]
    model = {
        "expressions": [{"name": "Marts", "expression": query}],
        "tables": [{"name": "Sales", "columns": [{"name": "amount"}], "partitions": partitions}],
    }
    used = {"Column": {"Expression": {"SourceRef": {"Source": "s"}}, "Property": "amount"}}
    config = {
        "singleVisual": {"prototypeQuery": {"From": [{"Name": "s", "Entity": "Sales"}], "Select": [used]}}
    }
    layout = {"sections": [{"displayName": "Money", "visualContainers": [{"config": json.dumps(config)}]}]}
    path = tmp_path / "Till.pbit"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("DataModelSchema", json.dumps({"model": model}).encode("utf-16-le"))
        archive.writestr("Report/Layout", json.dumps(layout).encode("utf-16-le"))
    known = make_graph({"db.marts.sales": {}}, [])
    graph, _ = datahub.collect({"powerbi": powerbi.collect([path])}, known, "bigquery", Config())
    assert graph.nodes["dashboard:powerbi:Till"]["parts"] == [{"name": "Money", "tables": ["db.marts.sales"]}]
    assert ("db.marts.sales", "amount") in {edge[:2] for edge in graph.column_edges}


@pytest.mark.parametrize(
    ("query", "origins", "unclear"),
    [
        (
            'Snowflake.Databases("a","w"){[Name="DB"]}[Data]{[Name="S"]}[Data]{[Name="T"]}[Data]',
            ["DB.S.T"],
            0,
        ),
        (
            'Sql.Database("a","db",[Query="with x as (select 1) select * from s.t join x on 1=1"])',
            ["db.s.t"],
            0,
        ),
        ('Value.NativeQuery(PostgreSQL.Database("a","db"), "select now()")', [], 0),
        ('let load = (n) => Sql.Database("a","db"){[Schema="s",Item=n]}[Data] in load("t")', ["db.s.t"], 0),
        ('let load = (n) => Sql.Database("a","db"){[Schema="s",Item=n]}[Data] in load(Which)', [], 1),
        ('let a = Sql.Database("a","db"), b = a{[Schema="s",Item="t"]}[Data] in B', ["db.s.t"], 0),
        ('Csv.Document(Web.Contents("https://user:pw@shop.example/a.csv?key=1"))', ["shop.example/a.csv"], 0),
        ("Table.Combine({Elsewhere, Elsewhere})", [], 1),
        ('Table.FromRows({{1, "a"}}, type table [n = number, c = text])', [], 0),
    ],
)
def test_the_tables_behind_a_power_query(query, origins, unclear):
    found = mquery.read(query, {})
    assert [".".join(o.path) for o in found.origins] == origins
    assert found.unclear == bool(unclear)


def test_queries_kept_in_one_document():
    text = 'section Section1;\nshared Sales = let a = "x;y" in a;\nshared #"The till" = 1;'
    assert mquery.section(text) == {"Sales": 'let a = "x;y" in a', "The till": "1"}


@pytest.mark.parametrize(
    ("steps", "plain"),
    [
        (
            'T = S{[Schema="a",Item="b"]}[Data], R = Table.RenameColumns(T, {{"x", "y"}}), '
            'U = Table.TransformColumnTypes(R, {{"y", Int64.Type}})',
            True,
        ),
        ('T = S{[Schema="a",Item="b"]}[Data], R = Table.SelectRows(T, each [x] > 1)', False),
        ('T = PostgreSQL.Database("wh", "db", [Query="select y from b where x > 1"])', False),
        ('R = Value.NativeQuery(S, "select y from a.b where x > 1")', False),
    ],
)
def test_a_step_that_chooses_rows_uses_columns_of_its_own(steps, plain):
    assert mquery.as_it_is(f'let S = PostgreSQL.Database("wh", "db"), {steps} in R') == plain


def test_two_tables_on_a_page_use_the_columns_that_join_them(project):
    said = "relationship 1\n\tfromColumn: Sales.'Sold on'\n\ttoColumn: Calendar.Date\n"
    (project / "Shop.SemanticModel/definition/relationships.tmdl").write_text(said)
    visual = project / "Week.Report/definition/pages/b/visuals/1/visual.json"
    visual.write_text(json.dumps([shown("Calendar", "Date"), shown("Sales", "Avg. price", "Measure")]))
    graph, _ = datahub.collect(
        {"powerbi": powerbi.collect([project])}, make_graph({"db.marts.sales": {}}, []), "postgres", Config()
    )
    assert {e[1] for e in graph.column_edges if e[0] == "db.marts.sales"} == {"amount", "day"}
    assert not graph.column_unsure
