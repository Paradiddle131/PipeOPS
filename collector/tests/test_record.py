import pytest
from conftest import EXAMPLE

from pipeops import record
from pipeops.cli import main


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "log.jsonl"
    for audience in ("secret", "internal", "public"):
        record.add(path, "collect", audience=audience)
    return path


def test_a_whole_record_has_no_broken_line(log):
    entries, broken = record.read(log)
    assert ([e["audience"] for e in entries], broken) == (["secret", "internal", "public"], None)


@pytest.mark.parametrize(
    "change", [lambda lines: lines[1:], lambda lines: [lines[0].replace("secret", "public"), *lines[1:]]]
)
def test_a_changed_or_missing_line_shows(log, change):
    log.write_text("\n".join(change(log.read_text().splitlines())) + "\n")
    assert record.read(log)[1] in (1, 2)


def test_collecting_for_an_audience_is_recorded_without_naming_what_was_cut(tmp_path, capsys):
    out, log = tmp_path / "shop.json", tmp_path / "log.jsonl"
    files = ["--dbt", EXAMPLE / "dbt", "--config", EXAMPLE / "pipeops.yml", "--out", out, "--log", log]
    assert main(["collect", "--audience", "internal", *map(str, files)]) == 0
    [entry], broken = record.read(log)
    assert (entry["audience"], entry["sha256"], broken) == ("internal", record.fingerprint(out), None)
    assert entry["cut"] > 0
    assert entry.keys() == {
        "at",
        "who",
        "did",
        "platform",
        "audience",
        "file",
        "sha256",
        "tables",
        "cut",
        "after",
    }
    assert not (tmp_path / "shop" / "access.json").exists()
    capsys.readouterr()
    assert main(["log", "--log", str(log)]) == 0
    assert "for internal" in capsys.readouterr().out
