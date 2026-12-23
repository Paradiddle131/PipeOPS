"""One message when a problem starts, one when it is over, caught by a receiver on this machine."""

import json
from argparse import Namespace
from datetime import UTC, datetime, timedelta

import pytest
from conftest import Quiet, make_graph

from pipeops import record
from pipeops.tell import MOST, Item, Teller, items, missed

NOW = datetime(2026, 12, 23, 3, tzinfo=UTC)
LATER = timedelta(minutes=2)


@pytest.fixture
def receiver(serve):
    """`got` are the messages, `answers` what it says to the next ones instead of 200."""
    got, answers = [], []

    class Handler(Quiet):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status = answers.pop(0) if answers else 200
            if status == 200:
                got.append(body)
            self.send_response(status)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        do_GET = do_POST

    return Namespace(url=f"{serve(Handler)}/token-123", got=got, answers=answers)


@pytest.fixture
def start(tmp_path, receiver):
    def start(link="https://map.example/"):
        args = Namespace(
            platform="Shop", out=tmp_path / "shop.json", log=tmp_path / "log", days=14, state=tmp_path
        )
        return Teller(receiver.url, "internal", link, args)

    return start


def problem(at="p1", over=None, **more):
    given = {"runs": ["r1"], "tables": ["mart.sales"], "holds": ["Sales dashboard"]} | more
    since = given.pop("since", NOW - timedelta(hours=3))
    return Item(at, "sales ran out of memory", since, over, **given)


def look(teller, at, *found, told=()):
    teller.found = list(found)
    teller.hear(told, at)
    teller.again = 0.0
    teller.send(at)


def test_a_link_survives_a_sign_in_on_the_way(start, receiver):
    teller = start()
    teller.signed = True
    look(teller, NOW, problem())
    look(teller, NOW + LATER, problem())
    assert "https://map.example/?graph=shop&run=r1" in receiver.got[0]["text"]


def test_one_message_at_the_start_and_one_at_the_end_also_after_a_restart(start, receiver, tmp_path):
    teller = start()
    look(teller, NOW, problem())
    assert receiver.got == []  # Its cause may still change.
    look(teller, NOW + LATER, problem())
    look(teller, NOW + 2 * LATER, problem())
    assert [m["text"] for m in receiver.got] == [
        "Shop: sales ran out of memory\nHolds up Sales dashboard\n"
        "https://map.example/#graph=shop&run=r1&table=mart.sales"
    ]
    again = start()
    look(again, NOW + 3 * LATER, problem())
    assert len(receiver.got) == 1
    over = problem(over=NOW + timedelta(minutes=5))
    look(again, NOW + 4 * LATER, over)
    look(start(), NOW + 5 * LATER, over)
    assert [m["text"] for m in receiver.got[1:]] == [
        "Shop: over after 3 h: sales ran out of memory\nhttps://map.example/#graph=shop&run=r1&table=mart.sales"
    ]
    # it comes back another night
    look(again, NOW + timedelta(days=1), problem(runs=["r9"]))
    look(again, NOW + timedelta(days=1) + LATER, problem(runs=["r9"]))
    assert len(receiver.got) == 3
    entries, broken = record.read(tmp_path / "log")
    assert ([e["did"] for e in entries], broken) == (["tell"] * 3, None)


def test_what_is_over_before_anyone_was_told_is_not_worth_a_message(start, receiver):
    teller = start()
    look(teller, NOW, problem())
    look(teller, NOW + LATER, problem(over=NOW))
    look(teller, NOW + 2 * LATER, problem(ended=False))
    look(teller, NOW + 3 * LATER, problem(ended=False))  # Another try may still get through.
    assert receiver.got == []


def test_a_better_explanation_is_not_another_problem(start, receiver):
    teller = start()
    for minutes in (0, 2):
        look(teller, NOW + timedelta(minutes=minutes), problem())
    look(teller, NOW + 2 * LATER, problem("p2"))
    look(teller, NOW + 3 * LATER, problem("p2"))
    assert len(receiver.got) == 1
    look(teller, NOW + 4 * LATER, problem("p2", over=NOW))
    assert len(receiver.got) == 2


def test_out_of_sight_is_over_only_when_what_failed_was_built_since(start, receiver):
    teller = start(link=None)
    failed = problem(failed=["mart.sales", "mart.refunds"])
    for minutes in (0, 2):
        look(teller, NOW + timedelta(minutes=minutes), failed)
    look(teller, NOW + 2 * LATER)
    look(teller, NOW + 3 * LATER, failed)
    teller.built = {"mart.sales": NOW, "mart.refunds": NOW - timedelta(days=1)}
    look(teller, NOW + 4 * LATER)
    assert len(receiver.got) == 1
    teller.built["mart.refunds"] = NOW
    look(teller, NOW + 5 * LATER)
    look(teller, NOW + 6 * LATER)
    assert [m["text"] for m in receiver.got[1:]] == ["Shop: over after 3 h: sales ran out of memory"]


def test_other_readers_start_anew(start, receiver, tmp_path):
    teller = start()
    for minutes in (0, 2):
        look(teller, NOW + timedelta(minutes=minutes), problem())
    args = Namespace(platform="Shop", out=teller.path, log=teller.log, days=14, state=tmp_path)
    assert (len(start().known), Teller(receiver.url, "public", None, args).known) == (1, {})


@pytest.mark.parametrize("refusal", [500, 404, 302])
def test_a_message_that_did_not_arrive_is_sent_again_and_the_address_stays_out_of_sight(
    start, receiver, capsys, refusal
):
    teller = start()
    look(teller, NOW, problem())
    receiver.answers.append(refusal)
    look(teller, NOW + LATER, problem())
    assert (receiver.got, bool(teller.trouble), teller.again > 0) == ([], True, True)
    look(teller, NOW + 2 * LATER, problem())
    assert (len(receiver.got), teller.trouble) == (1, None)
    assert "token-123" not in capsys.readouterr().err + teller.log.read_text()


def test_many_at_once_are_one_message(start, receiver):
    teller = start()
    many = [problem(f"p{n}", runs=[f"r{n}"], tables=[f"t{n}"]) for n in range(MOST + 7)]
    look(teller, NOW, *many)
    look(teller, NOW + LATER, *many)
    [message] = receiver.got
    assert message["text"].startswith("Shop: 12 problems started and 0 are over\n- sales ran")
    assert "and 7 more" in message["text"]
    look(teller, NOW + 2 * LATER, *many)
    assert len(receiver.got) == 1


def test_a_source_that_went_silent_is_told_and_that_it_is_back(start, receiver):
    teller = start(link=None)
    silent = {"name": "Airflow", "heard": (NOW - timedelta(minutes=10)).isoformat()}
    look(teller, NOW, told=[silent | {"problem": "Airflow does not answer"}, silent])
    look(teller, NOW + LATER, told=[silent | {"problem": "Airflow does not answer"}, silent])
    look(teller, NOW + 2 * LATER, told=[silent])
    assert [m["text"] for m in receiver.got] == [
        "Shop: Airflow does not answer",
        "Shop: over after 14 min: Airflow is back",
    ]


def test_a_name_calls_nobody_and_shows_no_data(start, receiver):
    teller = start(link=None)
    loud = problem(holds=["<!channel> @here"])
    loud.text = "ann@example.com was refused access"
    look(teller, NOW, loud)
    look(teller, NOW + LATER, loud)
    text = receiver.got[0]["text"]
    assert not any(part in text for part in ("<", "@here", "ann@example.com"))


def test_what_someone_stopped_is_left_out_and_dashboards_come_first():
    graph = make_graph({"a": {}, "b": {}, "board": {"stage": "output"}}, [])
    said = {
        "text": "a failed", "sure": "likely", "trace": "r", "span": "s", "began": ["a"], "failed": ["a"],
        "held_up": ["b", "gone", "board"], "times": [{"since": NOW.isoformat(), "runs": ["r"]}],
    }  # fmt: skip
    traces = [{"summary": {"id": "r", "status": "failed"}}]
    problems = [{"id": "1", "kind": "stopped", **said}, {"id": "2", "kind": "unknown", **said}]
    [item] = items(problems, traces, graph)
    assert (item.id, item.text, item.holds, item.ended) == ("2", "a failed (probably)", ["board", "b"], True)


def test_a_run_that_never_came_is_one_message_until_its_tables_are_built(start, receiver):
    graph = make_graph({"a": {}, "b": {}, "board": {"stage": "output"}}, [])
    teller = start(link=None)

    def late(due, **more):
        run = {"pipeline": "nightly", "due": due.isoformat(), "since": "2026-12-20T00:00:00+00:00"}
        text = f"nightly was due at {due:%d}"
        return missed(
            [{"node": at, "text": text, "missing": run, **more} for at in ("a", "board")], graph, {"a": NOW}
        )

    look(teller, NOW, *late(NOW, ahead=True))
    look(teller, NOW + LATER, *late(NOW, ahead=True))
    assert receiver.got == []
    for days in range(3):  # A paused one is due anew every day.
        for wait in (LATER, 2 * LATER):
            look(teller, NOW + timedelta(days=days) + wait, *late(NOW + timedelta(days=days)))
    assert [m["text"] for m in receiver.got] == ["Shop: nightly was due at 23\nHolds up board, a"]
    look(teller, NOW + timedelta(days=3))  # It runs, and has built nothing yet.
    assert len(receiver.got) == 1
    teller.built = {"a": NOW + timedelta(days=3)}  # Nothing says when a dashboard was filled.
    look(teller, NOW + timedelta(days=3, minutes=1))
    assert receiver.got[1]["text"] == "Shop: over after 3 days: nightly was due at 25"


def test_over_does_not_say_that_a_dashboard_can_be_used(start):
    ends = {at: {"stage": "output"} for at in ("board", "file", "agent")}
    graph = make_graph({"a": {}} | ends, [])
    for at, status in (("a", "failed"), ("board", "ok"), ("file", "blocked"), ("agent", "ok")):
        graph.nodes[at]["status"] = status
    teller = start(link=None)
    teller.learn(graph, [], {"problems": [], "late": [], "carried": [{"node": "board", "from": "a"}]})
    was = {"since": NOW.isoformat(), "runs": [], "tables": [], "holds": ["agent", "board", "file", "a"]}
    said = teller._end(problem(over=NOW + timedelta(hours=1)), was)
    assert said == "Shop: over after 60 min: sales ran out of memory\nNot right yet: board, file"


def test_a_problem_whose_run_was_deleted_is_not_over(start, receiver):
    teller = start()
    look(teller, NOW, problem(failed=["mart.sales"]))
    look(teller, NOW + LATER, problem(failed=["mart.sales"]))
    before = problem(over=NOW - timedelta(days=1), since=NOW - timedelta(days=2))
    look(teller, NOW + 2 * LATER, before)
    assert len(receiver.got) == 1
    teller.built = {"mart.sales": NOW + 2 * LATER}
    look(teller, NOW + 3 * LATER, before)
    assert receiver.got[1]["text"].startswith("Shop: over after")
