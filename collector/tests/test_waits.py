import random
from datetime import UTC, datetime, timedelta

from pipeops import waits


def runs(nights, together=True, seed=1, at_once=False):
    """A report that waits, and a load that ends at another time every night, or all of them at one moment."""
    dice, spans = random.Random(seed), {}

    def add(night, step, start, end, kind="task", parent=None):
        key, began = f"{step}#{night}", datetime(2026, 12, 1 if at_once else night + 1, tzinfo=UTC)
        spans[key] = {
            "key": key, "step": step, "name": step.split("/")[-1], "kind": kind, "status": "ok",
            "parent": parent, "trace": f"{step.split('/')[0]}#{night}", "after": [],
            "start": (began + timedelta(seconds=start)).isoformat(),
            "end": (began + timedelta(seconds=end)).isoformat(),
        }  # fmt: skip
        return key

    for night in range(nights):
        loaded = 900 if at_once else dice.uniform(300, 1500)
        came = loaded if together else dice.uniform(300, 1500)
        load = add(night, "sales", 0, loaded + 9, "pipeline")
        add(night, "sales/load", 5, loaded, parent=load)
        add(night, "sales/tidy up", loaded + 1, loaded + 9, parent=load)
        report = add(night, "report", 0, came + 90, "pipeline")
        asked, noticed = (dice.uniform(5, 50), 4) if at_once else (10, dice.uniform(2, 8))
        wait = add(night, "report/wait", asked, came + noticed, "wait", report)
        add(night, "report/wait/ask", 11, 12, "query", wait)
        spans[f"report/wait/ask#{night}"]["name"] = "select from ops.ready"
        tell = add(night, "sales/load/tell", loaded - 1, loaded, "query", f"sales/load#{night}")
        spans[tell]["name"] = "insert into ops.ready"
    waits.learn(spans)
    return [spans[f"report/wait#{night}"]["after"] for night in range(nights)]


def test_a_wait_is_linked_to_what_ends_just_before_it_every_time():
    found = runs(6)
    assert found == [[{"key": f"sales/load#{n}", "why": "data", "derived": True}] for n in range(6)]


def test_it_says_nothing_after_too_few_runs_or_when_the_two_do_not_move_together():
    assert runs(3) == [[]] * 3
    assert all(runs(6, together=False, seed=seed) == [[]] * 6 for seed in range(20))


def test_runs_that_all_went_on_at_the_same_moment_are_one_observation():
    assert runs(6, at_once=True) == [[]] * 6
