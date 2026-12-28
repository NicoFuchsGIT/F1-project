import numpy as np
import pytest

from f1_replay.vehicle import GRAVITY, MASS, describe, downforce, lean, wheel_loads

FL, FR, RL, RR = range(4)


def loads(speed=60.0, g_long=0.0, g_lat=0.0, drs=0.0):
    return wheel_loads(np.array([speed]), np.array([g_long]), np.array([g_lat]), np.array([drs]))[:, 0]


def test_wheels_carry_weight_and_downforce():
    for state in ({}, {"g_long": -3.0}, {"g_lat": 3.0}, {"g_long": -2.0, "g_lat": -2.0}):
        assert loads(**state).sum() == pytest.approx(MASS * GRAVITY + downforce(60.0).sum())


def test_downforce_grows_with_the_square_of_speed():
    assert downforce(80.0) == pytest.approx(4 * downforce(40.0))


def test_open_drs_only_relieves_the_rear():
    closed, opened = loads(), loads(drs=1.0)
    assert opened[[FL, FR]] == pytest.approx(closed[[FL, FR]])
    assert (opened[[RL, RR]] < closed[[RL, RR]]).all()


def test_braking_loads_the_front_and_acceleration_the_rear():
    still, braking, launching = loads(), loads(g_long=-3), loads(g_long=1.5)
    assert braking[FL] > still[FL] and braking[RL] < still[RL]
    assert launching[FL] < still[FL] and launching[RL] > still[RL]


def test_left_turn_loads_the_right_side():
    left, right = loads(g_lat=3), loads(g_lat=-3)
    assert left[FR] > left[FL] and left[RR] > left[RL]
    assert left[[FL, FR, RL, RR]] == pytest.approx(right[[FR, FL, RR, RL]])


def test_inner_wheel_never_pulls_on_the_road():
    assert loads(speed=20, g_lat=5).min() == 0


def test_travel_stays_in_a_realistic_range():
    info = describe()
    travel = (loads(speed=90, g_lat=0) - info["restLoads"]) / info["stiffness"]
    assert 10 < travel.max() < 40  # Millimeter bei gut 320 km/h


def test_body_leans_to_the_outside_of_the_turn():
    left, right, straight = (lean(loads(g_lat=g)) for g in (4, -4, 0))
    assert 0.5 < left < 1.5
    assert right == pytest.approx(-left)
    assert [straight, lean(loads(g_long=-4))] == pytest.approx([0, 0])


def test_extra_weight_from_banking_reaches_every_wheel():
    plain = loads(speed=40)
    pressed = wheel_loads(np.array([40.0]), np.zeros(1), np.zeros(1), 0.0, np.array([2.0]))[:, 0]
    assert (pressed > plain).all()
    assert pressed.sum() - plain.sum() == pytest.approx(MASS * GRAVITY)
