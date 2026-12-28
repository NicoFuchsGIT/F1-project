import json
from dataclasses import replace

import numpy as np
import pytest

from f1_replay import banking
from f1_replay.banking import BANKS, HALF_WIDTH, Bank, bank_angles, felt_forces
from f1_replay.replay import Pick, build_replay, build_track, timed_laps
from f1_replay.vehicle import GRAVITY, MASS

from conftest import PIT_LAP

ANGLE = 15


@pytest.fixture(scope="module")
def banked(race):
    """Die Acht mit einer Überhöhung zwischen 20 und 32 % der Runde."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(banking.BANKS, "Acht", (Bank(1, ANGLE, 0.2, 0.32, 60),))
        yield build_track(race, "1", race.laps("1"))


def replays(race, track, lap=4):
    laps = {n: timed_laps([lap for lap in race.laps("1") if lap.driver == n]) for n in (1, 2)}
    picks = [Pick(race.drivers("1")[n - 1], laps[n], lap) for n in (1, 2)]
    return build_replay(race, "1", track, *picks)


@pytest.fixture(scope="module")
def pair(race, track, banked):
    """Dieselbe Runde auf ebener und auf überhöhter Strecke."""
    return replays(race, track), replays(race, banked)


def test_table_is_plausible():
    for banks in BANKS.values():
        for bank in banks:
            assert 0 < bank.angle < 20
            assert 0 < bank.start < bank.end < 1


def test_only_known_circuits_are_banked(track):
    assert track.bank is None
    assert bank_angles("Monza", track) is None


def test_bank_lies_in_its_section_and_falls_to_the_inside(banked):
    share = np.arange(len(banked.x)) / len(banked.x)
    angles = banked.bank
    inside = (share > 0.2) & (share < 0.32)
    assert np.abs(angles).max() == pytest.approx(ANGLE)
    assert not angles[~inside].any()
    turning = banked.curvature_at(np.arange(len(share)) * banked.step)[inside].mean()
    assert np.sign(angles[inside].mean()) == np.sign(turning)
    assert np.abs(np.diff(angles)).max() < 1, "kein Knick am Übergang"


def test_forces_only_turn_with_the_road():
    g_lat = np.array([-3.0, 0.0, 0.5, 4.0])
    lateral, down = felt_forces(g_lat, np.array([-19.0, 12.0, 0.0, 19.0]))
    assert np.hypot(lateral, down) == pytest.approx(np.hypot(g_lat, 1))
    assert lateral[2] == 0.5 and down[2] == 1
    assert abs(lateral[3]) < 4 and down[3] > 2
    # Links- und Rechtskurve sind spiegelbildlich.
    left, right = felt_forces(3.0, 19.0), felt_forces(-3.0, -19.0)
    assert left == pytest.approx((-right[0], right[1]))


def test_right_speed_needs_no_grip():
    assert felt_forces(np.tan(np.radians(18)), 18)[0] == pytest.approx(0)


def test_banking_presses_the_car_down_and_relieves_the_tyres(pair):
    flat, steep = (replay["ghost"]["cars"][0] for replay in pair)
    assert flat["bank"] is None
    bank = np.array(steep["bank"])
    full = np.abs(bank) > ANGLE - 0.5
    even = bank == 0
    assert full.sum() > 10
    assert (np.abs(steep["gLat"])[full] < np.abs(flat["gLat"])[full]).all()
    for car, forces in ((flat, np.zeros(len(bank))), (steep, bank)):
        # Zurück auf die Waagerechte gerechnet bleibt dieselbe Kurvenfahrt.
        slope = np.radians(forces)
        turning = (np.array(car["gLat"]) + np.sin(slope)) / np.cos(slope)
        assert turning == pytest.approx(np.array(flat["gLat"]), abs=0.1)  # Messwerte zittern
        down = np.cos(slope) + turning * np.sin(slope)
        expected = MASS * GRAVITY * down + np.array(car["downforce"])
        assert np.sum(car["loads"], axis=0) == pytest.approx(expected, abs=0.12)
    assert np.array(steep["loads"])[:, even] == pytest.approx(
        np.array(flat["loads"])[:, even], abs=0.2
    )


def test_pit_lane_is_flat(race, track):
    everywhere = replace(track, bank=np.full(len(track.x), 10.0))
    car = replays(race, everywhere, PIT_LAP)["ghost"]["cars"][1]
    assert car["bank"][5] == 0 and car["gLat"][5] == 0
    assert max(car["bank"]) == 10


def test_terrain_stays_below_both_edges(race, monkeypatch):
    from test_terrain import ground

    monkeypatch.setitem(banking.BANKS, "Acht", (Bank(1, 19, 0.2, 0.32, 45),))
    track = build_track(race, "1", race.laps("1"))
    s = np.arange(len(track.x)) * track.step
    nx, ny = track.normal(s)
    for offset in (-HALF_WIDTH, -3, 0, 3, HALF_WIDTH):
        road = track.z - offset * np.tan(np.radians(track.bank))
        clear = road - ground(track.terrain, track.x + offset * nx, track.y + offset * ny)
        assert clear.min() > 0.05


def test_banked_replay_is_valid_json(pair):
    replay = json.loads(json.dumps(pair[1], allow_nan=False))
    assert len(replay["track"]["bank"]) == len(replay["track"]["x"])
