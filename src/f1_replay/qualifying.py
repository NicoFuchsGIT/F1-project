"""Ordnet ein Qualifying: Abschnitt jeder Runde (Q1 bis Q3), Bestzeiten, gestrichene Zeiten.

Maßgeblich ist das offizielle Ergebnis. Die Meldungen der Rennleitung nennen beim
Streichen oft die falsche Rundennummer, verlässlich ist nur die Zeit. Ist eine Runde
schneller als die offizielle Bestzeit ihres Abschnitts, zählte sie ebenfalls nicht.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from f1_replay.replay import TimedLap, selectable
from f1_replay.sources.base import Message, Result

PHASES = (1, 2, 3)
PUSHING = 1.1  # Anteil der eigenen Bestzeit, bis zu dem eine Runde als schnelle gilt
SAME = 0.0015  # Sekunden; Zeiten sind auf Tausendstel gerundet
JUDGED = re.compile(r"CAR (\d+) \(\w+\) TIME (\d+):(\d+\.\d+) .*?(DELETED|REINSTATED)")


@dataclass(frozen=True)
class Attempt:
    """Eine schnelle Runde."""

    phase: int
    deleted: bool


@dataclass(frozen=True)
class Best:
    time: float
    lap: int | None  # None, wenn die Runde in den Daten fehlt


@dataclass(frozen=True)
class Standing:
    position: int | None  # None ohne Wertung
    best: tuple[Best | None, ...]  # je Abschnitt
    attempts: dict[int, Attempt]  # nach Rundennummer

    @property
    def reached(self) -> int:
        """Letzter Abschnitt mit einer Zeit, 0 ohne jede Zeit."""
        return max((phase for phase, best in zip(PHASES, self.best) if best), default=0)


def classify(
    laps: dict[int, dict[int, TimedLap]], messages: Sequence[Message], results: Sequence[Result]
) -> dict[int, Standing]:
    """Alle Fahrer mit Runden, der Erste zuerst."""
    starts = _phase_starts(messages)
    official = {result.driver: result for result in results}
    judged = _judged(messages)
    standings = {
        driver: _standing(own, starts, official.get(driver), judged.get(driver, {}))
        for driver, own in laps.items()
    }

    def rank(driver: int):
        standing = standings[driver]
        last = standing.best[standing.reached - 1] if standing.reached else None
        # Ohne offizielle Platzierung entscheiden erreichter Abschnitt und Zeit.
        return (
            standing.position or len(laps) + 1,
            -standing.reached,
            last.time if last else float("inf"),
        )

    return {driver: standings[driver] for driver in sorted(standings, key=rank)}


def _phase_starts(messages: Sequence[Message]) -> dict[int, float]:
    """Beginn von Q2 und Q3. Alles davor ist Q1, dessen Start manchmal nicht gemeldet ist."""
    starts: dict[int, float] = {}
    for message in messages:
        if message.phase in PHASES[1:] and "STARTED" in message.text:
            starts[message.phase] = min(message.t, starts.get(message.phase, message.t))
    return starts


def _judged(messages: Sequence[Message]) -> dict[int, dict[float, bool]]:
    """Je Fahrer die Zeiten, über die entschieden wurde: True heißt gestrichen."""
    verdicts: dict[int, dict[float, bool]] = {}
    for message in messages:
        if match := JUDGED.match(message.text):
            car, minutes, seconds, verdict = match.groups()
            time = round(int(minutes) * 60 + float(seconds), 3)
            verdicts.setdefault(int(car), {})[time] = verdict == "DELETED"
    return verdicts


def _standing(
    own: dict[int, TimedLap],
    starts: dict[int, float],
    result: Result | None,
    judged: dict[float, bool],
) -> Standing:
    times: dict[int, dict[int, float]] = {phase: {} for phase in PHASES}
    for number, timed in own.items():
        if timed.lap.duration and selectable(timed) and not timed.lap.pit_out:
            phase = max((p for p, t in starts.items() if t <= timed.start), default=1)
            times[phase][number] = timed.duration

    best: list[Best | None] = []
    attempts: dict[int, Attempt] = {}
    for phase, driven in times.items():
        struck = {n for n, time in driven.items() if judged.get(round(time, 3))}
        if result:
            time = dict(zip(PHASES, result.times)).get(phase)
        else:
            time = min((time for n, time in driven.items() if n not in struck), default=None)
        counted = next((n for n, t in driven.items() if time and abs(t - time) < SAME), None)
        best.append(Best(time, counted) if time else None)
        for number, lap_time in driven.items():
            into_pit = number + 1 in own and own[number + 1].lap.pit_out
            slow = lap_time > min(driven.values()) * PUSHING
            if number == counted:
                attempts[number] = Attempt(phase, deleted=False)
            elif not into_pit and not slow:
                beaten = time is not None and lap_time < time - SAME
                attempts[number] = Attempt(phase, deleted=number in struck or beaten)
    return Standing(result.position if result else None, tuple(best), dict(sorted(attempts.items())))
