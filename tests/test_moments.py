import pytest

from f1_replay.moments import find_moments
from f1_replay.replay import timed_laps
from f1_replay.sources.base import Corner, Lap, Message, Swap

T0 = 1_700_000_000.0
CODES = {1: "AAA", 2: "BBB", 3: "CCC", 4: "DDD"}


def laps(*durations, delay=0.0, pit_out=(), driver=1):
    """Runden mit den angegebenen Zeiten, drei gleich lange Sektoren."""
    result, start = [], T0 + delay
    for number, duration in enumerate(durations, 1):
        sectors = (duration / 3,) * 3
        result.append(Lap(driver, number, start, duration, sectors, number in pit_out))
        start += duration
    return timed_laps(result)


def moments(swaps=(), messages=(), corners=None, **field):
    own = {int(name[1:]): value for name, value in field.items()}
    return find_moments(swaps, messages, own, corners or {}, CODES)


def noted(t, text, **options):
    return Message(T0 + t, 3, text, **options)


# Auto 2 startet eine Sekunde hinter Auto 1 und kommt in Runde 3 vorbei.
AHEAD = laps(90, 90, 90, 90)
CHASER = laps(90, 90, 88, 90, delay=1)
PASS = Swap(T0 + 180 + 40, 2, 1, 5)


def test_pass_names_winner_position_and_time():
    (found,) = moments([PASS], c1=AHEAD, c2=CHASER)
    assert (found["kind"], found["lap"], found["position"]) == ("pass", 3, 5)
    assert found["codes"] == ["BBB", "AAA"], "wer vorbeikommt, steht vorn"
    assert found["at"] == pytest.approx(40), "Sekunden seit Beginn der Rennsituation"


def test_swaps_through_the_pits_do_not_count():
    into_box = laps(90, 90, 90, 110, pit_out={4})
    assert moments([PASS], c1=into_box, c2=CHASER) == []
    out_of_box = laps(90, 90, 90, 90, pit_out={3})
    assert moments([PASS], c1=out_of_box, c2=CHASER) == []


def test_damaged_cars_and_the_start_do_not_count():
    limping = laps(90, 90, 99, 90)
    others = {"c3": laps(90, 90, 90, 90, delay=20), "c4": laps(90, 90, 90, 90, delay=30)}
    assert moments([PASS], c1=limping, c2=CHASER, **others) == []
    at_the_start = Swap(T0 + 10, 2, 1, 5)
    assert moments([at_the_start], c1=laps(90, 90), c2=laps(88, 90, delay=1)) == []


def test_repeated_swaps_are_one_duel():
    back = Swap(PASS.t + 10, 1, 2, 5)
    again = Swap(PASS.t + 20, 2, 1, 5)
    (won,) = moments([PASS, back, again], c1=AHEAD, c2=CHASER)
    assert (won["kind"], won["codes"], won["at"]) == ("duel", ["BBB", "AAA"], pytest.approx(40))
    (defended,) = moments([PASS, back], c1=AHEAD, c2=laps(90, 90, 90, 90, delay=1))
    assert (defended["kind"], defended["codes"]) == ("duel", ["AAA", "BBB"])


def test_swap_reported_just_after_the_line_belongs_to_the_lap_before():
    late = Swap(T0 + 270 + 4, 2, 1, 5)
    (found,) = moments([late], c1=AHEAD, c2=CHASER)
    assert (found["lap"], found["at"]) == (3, pytest.approx(94))


def test_retired_cars_do_not_break_the_list():
    assert moments([PASS, Swap(T0 + 200, 9, 1, 4)], c1=laps(90, 90), c2=CHASER) == []


COLLISION = "TURN 5 INCIDENT INVOLVING CARS 1 (AAA) AND 2 (BBB) {} - CAUSING A COLLISION"


def test_incident_is_followed_up_to_the_verdict():
    clock = {"incident": T0 + 200}
    messages = [
        noted(260, COLLISION.format("NOTED"), **clock),
        noted(300, "FIA STEWARDS: " + COLLISION.format("UNDER INVESTIGATION"), **clock),
        noted(400, "FIA STEWARDS: 10 SECOND TIME PENALTY FOR CAR 2 (BBB) - CAUSING A COLLISION", **clock),
        noted(600, "FIA STEWARDS: PENALTY SERVED - 10 SECOND TIME PENALTY FOR CAR 2 (BBB)", **clock),
    ]
    (found,) = moments(messages=messages, c1=AHEAD, c2=CHASER)
    assert (found["reason"], found["turn"]) == ("Kollision", 5)
    assert found["outcome"] == "10 s Strafe für BBB"
    assert (found["lap"], found["at"], found["lapFrom"]) == (3, pytest.approx(20), "clock")


def test_two_incidents_of_the_same_cars_stay_apart():
    messages = [
        noted(100, COLLISION.format("NOTED")),
        noted(200, COLLISION.format("NOTED")),
        noted(300, "FIA STEWARDS: " + COLLISION.format("REVIEWED NO FURTHER INVESTIGATION")),
    ]
    found = moments(messages=messages, c1=AHEAD, c2=CHASER)
    assert [m["outcome"] for m in found] == ["keine Strafe", "notiert"]


def test_lap_is_estimated_only_when_it_is_clear():
    corner = {5: Corner(10.0, 20.0, 0.5)}
    # Nur in Runde 2 sind beide dicht beieinander, und dort verliert Auto 1 Zeit.
    first = laps(90, 96, 90, 90, 90)
    second = laps(96, 96, 120, 90, 90, delay=-6)
    message = noted(400, COLLISION.format("NOTED"))
    (found,) = moments(messages=[message], corners=corner, c1=first, c2=second)
    assert (found["lap"], found["lapFrom"], found["place"]) == (2, "estimate", [10.0, 20.0])
    assert found["at"] is not None

    side_by_side = laps(90, 90, 90, 90, 90, delay=0.5)
    (unclear,) = moments(messages=[message], corners=corner, c1=laps(90, 90, 90, 90, 90), c2=side_by_side)
    assert (unclear["at"], unclear["lapFrom"], unclear["lap"]) == (None, "report", 3)


def test_single_car_and_unknown_reasons_are_listed_without_replay():
    messages = [
        noted(100, "FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 1 (AAA) - SPEEDING IN THE PIT LANE"),
        noted(200, "INCIDENT INVOLVING CAR 2 (BBB) NOTED - LOSING A WHEEL"),
        noted(-900, "INCIDENT INVOLVING CAR 2 (BBB) NOTED - PRACTICE START INFRINGEMENT"),
    ]
    speeding, wheel = moments(messages=messages, c1=AHEAD, c2=CHASER)
    assert (speeding["reason"], speeding["outcome"]) == ("Zu schnell in der Boxengasse", "5 s Strafe für AAA")
    assert (wheel["reason"], wheel["at"]) == ("Losing a wheel", None)
