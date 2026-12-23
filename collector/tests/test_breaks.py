import json
from argparse import Namespace

import pytest
from test_changes import Shop

from pipeops import breaks
from pipeops.graph import ConfigError

OLD = {
    "orders": "select id, amount, day from w.raw.orders",
    "sales": "select day, sum(amount) as total from w.s.orders group by day",
    "top": "select total from w.s.sales",
    "terms": "select 1 as one",
}
NEW = OLD | {"orders": "select id, day from w.raw.orders"}
ADAPTED = NEW | {"sales": "select day, count(id) as total from w.s.orders group by day"}


class Pull:
    """A pull request that takes `amount` out of orders."""

    def __init__(self, path):
        self.shop, self.path = Shop(path), path
        self.nodes = self.shop.graph.nodes
        for at in self.nodes:
            self.nodes[at]["name"] = at.rsplit(".")[-1]
            self.label(at, "public")
        self.output("dash", "Sales dashboard", "w.s.top")

    def output(self, at: str, name: str, reads: str) -> None:
        self.nodes[at] = {**self.nodes["w.s.top"], "id": at, "name": name, "kind": "app", "stage": "output"}
        del self.nodes[at]["dbt_id"]
        self.shop.graph.link(reads, at, ["yaml"])

    def label(self, at: str, label: str) -> None:
        self.nodes[at] |= {"sensitivity": label, "sensitivity_inherited": label}

    def says(self, old=OLD, new=NEW, audience="public", labels=None, **files) -> str | None:
        base = self.shop.git("rev-parse", "HEAD")
        files = {f"dbt/models/{n}.sql": sql for n, sql in new.items() if old.get(n) != sql} | files
        head = self.shop.commit("Change", **files)
        for commit, queries in ((base, old), (head, new)):
            self.shop.compile(commit, **queries)
        folders = [self.shop.versions / self.shop.git("rev-parse", f"{c}:dbt") for c in (base, head)]
        after = json.loads((folders[1] / "manifest.json").read_text())
        for name, label in (labels or {}).items():
            after["nodes"][f"model.shop.{name}"]["config"]["meta"] = {"sensitivity": label}
        (folders[1] / "manifest.json").write_text(json.dumps(after))
        out = self.path / "comment.md"
        out.write_text("From an earlier push")
        breaks.write(
            Namespace(before=folders[0], after=folders[1], base=base, head=head, repo=self.shop.path,
                      audience=audience, out=out),
            self.shop.graph, self.shop.config,
        )  # fmt: skip
        return out.read_text() if out.exists() else None


@pytest.fixture
def pull(tmp_path) -> Pull:
    return Pull(tmp_path)


def test_it_says_what_goes_who_reads_it_and_what_that_reaches(pull):
    assert pull.says() == (
        "### What this breaks\n\n"
        "- <code>amount</code> goes from **orders**. Still read by **sales**.\n\n"
        "It can reach **Sales dashboard**.\n"
    )


def test_it_is_silent_when_every_reader_is_changed_too(pull):
    assert pull.says(new=ADAPTED) is None


def test_a_dashboard_whose_columns_nobody_knows_may_read_it(pull):
    pull.output("list", "Mailing *list*", "w.s.orders")
    said = pull.says(new=ADAPTED)
    assert "Perhaps read by **Mailing &#42;list&#42;**, whose columns are not known." in said


def test_a_table_that_goes_still_has_its_dashboard(pull):
    new = {k: v for k, v in OLD.items() if k != "top"}
    assert "**top** goes. It is read by **Sales dashboard**." in pull.says(
        new=new, **{"dbt/models/top.sql": None}
    )


def test_a_secret_reader_looks_like_none(pull, capsys):
    pull.label("w.s.sales", "secret")
    assert pull.says() is None
    assert "sales" not in "".join(capsys.readouterr())


@pytest.mark.parametrize("sql", [OLD["sales"], "select count(id) as total from w.s.orders"])
def test_a_confidential_reader_is_named_whether_it_reads_the_column_or_not(pull, sql):
    """The line on the map is there for all, what it reads is not."""
    pull.label("w.s.sales", "confidential")
    said = pull.says(old=OLD | {"sales": sql}, new=NEW | {"sales": sql})
    assert "goes from **orders**. Perhaps read by **sales**, whose" in said


def test_a_stricter_label_counts_at_once_and_a_looser_one_after_the_merge(pull):
    assert pull.says(labels={"orders": "secret"}) is None


def test_a_looser_label_does_not_open_a_table(pull):
    pull.label("w.s.orders", "secret")
    assert pull.says(labels={"orders": "public"}) is None


def test_it_does_not_pass_off_closed_tables_as_fine(pull):
    for at in pull.nodes:
        pull.label(at, "confidential")
    with pytest.raises(ConfigError, match="every table is closed"):
        pull.says()
