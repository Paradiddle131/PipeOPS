from pipeops import logs
from pipeops.text import without_values


def say(*lines, level="info"):
    return [{"event": line, "level": level} for line in lines]


def test_the_reason_is_found_before_the_clean_up_after_it():
    log = say(
        "batch 1 done, 0 errors",
        "2026-12-23 01:12:39 ERROR loader: column tier has type STRING, table expects INT64",
        *(f"releasing connection {n}" for n in range(50)),
        "Command exited with return code 1",
    )
    log += say("Task failed with exception", level="error")
    assert logs.pick(log) == {"lines": [log[1]["event"]], "of": 54}


def test_an_error_that_repeats_all_that_was_printed_adds_nothing():
    """As Cosmos raises it."""
    printed = (
        "23:16:03  Found 14 models", "23:16:04  Completed with 1 error, and 0 warnings:",
        "23:16:04  [ERROR]: in test unique_orders (models/schema.yml)",
        "23:16:04    Got 3 results, configured to fail if != 0",
        *(f"23:16:04  note {word}" for word in ("a", "b", "c", "d")), "23:16:04  Done. PASS=5 WARN=0 ERROR=1",
    )  # fmt: skip
    problem = {"exc_type": "AirflowException", "exc_value": "\n".join(["dbt command failed.", *printed])}
    log = say(*printed) + [
        {"event": "Task failed with exception", "level": "error", "error_detail": [problem]}
    ]
    assert logs.pick(log)["lines"] == list(printed[2:4])


def test_a_traceback_keeps_where_and_what_but_not_the_code_it_quotes():
    lines = logs.pick(
        say(
            "Traceback (most recent call last):",
            '  File "/jobs/load.py", line 4, in <module>',
            '    connect(password="hunter2")',
            '  File "/venv/site-packages/db.py", line 90, in connect',
            "    raise Refused(host)",
            "db.ConnectionError: no route to db1",
        )
    )["lines"]
    assert lines == ['  File "/jobs/load.py", line 4, in <module>', "db.ConnectionError: no route to db1"]


def test_when_no_line_sounds_like_it_the_reason_is_what_a_good_run_does_not_say():
    bad = say("start", "rows: source 14, loaded 12", "removed part 3", "Command exited with return code 4")
    good = say("start", "removed part 9", "Command exited with return code 0")
    assert logs.pick(bad, lambda: good)["lines"] == ["rows: source 14, loaded 12"]


def test_a_good_log_is_only_asked_for_when_it_is_needed():
    def never():
        raise AssertionError

    assert logs.pick(say("cp: cannot stat 'a.csv'"), never)["lines"]
    assert logs.pick([], never) == {"lines": [], "of": 0}


def test_a_long_line_loses_its_middle():
    (line,) = logs.pick(say("ERROR " + "x" * 900 + " caused by: name not known"))["lines"]
    assert len(line) < 400
    assert line.endswith("name not known")


def test_keys_and_rows_stay_out_of_what_a_program_says():
    kept = {
        "to postgresql://loader:S3cret!@db1:5432/sales": "to postgresql://loader:…@db1:5432/sales",
        "GET /orders?api_key=sk-live-9f8e7d&day=3": "GET /orders?api_key=…&day=3",
        "Authorization: Bearer abc.def-123456": "Authorization: Bearer …",
        "no total for {'name': 'Jane Doe', 'total': None}": "no total for …",
        "  LINE 10: select cast('Jane Doe' as integer)": "  LINE 10: select cast('…' as integer)",
        "call +31 6 1234 5678 now": "call … now",
        "the answer had no access_token": "the answer had no access_token",
        "{'error': 'not found'}": "{'error': 'not found'}",
    }
    assert {text: without_values(text) for text in kept} == kept
