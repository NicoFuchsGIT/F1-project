from __future__ import annotations

import numpy as np
import pytest

from f1_replay.replay import build_track
from f1_replay.sources.base import (
    CarData,
    Corner,
    Driver,
    Lap,
    Message,
    Positions,
    Session,
    SourceError,
    Swap,
)

T0 = 1_700_000_000.0
PIT_LAP = 6


class SyntheticRace:
    """Zwei Autos auf einer Acht mit exakt bekannter Fahrt.

    Die Strecke kreuzt sich selbst, wie in Suzuka. Die Messwerte bekommen dieselben
    Schwächen wie die echten: 4 Hz, zitternde Zeitstempel, ungenaue Rundenstarts.
    """

    LAPS = 8

    def __init__(self):
        rng = np.random.default_rng(7)
        u = np.linspace(0, 2 * np.pi, 40001)
        x, y = 900 * np.sin(u + 0.4), 500 * np.sin(2 * (u + 0.4)) + 150 * np.cos(u + 0.4)
        arc = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
        self.length = arc[-1]
        self._line = (arc, x, y)
        # Höhe über dem Meer. An der Kreuzung liegen beide Wege verschieden hoch.
        self.height = lambda s: 100 + 15 * np.sin(2 * np.pi * s / self.length + 1)
        self.truth = {}
        self._laps = []
        for number, pace, delay in ((1, 1.0, 0.0), (2, 0.99, 1.5)):
            s = np.arange(-600, self.length * (self.LAPS + 0.3), 1.0)
            # Schnelle und langsame Stellen, für Auto 2 leicht versetzt.
            speed = pace * (55 + 22 * np.sin(2 * np.pi * 5 * s / self.length + 0.15 * number))
            t = np.concatenate([[0], np.cumsum(2 / (speed[1:] + speed[:-1]))])
            t += T0 + delay - np.interp(0, s, t)
            self.truth[number] = (s, t, speed)
            at = lambda d: float(np.interp(d, s, t))  # noqa: E731
            for n in range(1, self.LAPS + 1):
                base = (n - 1) * self.length
                marks = [at(base + f * self.length) for f in (0, 0.3, 0.7, 1)]
                self._laps.append(
                    Lap(
                        driver=number,
                        number=n,
                        start=marks[0] + rng.uniform(-0.1, 0.1),
                        duration=round(marks[3] - marks[0], 3),
                        sectors=tuple(round(b - a, 3) for a, b in zip(marks, marks[1:])),
                        pit_out=number == 2 and n == PIT_LAP,
                        compound="HARD",
                        tyre_age=n,
                    )
                )
        self._rng = rng

    def true_gain(self, lap: int, distance: np.ndarray) -> np.ndarray:
        rows = []
        for s, t, _ in self.truth.values():
            base = (lap - 1) * self.length
            rows.append(np.interp(base + distance, s, t) - np.interp(base, s, t))
        return rows[1] - rows[0]

    def seasons(self):
        return [2024]

    def sessions(self, year):
        return [Session("1", year, "Testrennen", "Acht", "2024-01-01T12:00:00+00:00")]

    def session(self, session_id):
        return self.sessions(2024)[0]

    def results(self, session_id):
        return []

    def drivers(self, session_id):
        return [
            Driver(1, "AAA", "Anna Alt", "Team A", "#ff0000"),
            Driver(2, "BBB", "Bea Blau", "Team B", "#0000ff"),
            Driver(3, "CCC", "Chris Curz", "Team C", "#00ff00"),
        ]

    def laps(self, session_id):
        return list(self._laps)

    def swaps(self, session_id):
        return [Swap(T0 + 300, 2, 1, 1)]

    def messages(self, session_id):
        text = "TURN 2 INCIDENT INVOLVING CARS 1 (AAA) AND 2 (BBB) NOTED - CAUSING A COLLISION"
        return [Message(T0 + 400, 5, text, incident=T0 + 200)]

    def corners(self, session_id):
        return {2: Corner(100.0, 200.0, 0.2)}

    def _times(self, driver, start, end):
        _, t, _ = self.truth[driver]
        grid = np.arange(max(start, t[0]), min(end, t[-1]), 0.25)
        if len(grid) < 10:
            raise SourceError("keine Daten")
        return grid

    def positions(self, session_id, driver, start, end):
        t = self._times(driver, start, end)
        s, st, _ = self.truth[driver]
        progress = np.interp(t, st, s)
        arc, x, y = self._line
        where = np.mod(progress, self.length)
        px, py = np.interp(where, arc, x), np.interp(where, arc, y)
        # Auto 2 fährt zu Beginn der Boxenrunde 15 m neben der Strecke.
        into = progress - (PIT_LAP - 1) * self.length
        aside = 15.0 * ((driver == 2) & (into > -200) & (into < 200))
        ahead = np.mod(where + 1, self.length)
        dx, dy = np.interp(ahead, arc, x) - px, np.interp(ahead, arc, y) - py
        norm = np.hypot(dx, dy)
        jitter = self._rng.uniform(-0.08, 0.08, len(t))
        z = np.round(self.height(where), 1)
        return Positions(t + jitter, px - dy / norm * aside, py + dx / norm * aside, z)

    def car_data(self, session_id, driver, start, end):
        t = self._times(driver, start, end)
        s, st, speed = self.truth[driver]
        v = np.interp(t, st, speed) * 3.6
        return CarData(t, v, np.full(len(t), 80.0), np.where(v < 150, 100.0, 0.0), np.full(len(t), 5.0))


@pytest.fixture(scope="session")
def race():
    return SyntheticRace()


@pytest.fixture(scope="session")
def track(race):
    return build_track(race, "1", race.laps("1"))
