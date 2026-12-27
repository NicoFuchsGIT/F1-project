import json
from dataclasses import replace

import numpy as np
import pytest

from f1_replay.replay import Pick, Track, build_replay, racing_line, synchronised, timed_laps
from f1_replay.sources.base import Lap

from conftest import PIT_LAP


@pytest.fixture(scope="session")
def replay(race, track):
    drivers = {d.number: d for d in race.drivers("1")}

    def build(a, lap_a, b, lap_b):
        picks = [
            Pick(drivers[n], timed_laps([lap for lap in race.laps("1") if lap.driver == n]), k)
            for n, k in ((a, lap_a), (b, lap_b))
        ]
        return build_replay(race, "1", track, *picks)

    return build


def make_lap(number, start, duration, **kwargs):
    return Lap(1, number, start, duration, (None, None, None), **kwargs)


def test_lap_starts_follow_official_lap_times():
    noise = [0.1, -0.1, 0.05, 0.0, -0.05]
    laps = [make_lap(n + 1, 1000 + 90 * n + e, 90.0) for n, e in enumerate(noise)]
    starts = [lap.start for lap in timed_laps(laps).values()]
    assert starts == pytest.approx([1000, 1090, 1180, 1270, 1360])


def test_missing_lap_time_comes_from_next_start():
    laps = timed_laps([make_lap(1, 1000, None), make_lap(2, 1095, 90.0)])
    assert laps[1].duration == pytest.approx(95)


def test_unfinished_last_lap_is_dropped():
    assert list(timed_laps([make_lap(1, 1000, 90.0), make_lap(2, 1090, None)])) == [1]


def test_interruption_does_not_shift_laps_before_it():
    # Nach einer Roten Flagge passt die Summe der Rundenzeiten nicht mehr zur Uhr.
    laps = [make_lap(1, 1000, 90.0), make_lap(2, 1090, 90.0), make_lap(3, 4000, 90.0)]
    timed = timed_laps(laps)
    assert [timed[n].start for n in (1, 2, 3)] == pytest.approx([1000, 1090, 4000])


def test_contradicting_sector_times_are_ignored():
    good = Lap(1, 1, 1000, 90.0, (30.0, 40.0, 20.0))
    bad = Lap(1, 2, 1090, 90.0, (30.0, 39.5, 20.0))
    timed = timed_laps([good, bad])
    assert timed[1].splits == pytest.approx((1030, 1070))
    assert timed[2].splits is None


def test_track_matches_true_line(race, track):
    assert track.length == pytest.approx(race.length, rel=0.003)
    assert track.sectors == pytest.approx((0.3 * race.length, 0.7 * race.length), abs=12)
    arc, x, y = race._line
    distance = np.hypot(track.x[:, None] - x[::4], track.y[:, None] - y[::4]).min(axis=1)
    assert distance.max() < 1.5
    heading = np.unwrap(np.arctan2(np.diff(track.y), np.diff(track.x)))
    assert np.abs(np.diff(heading)).max() < np.radians(15), "Knick in der Linie"


def test_gain_is_exact_at_the_line_and_close_in_between(race, replay):
    result = replay(1, 4, 2, 4)
    gain = np.array(result["charts"]["gain"])
    official = result["cars"][1]["lapTime"] - result["cars"][0]["lapTime"]
    assert gain[0] == pytest.approx(0, abs=0.002)
    assert gain[-1] == pytest.approx(official, abs=0.002)
    share = np.array(result["charts"]["distance"]) / result["track"]["length"]
    assert np.abs(gain - race.true_gain(4, share * race.length)).max() < 0.1


def test_ghost_starts_level_and_ends_with_lap_time_difference(replay):
    result = replay(1, 4, 2, 4)
    ghost = result["ghost"]
    official = result["cars"][1]["lapTime"] - result["cars"][0]["lapTime"]
    assert ghost["gap"][0] == pytest.approx(0, abs=0.01)
    assert ghost["gap"][-1] == pytest.approx(official, abs=0.005)
    assert ghost["duration"] == pytest.approx(max(c["lapTime"] for c in result["cars"]))


def test_race_mode_shows_real_gap(race, replay):
    result = replay(1, 4, 2, 4)
    # Auto 1 überquert die Linie. Wann war es dort, wo Auto 2 gerade ist?
    (s1, t1, _), (s2, t2, _) = race.truth.values()
    now = np.interp(3 * race.length, s1, t1)
    gap = now - np.interp(np.interp(now, t2, s2), s1, t1)
    assert result["race"]["gap"][0] == pytest.approx(gap, abs=0.1)
    assert result["race"]["cars"][1]["progress"][0] < 0, "Auto 2 ist noch vor der Linie"


def test_gap_changes_sign_when_cars_are_swapped(replay):
    a, b = replay(1, 4, 2, 4), replay(2, 4, 1, 4)
    assert a["race"]["gap"][300] == pytest.approx(-b["race"]["gap"][300], abs=0.08)


def test_motion_is_smooth_and_never_backwards(replay):
    result = replay(1, 4, 2, 4)
    for car in result["ghost"]["cars"]:
        assert np.diff(car["progress"]).min() >= 0
        # Das letzte Bild ist kürzer als die übrigen.
        drawn = np.hypot(np.diff(car["x"]), np.diff(car["y"]))[:-1] / 0.1 * 3.6
        measured = np.array(car["speed"])[1:-1]
        assert np.abs(drawn - measured).max() < 30


def test_pit_lane_is_drawn_beside_the_track(track, replay):
    car = replay(1, PIT_LAP, 2, PIT_LAP)["ghost"]["cars"][1]

    def aside(i):
        return np.hypot(track.x - car["x"][i], track.y - car["y"][i]).min()

    assert aside(5) == pytest.approx(15, abs=1.5)
    assert aside(300) < 1.5


def test_different_laps_have_no_race_mode(replay):
    result = replay(1, 3, 1, 5)
    assert result["race"] is None
    assert result["charts"]["gain"][-1] == pytest.approx(
        result["cars"][1]["lapTime"] - result["cars"][0]["lapTime"], abs=0.002
    )


def test_segments_cover_the_lap_and_name_the_faster_car(replay):
    result = replay(1, 4, 2, 4)
    segments = result["segments"]
    assert segments[0]["from"] == 0
    assert segments[-1]["to"] == pytest.approx(result["track"]["length"], abs=0.1)
    for k in (0, 1):
        total = sum(s["times"][k] for s in segments)
        assert total == pytest.approx(result["cars"][k]["lapTime"], abs=0.02)
    for s in segments:
        a, b = s["times"]
        if abs(a - b) > 0.012:
            assert s["faster"] == (0 if a < b else 1)


def closed_track(x, y):
    """Gleichmäßig abgetastete Strecke aus einer fein aufgelösten geschlossenen Kurve."""
    arc = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    n = int(arc[-1] / 2)
    s = np.arange(n) * arc[-1] / n
    return Track(np.interp(s, arc, x), np.interp(s, arc, y), arc[-1] / n)


@pytest.mark.parametrize("direction", [1, -1])
def test_curvature_of_a_circle(direction):
    angle = direction * np.linspace(0, 2 * np.pi, 5001)
    _, curvature = racing_line(closed_track(200 * np.cos(angle), 200 * np.sin(angle)))
    # Links herum positiv; die Fahrlinie darf bis zu 4,5 m weiter außen liegen.
    assert np.abs(curvature * direction * 200 - 1).max() < 0.04


def test_racing_line_straightens_a_chicane():
    angle = np.linspace(0, 2 * np.pi, 20001)
    radius = 400 + 8 * np.exp(-(((angle - np.pi) / 0.06) ** 2))
    offset, curvature = racing_line(closed_track(radius * np.cos(angle), radius * np.sin(angle)))
    assert 2 < np.abs(offset).max() <= 4.5, "nutzt die Breite, bleibt aber auf der Strecke"
    x, y = radius * np.cos(angle), radius * np.sin(angle)
    heading = np.unwrap(np.arctan2(np.diff(y), np.diff(x)))
    middle = np.abs(np.diff(heading) / np.hypot(np.diff(x), np.diff(y))[1:]).max()
    assert np.abs(curvature).max() < 0.5 * middle


def test_braking_and_acceleration_match_the_true_drive(race, replay):
    result = replay(1, 4, 2, 4)
    for k, number in enumerate((1, 2)):
        car = result["ghost"]["cars"][k]
        s, _, speed = race.truth[number]
        truth = speed * np.gradient(speed, s) / 9.81  # dv/dt = v * dv/ds
        at = 3 * race.length + np.array(car["progress"]) / result["track"]["length"] * race.length
        assert np.abs(np.array(car["gLong"]) - np.interp(at, s, truth)).max() < 0.15
        peaks = result["cars"][k]["peakG"]
        assert peaks["brake"] == pytest.approx(-truth.min(), abs=0.15)
        assert peaks["accelerate"] == pytest.approx(truth.max(), abs=0.15)


def test_cornering_force_follows_speed_and_radius(track, replay):
    car = replay(1, 4, 2, 4)["ghost"]["cars"][0]
    expected = (np.array(car["speed"]) / 3.6) ** 2 * track.curvature_at(np.array(car["progress"])) / 9.81
    assert np.abs(np.array(car["gLat"]) - expected).max() < 0.25


def test_no_cornering_force_in_the_pit_lane(replay):
    car = replay(1, PIT_LAP, 2, PIT_LAP)["ghost"]["cars"][1]
    assert car["gLat"][5] == 0


def test_lead_in_continues_the_lap_before(race, track, replay):
    laps = {n: timed_laps([lap for lap in race.laps("1") if lap.driver == n]) for n in (1, 2)}
    drivers = race.drivers("1")

    def scene(lap, **options):
        picks = [Pick(drivers[n - 1], laps[n], lap) for n in (1, 2)]
        return build_replay(race, "1", track, *picks, **options)["race"]

    plain, early = scene(4), scene(4, lead=8)
    assert (plain["start"], early["start"]) == (0, -8)
    assert len(early["gap"]) == len(plain["gap"]) + 80
    assert early["duration"] == plain["duration"]
    before = early["cars"][0]["progress"]
    assert before[0] < -200 and before[80] == pytest.approx(0, abs=3)
    assert np.all(np.diff(before) > 0)
    assert early["gap"][:80] == pytest.approx([plain["gap"][0]] * 80, abs=0.3)
    assert scene(1, lead=8)["start"] == 0, "vor Runde 1 stehen alle in der Startaufstellung"


@pytest.mark.parametrize("error", [-0.25, 0.0, 0.25])
def test_single_lap_is_set_to_the_clock_of_the_measurements(race, track, error):
    lap = next(lap for lap in race.laps("1") if (lap.driver, lap.number) == (1, 4))
    s, t, _ = race.truth[1]
    true_start = float(np.interp(3 * race.length, s, t))
    timed = timed_laps([replace(lap, start=true_start + error)])
    pos = race.positions("1", 1, true_start - 3, timed[4].end + 3)
    car = race.car_data("1", 1, true_start - 3, timed[4].end + 3)
    assert synchronised(track, pos, car, timed, 4).start == pytest.approx(true_start, abs=0.06)


def test_track_carries_everything_the_3d_view_needs(replay):
    track = replay(1, 4, 2, 4)["track"]
    assert len(track["z"]) == len(track["line"]) == len(track["x"])
    assert max(map(abs, track["line"])) <= 4.5
    assert min(track["z"]) == 0


def test_result_is_valid_json(replay):
    json.dumps(replay(1, 1, 2, 1), allow_nan=False)
