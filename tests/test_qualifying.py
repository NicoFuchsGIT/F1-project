import pytest

from f1_replay.qualifying import Attempt, Best, classify
from f1_replay.replay import timed_laps
from f1_replay.sources.base import Lap, Message, Result

Q2, Q3 = 2000.0, 4000.0
PHASES = [
    Message(Q2, None, "SESSION STARTED", phase=2),
    Message(Q3, None, "SESSION STARTED", phase=3),
    Message(Q3 - 100, None, "Q3 WILL START AT 20:49"),
]


def run(driver, *laps):
    """Runden als (Nummer, Start, Zeit); mit 0 als Zeit eine Runde aus der Box."""
    rows = [
        Lap(driver, n, start, time or 130.0, (None,) * 3, pit_out=not time)
        for n, start, time in laps
    ]
    return timed_laps(rows)


LAPS = {
    1: run(1, (1, 0, 0), (2, 130, 90.0), (3, 220, 120.0), (4, 2100, 89.5), (5, 4100, 89.0), (6, 4189, 88.0)),
    2: run(2, (1, 0, 0), (2, 130, 90.5), (3, 2100, 89.9), (4, 2189.9, 95.0)),
}


def test_laps_are_sorted_into_phases_and_slow_ones_left_out():
    results = [Result(1, 1, (90.0, 89.5, 88.0)), Result(2, 2, (90.5, 89.9, None))]
    first, second = classify(LAPS, PHASES, results).values()
    assert first.best == (Best(90.0, 2), Best(89.5, 4), Best(88.0, 6))
    assert {n: a.phase for n, a in first.attempts.items()} == {2: 1, 4: 2, 5: 3, 6: 3}
    assert (second.position, second.best[2], second.reached) == (2, None, 2)


def test_lap_faster_than_the_official_best_was_deleted():
    # Die Rennleitung nennt hier keine Zeit, das Ergebnis verrät es trotzdem.
    results = [Result(1, 1, (90.0, 89.5, 89.0))]
    standing = classify({1: LAPS[1]}, PHASES, results)[1]
    assert standing.best[2] == Best(89.0, 5)
    assert standing.attempts[6] == Attempt(phase=3, deleted=True)
    assert not standing.attempts[5].deleted


@pytest.mark.parametrize(("verdict", "best"), [("DELETED", 5), ("WILL BE REINSTATED", 6)])
def test_without_results_the_race_control_decides(verdict, best):
    # Die Rundennummer der Meldung ist absichtlich falsch: Es zählt nur die Zeit.
    deleted = Message(5000, None, "CAR 1 (AAA) TIME 1:28.000 DELETED - TRACK LIMITS LAP 3 20:05:05")
    second = Message(5100, None, f"CAR 1 (AAA) TIME 1:28.000 {verdict}")
    standing = classify(LAPS, [*PHASES, deleted, second], [])[1]
    assert standing.best[2].lap == best
    assert standing.attempts[6].deleted == (best == 5)


def test_order_without_official_positions():
    results = [Result(2, None, (90.5, 89.9, None)), Result(1, None, (90.0, 89.5, 88.0))]
    assert list(classify(LAPS, PHASES, results)) == [1, 2], "weiter gekommen zählt mehr"


def test_official_time_without_a_lap_is_kept():
    standing = classify({1: LAPS[1]}, PHASES, [Result(1, 1, (90.0, 85.0, None))])[1]
    assert standing.best[1] == Best(85.0, None)
