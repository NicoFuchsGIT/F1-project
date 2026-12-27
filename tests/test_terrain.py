from dataclasses import replace

import numpy as np

from f1_replay.replay import build_track
from f1_replay.terrain import build_terrain


def ground(terrain, x, y):
    """Höhe auf den beiden Dreiecken einer Gitterzelle, wie sie der Browser zeichnet."""
    u, v = (x - terrain["x"]) / terrain["cell"], (y - terrain["y"]) / terrain["cell"]
    i, j = np.floor(u).astype(int), np.floor(v).astype(int)
    u, v = u - i, v - j
    rows = np.array(terrain["heights"]).reshape(terrain["rows"], terrain["cols"])
    sw, se, nw, ne = rows[j, i], rows[j, i + 1], rows[j + 1, i], rows[j + 1, i + 1]
    lower = sw + u * (se - sw) + v * (nw - sw)
    upper = ne + (1 - u) * (nw - ne) + (1 - v) * (se - ne)
    return np.where(u + v <= 1, lower, upper)


def test_height_profile_matches_the_true_track(race, track):
    at = np.arange(len(track.x)) * track.step
    truth = race.height(at / track.length * race.length)
    assert np.abs(track.z - (truth - truth.min())).max() < 0.4
    assert track.z.min() == 0


def test_ground_never_covers_the_road(track):
    # Auch an der Kreuzung: Dort liegt ein Weg über dem anderen.
    s = np.arange(0, track.length, 3.0)
    x, y = track.at(s)
    nx, ny = track.normal(s)
    z = np.interp(s, np.arange(len(track.z)) * track.step, track.z)
    for aside in (-6, -3, 0, 3, 6):
        below = z - ground(track.terrain, x + aside * nx, y + aside * ny)
        assert below.min() > 0.05, f"{aside} m neben der Mitte"
    assert np.median(z - ground(track.terrain, x, y)) < 0.7, "schwebt nicht über dem Gelände"


def test_ground_is_flat_without_heights(race):
    class Flat(type(race)):
        def __init__(self):
            self.__dict__ = race.__dict__

        def positions(self, *args):
            return replace(race.positions(*args), z=None)

    track = build_track(Flat(), "1", race.laps("1"))
    assert (track.z == 0).all()
    assert set(track.terrain["heights"]) == {-0.5}


def test_grid_surrounds_the_track(track):
    terrain = track.terrain
    assert len(terrain["heights"]) == terrain["cols"] * terrain["rows"]
    assert terrain["x"] < track.x.min() - 250
    assert terrain["y"] + (terrain["rows"] - 1) * terrain["cell"] > track.y.max() + 250


def test_coarse_steps_are_fine():
    x, y = np.array([0.0, 50, 50, 0]), np.array([0.0, 0, 50, 50])
    assert build_terrain(x, y, np.zeros(4), step=50.0)["cols"] > 60
