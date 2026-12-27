"""Sucht die Rennmomente: Überholmanöver auf der Strecke, Vorfälle und Strafen.

**Manöver.** Die Zeitnahme meldet jeden Platztausch, meist entsteht er in der Box.
Als Manöver zählt er nur, wenn beide Autos auf der Strecke waren und die offiziellen
Rundenzeiten ihn bestätigen. Tauschen zwei Autos in einer Runde mehrmals, ist es ein
Duell.

**Vorfälle.** Die Rennleitung meldet sie erst Minuten später. Seit Mitte 2026 steht die
Uhrzeit dabei. Davor wird die Runde geschätzt: aus dem Abstand der beiden Autos an der
gemeldeten Kurve, aus Zeitverlust, Platztausch und üblichem Verzug. Geprüft an 28
Vorfällen mit bekannter Uhrzeit: In 20 Fällen lag eine Runde klar vorn, 16-mal die
richtige. Ohne klaren Vorsprung bleibt der Vorfall ohne Replay.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median

from f1_replay.replay import TimedLap, selectable
from f1_replay.sources.base import Corner, Message, Swap

LapsByDriver = dict[int, dict[int, TimedLap]]

START_CHAOS = 25.0  # Sekunden nach dem Start, in denen Platzwechsel nicht zählen
SLOW = 5.0  # Sekunden über dem Mittel des Feldes: Das Auto hat ein Problem, kein Duell
LINE_ZONE = 10.0  # Sekunden um die Ziellinie, in denen die gemeldete Runde falsch sein kann

DELAY = (40.0, 800.0)  # Sekunden zwischen Vorfall und Meldung, kürzeste und längste
USUAL_DELAY = 225.0
CLEAR_LEAD = 1.0  # Punkte, die die beste Runde vor der zweitbesten liegen muss

INCIDENT = re.compile(
    r"(?:TURN (?P<turn>\d+) )?INCIDENT INVOLVING CARS? (?P<cars>.+?) "
    r"(?P<status>NOTED|UNDER INVESTIGATION|REVIEWED|NO FURTHER ACTION|WILL BE INVESTIGATED)\b"
    r"(?P<rest>.*)"
)
PENALTY = re.compile(
    r"STEWARDS: (?P<kind>\d+ SECOND TIME PENALTY|DRIVE THROUGH PENALTY|\S+ SECOND STOP.*?PENALTY"
    r"|WARNING|REPRIMAND.*?) FOR CAR (?P<cars>\d+ \(\w+\))(?P<rest>.*)"
)
CAR = re.compile(r"(\d+) \((\w+)\)")
STATUS = {
    "NOTED": "notiert",
    "UNDER INVESTIGATION": "wird untersucht",
    "REVIEWED": "keine Strafe",
    "NO FURTHER ACTION": "keine Strafe",
    "WILL BE INVESTIGATED": "nach dem Rennen untersucht",
}
# Der erste passende Eintrag gilt.
REASONS = (
    ("CAUSING A COLLISION", "Kollision"),
    ("LEAVING THE TRACK AND GAINING", "Vorteil neben der Strecke"),
    ("FORCING ANOTHER", "Abgedrängt"),
    ("MOVING UNDER BRAKING", "Spurwechsel beim Bremsen"),
    ("SPEEDING IN THE PIT LANE", "Zu schnell in der Boxengasse"),
    ("UNSAFE RELEASE", "Unsicher aus der Box geschickt"),
    ("UNSAFE REJOIN", "Unsicher auf die Strecke zurück"),
    ("OUT OF POSITION", "Falsch in der Startbox"),
    ("INCORRECT STARTING LOCATION", "Falsch in der Startbox"),
    ("FALSE START", "Frühstart"),
    ("JUMP START", "Frühstart"),
    ("MOVING BEFORE SIGNAL", "Frühstart"),
    ("STARTING PROCEDURE", "Fehler beim Startablauf"),
    ("SAFETY CAR INFRINGEMENT", "Verstoß hinter dem Safety Car"),
    ("ENTERING PIT LANE UNDER", "In die Box trotz Safety Car"),
    ("TRACK LIMIT", "Strecke zu oft verlassen"),
    ("YELLOW FLAG", "Gelbe Flagge missachtet"),
    ("RED FLAG", "Rote Flagge missachtet"),
    ("BLUE FLAG", "Blaue Flagge missachtet"),
    ("PIT STOP INFRINGEMENT", "Fehler beim Boxenstopp"),
    ("PENALTY INCORRECTLY", "Strafe falsch angetreten"),
    ("FAILING TO SERVE", "Strafe falsch angetreten"),
    ("DRIVING ERRATICALLY", "Unberechenbar gefahren"),
    ("WEAVING", "Zickzack auf der Geraden"),
    ("MAXIMUM DELTA TIME", "Vorgegebene Zeit nicht eingehalten"),
    ("PIT EXIT", "Linie an der Boxenausfahrt überfahren"),
    ("RACE DIRECTORS INSTRUCTIONS", "Anweisung der Rennleitung missachtet"),
)


def find_moments(
    swaps: Sequence[Swap],
    messages: Sequence[Message],
    laps: LapsByDriver,
    corners: dict[int, Corner],
    codes: dict[int, str],
) -> list[dict]:
    """Alle Momente eines Rennens in der Reihenfolge, in der sie passiert sind."""
    moments = _manoeuvres(swaps, laps) + _incidents(messages, swaps, laps, corners)
    moments.sort(key=lambda moment: (moment["lap"], moment.pop("t")))
    for moment in moments:
        moment["codes"] = [codes.get(car, str(car)) for car in moment["cars"]]
    return moments


# -- Manöver ---------------------------------------------------------------------------


def _manoeuvres(swaps: Sequence[Swap], laps: LapsByDriver) -> list[dict]:
    starts = [own[1].start for own in laps.values() if 1 in own]
    calm = min(starts) + START_CHAOS if starts else -math.inf
    pace = _field_pace(laps)
    groups: dict[tuple[int, frozenset[int]], list[Swap]] = {}
    for swap in swaps:
        lap = _shared_lap(swap, laps)
        if lap is not None and swap.t >= calm:
            groups.setdefault((lap, frozenset((swap.driver, swap.other))), []).append(swap)

    found = []
    for (lap, pair), group in groups.items():
        a, b = pair
        winner, loser = (a, b) if laps[a][lap].end < laps[b][lap].end else (b, a)
        gained = [swap for swap in group if swap.driver == winner]
        if not gained or any(_in_pits(laps[car], lap) for car in pair):
            continue
        from_behind = lap == 1 or laps[winner][lap].start > laps[loser][lap].start
        if not from_behind and len(group) == 1:
            continue  # lag schon zu Beginn der Runde vorn
        if from_behind and laps[loser][lap].duration > pace[lap] + SLOW:
            continue
        found.append(
            {
                "kind": "pass" if len(group) == 1 else "duel",
                "lap": lap,
                "cars": [winner, loser],
                "position": gained[-1].position,
                "at": round(group[0].t - _race_start(laps, pair, lap), 1),
                "t": group[0].t,
            }
        )
    return found


def _shared_lap(swap: Swap, laps: LapsByDriver) -> int | None:
    """Die Runde des Tauschs. Nahe der Ziellinie entscheidet, wo sich die Folge ändert."""
    own, other = laps.get(swap.driver, {}), laps.get(swap.other, {})
    at = [_lap_at(own, swap.t), _lap_at(other, swap.t)]
    if None in at or abs(at[0] - at[1]) > 1:
        return None  # ausgeschieden oder überrundet
    lap = min(at)
    if not _drivable(laps, (swap.driver, swap.other), lap):
        return None
    ahead_before = own[lap].start < other[lap].start
    ahead_after = own[lap].end < other[lap].end
    if ahead_before and swap.t - own[lap].start < LINE_ZONE:
        neighbour = lap - 1
    elif not ahead_after and own[lap].end - swap.t < LINE_ZONE:
        neighbour = lap + 1
    else:
        return lap
    if not _drivable(laps, (swap.driver, swap.other), neighbour):
        return lap
    changed = (
        own[neighbour].start > other[neighbour].start and own[neighbour].end < other[neighbour].end
    )
    return neighbour if changed else lap


def _field_pace(laps: LapsByDriver) -> dict[int, float]:
    times: dict[int, list[float]] = {}
    for own in laps.values():
        for number, timed in own.items():
            times.setdefault(number, []).append(timed.duration)
    return {number: median(values) for number, values in times.items()}


def _lap_at(own: dict[int, TimedLap], t: float) -> int | None:
    return next((n for n, timed in own.items() if timed.start <= t < timed.end), None)


def _drivable(laps: LapsByDriver, cars, lap: int) -> bool:
    """Lässt sich diese Runde für beide als Rennsituation zeigen?"""
    return all(lap in laps.get(car, {}) and selectable(laps[car][lap]) for car in cars)


def _in_pits(own: dict[int, TimedLap], lap: int) -> bool:
    return any(n in own and own[n].lap.pit_out for n in (lap, lap + 1))


def _race_start(laps: LapsByDriver, cars, lap: int) -> float:
    """Der Nullpunkt der Rennsituation, siehe ``build_replay``."""
    return min(laps[car][lap].start for car in cars)


# -- Vorfälle --------------------------------------------------------------------------


@dataclass
class Incident:
    t: float  # erste Meldung
    lap: int | None
    cars: list[tuple[int, str]]
    turn: int | None
    reason: str
    clock: float | None
    outcome: str
    settled: bool = False
    penalties: list[str] = field(default_factory=list)


def _incidents(messages, swaps, laps: LapsByDriver, corners) -> list[dict]:
    starts = [own[1].start for own in laps.values() if 1 in own]
    begin = min(starts) if starts else -math.inf
    found = []
    for incident in _read_messages(messages):
        if (incident.clock or incident.t) < begin:
            continue  # Probestarts auf dem Weg in die Startaufstellung
        cars = [number for number, _ in incident.cars]
        lap, at, source = None, None, "report"
        if incident.clock is not None:
            lap = next((n for c in cars if (n := _lap_at(laps.get(c, {}), incident.clock))), None)
            source = "clock" if lap is not None else source
            if len(cars) == 2 and lap is not None and _drivable(laps, cars, lap):
                at = round(incident.clock - _race_start(laps, cars, lap), 1)
        elif len(cars) == 2 and incident.turn in corners:
            corner = corners[incident.turn]
            lap = _likely_lap(incident, swaps, laps, corner.share)
            if lap is not None:
                source = "estimate"
                start = laps[cars[0]][lap]
                at = round(
                    start.start + corner.share * start.duration - _race_start(laps, cars, lap), 1
                )
        found.append(
            {
                "kind": "incident",
                "lap": lap or incident.lap or 1,
                "cars": cars,
                "at": at,
                "t": incident.clock or incident.t,
                # Uhrzeit bekannt, Runde geschätzt oder nur die Runde der Meldung
                "lapFrom": source,
                "turn": incident.turn,
                # Ohne Uhrzeit springt das Replay zu dieser Stelle.
                "place": [round(corner.x, 1), round(corner.y, 1)] if source == "estimate" else None,
                "reason": _reason(incident.reason),
                "outcome": ", ".join(incident.penalties) or incident.outcome,
            }
        )
    return found


def _read_messages(messages: Sequence[Message]) -> list[Incident]:
    """Fasst die Meldungen vom ersten Vermerk bis zum Urteil je Vorfall zusammen."""
    incidents: list[Incident] = []
    for message in messages:
        if match := INCIDENT.search(message.text):
            cars = _cars(match["cars"])
            turn = int(match["turn"]) if match["turn"] else None
            known = _same_incident(incidents, message, match, cars, turn)
            if known is None:
                known = Incident(
                    message.t, message.lap, cars, turn, match["rest"], message.incident, ""
                )
                incidents.append(known)
            known.cars = max(known.cars, cars, key=len)
            known.outcome = STATUS[match["status"]]
            known.settled = known.outcome == STATUS["REVIEWED"]
        elif match := PENALTY.search(message.text):
            cars = _cars(match["cars"])
            known = _punished_incident(incidents, message, match["rest"], cars[0])
            if known is None:
                known = Incident(
                    message.t, message.lap, cars, None, match["rest"], message.incident, ""
                )
                incidents.append(known)
            known.settled = True
            known.penalties.append(f"{_penalty(match['kind'])} für {cars[0][1]}")
    return incidents


def _same_incident(incidents, message, match, cars, turn) -> Incident | None:
    for known in incidents:
        if message.incident is not None and known.clock is not None:
            if message.incident == known.clock and set(cars) & set(known.cars):
                return known
        # Ein neuer Vermerk ist ein neuer Vorfall, auch bei denselben Autos.
        elif match["status"] != "NOTED" and not known.settled:
            if set(cars) == set(known.cars) and turn == known.turn:
                return known
    return None


def _punished_incident(incidents, message, reason: str, car) -> Incident | None:
    involved = [known for known in reversed(incidents) if car in known.cars]
    if message.incident is not None:
        return next((known for known in involved if known.clock == message.incident), None)
    pending = [known for known in involved if not known.settled]
    same = [known for known in pending if _reason(known.reason) == _reason(reason)]
    # Manchmal lautet das Urteil anders als der Vermerk, etwa Abdrängen statt Kollision.
    examined = [known for known in pending if known.outcome == STATUS["UNDER INVESTIGATION"]]
    return next(iter(same + examined), None)


def _cars(text: str) -> list[tuple[int, str]]:
    return [(int(number), code) for number, code in CAR.findall(text)]


def _reason(text: str) -> str:
    for english, german in REASONS:
        if english in text:
            return german
    # Unbekannte Gründe im Original zeigen, ohne Uhrzeit und Trennstriche.
    rest = re.sub(r"\(\d\d:.*?\)|NO FURTHER (INVESTIGATION|ACTION)|AFTER THE RACE", "", text)
    return rest.strip(" -–.").capitalize() or "Zwischenfall"


def _penalty(kind: str) -> str:
    if number := re.match(r"(\d+) SECOND TIME", kind):
        return f"{number[1]} s Strafe"
    if kind.startswith("DRIVE"):
        return "Durchfahrtsstrafe"
    return "Verwarnung" if kind.startswith(("WARNING", "REPRIMAND")) else "Stop-and-go-Strafe"


def _likely_lap(incident: Incident, swaps, laps: LapsByDriver, share: float) -> int | None:
    """Schätzt, in welcher Runde es passiert ist. ``None``, wenn es nicht eindeutig ist."""
    a, b = (number for number, _ in incident.cars)
    pair = {a, b}
    mutual = [swap.t for swap in swaps if {swap.driver, swap.other} == pair]
    scores = []
    for lap in laps.get(a, {}):
        if not _drivable(laps, pair, lap):
            continue
        times = [_marks(laps[car][lap]) for car in (a, b)]
        there = min(t[0] + share * (t[3] - t[0]) for t in times)
        delay = incident.t - there
        if not DELAY[0] < delay < DELAY[1]:
            continue
        gap = abs(_between([ta - tb for ta, tb in zip(*times)], share))
        lost = max(_time_lost(laps[car], lap, share) for car in (a, b))
        swapped = any(-6 < t - there < 20 for t in mutual)
        score = (
            -2 * min(gap, 3)
            + min(lost, 4) / 2
            + 1.5 * swapped
            - (math.log(delay / USUAL_DELAY) / 0.6) ** 2 / 2
        )
        scores.append((score, lap))
    scores.sort(reverse=True)
    if not scores or (len(scores) > 1 and scores[0][0] - scores[1][0] <= CLEAR_LEAD):
        return None
    return scores[0][1]


def _marks(timed: TimedLap) -> list[float]:
    thirds = [timed.start + timed.duration * k / 3 for k in (1, 2)]
    return [timed.start, *(timed.splits or thirds), timed.end]


def _between(marks: Sequence[float], share: float) -> float:
    k = min(int(share * 3), 2)
    return marks[k] + (marks[k + 1] - marks[k]) * (share * 3 - k)


def _time_lost(own: dict[int, TimedLap], lap: int, share: float) -> float:
    """Zeitverlust im Sektor der Kurve oder im nächsten, verglichen mit Runden ringsum."""
    first = min(int(share * 3), 2)
    lost = 0.0
    for k in {first, min(first + 1, 2)}:
        time = own[lap].lap.sectors[k]
        in_box = own[lap].lap.pit_out or (k == 2 and _in_pits(own, lap))
        usual = [
            own[n].lap.sectors[k]
            for n in range(lap - 6, lap + 7)
            if n != lap and n in own and not own[n].lap.pit_out and own[n].lap.sectors[k]
        ]
        if time and usual and not in_box:
            lost = max(lost, time - median(usual))
    return lost
