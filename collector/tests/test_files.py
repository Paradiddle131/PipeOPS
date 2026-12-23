import json
from datetime import UTC, datetime, timedelta

import pytest

from pipeops import files

NOW = datetime(2026, 12, 23, tzinfo=UTC)


@pytest.fixture(autouse=True)
def window():
    files.read_since(NOW - timedelta(days=15))
    yield
    files.read_since(None)


def event(days, job, run):
    return {"eventTime": (NOW - timedelta(days=days)).isoformat(), "job": job, "run": run}


def about(document):
    return document["job"], document["run"]


def write(path, *documents):
    with path.open("a") as file:
        file.writelines(json.dumps(d) + "\n" for d in documents)


def runs(path, about=about):
    return [d["run"] for d in files.documents([path], about)]


def test_of_old_lines_only_the_last_runs_of_each_job_stay(tmp_path):
    path = tmp_path / "events.ndjson"
    write(path, event(50, "daily", 1), event(49, "daily", 2), event(48, "monthly", 3), event(47, "daily", 4))
    write(path, event(2, "daily", 5))
    assert runs(path) == runs(path) == [2, 4, 3, 5]
    write(path, event(1, "daily", 6))
    assert runs(path) == [2, 4, 3, 5, 6]


def test_old_lines_are_read_once(tmp_path, monkeypatch):
    path = tmp_path / "events.ndjson"
    write(path, *(event(50, "daily", n) for n in range(9)), event(1, "daily", 9))
    runs(path)
    read = []
    monkeypatch.setattr(files, "_time", lambda line: read.append(line))
    assert runs(path) == [7, 8, 9]
    assert len(read) == 1


def test_spans_that_are_old_go(tmp_path):
    path = tmp_path / "spans.jsonl"
    write(
        path,
        *(
            {"run": d, "endTimeUnixNano": f"{int((NOW - timedelta(days=d)).timestamp())}{0:09}"}
            for d in (20, 3)
        ),
    )
    assert runs(path, None) == [3]


def test_pods_that_are_old_go(tmp_path):
    path = tmp_path / "pods.jsonl"
    pods = (
        {"metadata": {"creationTimestamp": f"{NOW - timedelta(days=d):%Y-%m-%dT%H:%M:%SZ}"}, "run": d}
        for d in (20, 3)
    )
    write(path, *pods)
    assert runs(path, None) == [3]


def test_another_file_under_the_same_name_is_read_from_its_start(tmp_path):
    path = tmp_path / "events.ndjson"
    write(path, event(50, "daily", 1), event(49, "daily", 2))
    runs(path)
    path.write_text("")
    write(path, event(1, "daily", 3))
    assert runs(path) == [3]


def test_a_file_that_does_not_say_when_is_read_whole(tmp_path):
    path = tmp_path / "pods.json"
    path.write_text(json.dumps({"run": 1, "of": event(50, "a", 0)["job"]}, indent=1))
    assert runs(path, None) == runs(path, None) == [1]
