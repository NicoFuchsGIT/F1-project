"""Rechnet Rohdaten in ein abspielbares Replay um.

Die Rohdaten kommen nur etwa viermal pro Sekunde, und ihre Zeitstempel zittern.
Direkt interpoliert würden die Autos ruckeln und Kurven abschneiden. Deshalb:

1. Aus mehreren sauberen Runden entsteht eine glatte Referenzlinie (``Track``).
2. Jede Position wird auf diese Linie projiziert. Die Quelle rastet Positionen auf
   der Strecke ein: Längs sind sie aussagekräftig, seitlich nicht.
3. Die gefahrenen Meter folgen kurzfristig dem gemessenen Speed und langfristig
   den Positionen.
4. An Start/Ziel und den Sektorgrenzen werden sie auf die offiziellen Zeiten
   geeicht. Damit stimmt der Abstand im Ziel exakt mit den Rundenzeiten überein.

"Fortschritt" zählt Meter ab der Ziellinie zu Beginn von Runde 1 und läuft über
Runden hinweg weiter: In Runde n liegt er zwischen (n-1)*L und n*L.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from f1_replay import vehicle
from f1_replay.banking import bank_angles, felt_forces, low_edge
from f1_replay.sources.base import CarData, DataSource, Driver, Lap, Positions, SourceError
from f1_replay.terrain import build_terrain

TRACK_STEP = 2.0  # Meter zwischen zwei Punkten der Referenzlinie
FRAME_STEP = 0.1  # Sekunden zwischen zwei Bildern; dazwischen interpoliert der Browser
CHART_STEP = 10.0  # Meter zwischen zwei Diagrammpunkten
SEGMENT_LENGTH = 200.0  # Zielgröße der eingefärbten Abschnitte in Metern
EVEN_THRESHOLD = 0.01  # Sekunden; darunter gilt ein Abschnitt als ausgeglichen
PAD = 3.0  # Sekunden Daten vor und nach dem gezeigten Fenster
LINE_STEP = 5.0  # Meter zwischen zwei Punkten der geschätzten Fahrlinie
HEIGHT_SMOOTHING = 12.0  # Meter, über die das Höhenprofil geglättet wird
LINE_ROOM = 4.5  # Meter, die ein Auto von der Streckenmitte abweichen kann
GRAVITY = 9.81
MAX_LAP = 600.0  # Sekunden; längere "Runden" sind Unterbrechungen (Rote Flagge)
MAX_OVERRUN = 30.0  # Sekunden, die das schnellere Auto im Ghost-Duell weiterfährt
OFF_TRACK = 2.0  # Meter Querabstand, ab dem ein Auto nicht mehr auf der Strecke ist


# -- Rundenzeiten ----------------------------------------------------------------------


@dataclass(frozen=True)
class TimedLap:
    """Eine Runde mit Startzeit, die zu den offiziellen Rundenzeiten passt."""

    lap: Lap
    start: float
    duration: float

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def splits(self) -> tuple[float, float] | None:
        """Uhrzeit am Ende von Sektor 1 und 2.

        Manche offiziellen Sektorzeiten ergeben zusammen nicht die Rundenzeit.
        Welche davon falsch ist, lässt sich nicht erkennen, also zählt dann keine.
        """
        s1, s2, s3 = self.lap.sectors
        if not (s1 and s2 and s3) or abs(s1 + s2 + s3 - self.duration) > 0.01:
            return None
        return self.start + s1, self.start + s1 + s2


def timed_laps(laps: Sequence[Lap]) -> dict[int, TimedLap]:
    """Glättet die ungenauen Startzeiten der Runden eines Fahrers.

    Die Rundenzeiten sind auf die Tausendstel genau, die Startzeiten nur auf etwa
    0,2 s. Innerhalb einer lückenlosen Folge müssen die Starts der Summe der
    Rundenzeiten folgen, es bleibt nur ein gemeinsamer Versatz zu bestimmen.
    """
    laps = sorted(laps, key=lambda lap: lap.number)
    result: dict[int, TimedLap] = {}
    run: list[tuple[Lap, float]] = []

    def flush() -> None:
        if not run:
            return
        durations = np.array([d for _, d in run])
        elapsed = np.concatenate([[0.0], np.cumsum(durations)[:-1]])
        offset = float(np.median(np.array([lap.start for lap, _ in run]) - elapsed))
        for (lap, duration), e in zip(run, elapsed):
            result[lap.number] = TimedLap(lap, offset + float(e), duration)
        run.clear()

    for i, lap in enumerate(laps):
        follower = laps[i + 1] if i + 1 < len(laps) else None
        has_next = follower is not None and follower.number == lap.number + 1
        duration = lap.duration
        if duration is None and has_next:
            duration = follower.start - lap.start
        if duration is None or not 0 < duration:
            flush()  # abgebrochene Runde: nicht darstellbar
            continue
        run.append((lap, duration))
        if not has_next or abs(follower.start - lap.start - duration) > 1.0:
            flush()
    flush()
    return result


def selectable(timed: TimedLap) -> bool:
    return timed.duration <= MAX_LAP


# -- Referenzlinie ---------------------------------------------------------------------


@dataclass(frozen=True)
class Track:
    """Geschlossene Linie in gleichmäßigen Schritten, Punkt 0 ist die Ziellinie."""

    x: np.ndarray
    y: np.ndarray
    step: float
    sectors: tuple[float, float] | None = None  # Meter bis Ende Sektor 1 und 2
    # Geschätzte Fahrlinie, siehe ``racing_line``
    line: np.ndarray | None = None  # Meter neben der Streckenmitte, links positiv
    curvature: np.ndarray | None = None  # 1/m, links positiv
    z: np.ndarray | None = None  # Höhe über dem tiefsten Punkt der Strecke in Metern
    bank: np.ndarray | None = None  # Querneigung in Grad, siehe ``bank_angles``
    terrain: dict | None = None

    @property
    def length(self) -> float:
        return self.step * len(self.x)

    def at(self, s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        grid = np.arange(len(self.x) + 1) * self.step
        s = np.mod(s, self.length)
        return (
            np.interp(s, grid, np.append(self.x, self.x[0])),
            np.interp(s, grid, np.append(self.y, self.y[0])),
        )

    def curvature_at(self, s: np.ndarray) -> np.ndarray:
        return self._along(self.curvature, s)

    def line_at(self, s: np.ndarray) -> np.ndarray:
        return self._along(self.line, s)

    def bank_at(self, s: np.ndarray) -> np.ndarray:
        return np.zeros(np.shape(s)) if self.bank is None else self._along(self.bank, s)

    def _along(self, values: np.ndarray, s: np.ndarray) -> np.ndarray:
        """Schlägt eine gleichmäßig über die Runde verteilte Reihe nach."""
        grid = np.arange(len(values) + 1) * self.length / len(values)
        return np.interp(np.mod(s, self.length), grid, np.append(values, values[0]))

    def normal(self, s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Einheitsvektor nach links, quer zur Fahrtrichtung."""
        x0, y0 = self.at(np.asarray(s) - 4)
        x1, y1 = self.at(np.asarray(s) + 4)
        dx, dy = x1 - x0, y1 - y0
        norm = np.maximum(np.hypot(dx, dy), 1e-9)
        return -dy / norm, dx / norm


def build_track(source: DataSource, session_id: str, laps: Sequence[Lap]) -> Track:
    """Baut die Strecke aus einer schnellen Rennrunde und sauberen Nachbarrunden."""
    by_driver: dict[int, list[Lap]] = {}
    for lap in laps:
        by_driver.setdefault(lap.driver, []).append(lap)

    fast = [lap for lap in laps if lap.duration and lap.number > 1 and not lap.pit_out]
    fast.sort(key=lambda lap: lap.duration)
    timed = {lap.driver: timed_laps(by_driver[lap.driver]) for lap in fast[:40]}
    groups = [_clean_group(timed[lap.driver], lap.number) for lap in fast[:40]]
    # Mehrere Runden mitteln Messfehler an den Zeitlinien weg; ab vier genügt es.
    groups.sort(key=lambda group: -min(len(group), 4))

    for group in groups[:5]:
        driver = group[0].lap.driver
        start = min(lap.start for lap in group) - PAD
        end = max(lap.end for lap in group) + PAD
        try:
            pos = source.positions(session_id, driver, start, end)
            car = source.car_data(session_id, driver, start, end)
        except SourceError:
            continue
        inside = (pos.t >= group[0].start) & (pos.t <= group[0].end)
        if inside.sum() < 100 or np.diff(pos.t[inside]).max() > 5:
            continue  # Datenlücke: nächste Runde probieren
        return _track_from_laps(pos, car, group, source.session(session_id).circuit)
    raise SourceError("Für diese Session fehlen Positionsdaten, um die Strecke zu zeichnen.")


def _clean_group(laps: dict[int, TimedLap], number: int) -> list[TimedLap]:
    """Die Runde selbst, dann bis zu drei ähnlich schnelle davor und danach."""
    best = laps[number]
    group = [best]
    for direction in (-1, 1):
        for distance in (1, 2, 3):
            lap = laps.get(number + direction * distance)
            if lap is None or lap.lap.number == 1 or lap.lap.pit_out:
                break
            if lap.duration > best.duration * 1.04:
                break
            group.append(lap)
    return group


def _track_from_laps(
    pos: Positions, car: CarData, group: Sequence[TimedLap], circuit: str
) -> Track:
    """``group[0]`` liefert die Linie, alle Runden zusammen Ziellinie und Sektoren."""
    inside = (pos.t >= group[0].start) & (pos.t <= group[0].end)
    track = _closed_line(pos.x[inside], pos.y[inside])
    first = min(lap.start for lap in group)
    progress, offset = project(track, pos, car, anchor_time=first, anchor=None)

    def place(times: list[float]) -> float:
        """Mittlerer Ort auf der Strecke zu den offiziellen Zeiten."""
        return _circular_median(np.interp(times, pos.t, progress), track.length)

    line = place([lap.start for lap in group])
    x, y = track.at(line + np.arange(len(track.x)) * track.step)
    sectors = None
    if splits := [lap.splits for lap in group if lap.splits]:
        one, two = ((place(list(times)) - line) % track.length for times in zip(*splits))
        if 0 < one < two:
            sectors = (one, two)
    track = Track(x=x, y=y, step=track.step, sectors=sectors)
    z = _height_profile(track, progress - line, offset, pos.z)
    offset, curvature = racing_line(track)
    track = replace(track, line=offset, curvature=curvature, z=z)
    bank = bank_angles(circuit, track)
    low = z if bank is None else low_edge(z, bank, track.step)
    terrain = build_terrain(track.x, track.y, low, track.step)
    return replace(track, bank=bank, terrain=terrain)


def _height_profile(track, progress, offset, z) -> np.ndarray:
    """Höhe an jedem Punkt der Linie, gemittelt über alle Runden."""
    if z is None:
        return np.zeros(len(track.x))
    on_track = np.abs(offset) < OFF_TRACK
    s, z = np.mod(progress[on_track], track.length), z[on_track]
    # Über die Ziellinie hinaus wiederholen, damit dort keine Stufe entsteht.
    s = np.concatenate([s - track.length, s, s + track.length])
    at = np.arange(len(track.x)) * track.step
    height = _local_linear(s, np.tile(z, 3), at, HEIGHT_SMOOTHING)
    return height - height.min()


def racing_line(track: Track) -> tuple[np.ndarray, np.ndarray]:
    """Schätzt die Fahrlinie: Abstand zur Streckenmitte und Krümmung.

    Die Quelle kennt nur die Streckenmitte. Mit deren Krümmung kämen in Suzuka über
    11 g heraus, weil Fahrer Kurven über die ganze Breite abrunden. Gesucht ist
    deshalb die Linie mit der kleinsten Krümmung, die höchstens ``LINE_ROOM`` von
    der Mitte abweicht: ein quadratisches Problem mit Schranken, gelöst mit ADMM.
    """
    n = int(round(track.length / LINE_STEP))
    h = track.length / n
    s = np.arange(n) * h
    x, y = track.at(s)
    nx, ny = track.normal(s)
    eye = np.eye(n)
    bend = (np.roll(eye, 1, axis=1) - 2 * eye + np.roll(eye, -1, axis=1)) / h**2
    ax, ay = bend * nx, bend * ny
    hessian = ax.T @ ax + ay.T @ ay
    gradient = ax.T @ (bend @ x) + ay.T @ (bend @ y)
    rho = np.trace(hessian) / n * 2e-4
    inverse = np.linalg.inv(hessian + rho * eye)
    offset, dual = np.zeros(n), np.zeros(n)
    for _ in range(400):
        free = inverse @ (rho * (offset - dual) - gradient)
        offset = np.clip(free + dual, -LINE_ROOM, LINE_ROOM)
        dual += free - offset
    x, y = x + offset * nx, y + offset * ny

    # Kreis durch drei Punkte im Abstand von je 15 m.
    x0, y0, x1, y1 = np.roll(x, 3), np.roll(y, 3), np.roll(x, -3), np.roll(y, -3)
    cross = (x - x0) * (y1 - y0) - (y - y0) * (x1 - x0)
    sides = np.hypot(x - x0, y - y0) * np.hypot(x1 - x, y1 - y) * np.hypot(x1 - x0, y1 - y0)
    return offset, 2 * cross / np.maximum(sides, 1e-9)


def _closed_line(x: np.ndarray, y: np.ndarray) -> Track:
    """Glatte geschlossene Kurve durch die Punkte, gleichmäßig abgetastet."""
    keep = np.append(True, np.hypot(np.diff(x), np.diff(y)) > 0.5)
    x, y = x[keep], y[keep]
    x, y = _trim_seam(x, y)
    # Ein paar Punkte über die Naht hinaus wiederholen, damit sie nicht knickt.
    k = 3
    px = np.concatenate([x[-k:], x, x[: k + 1]])
    py = np.concatenate([y[-k:], y, y[: k + 1]])
    d = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(px), np.diff(py)))])
    fine = np.arange(d[k], d[k + len(x)], 0.5)  # bis zurück zum ersten Punkt
    fx, fy = _cubic(d, px, fine), _cubic(d, py, fine)
    arc = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(fx), np.diff(fy)))])
    total = arc[-1] + float(np.hypot(fx[0] - fx[-1], fy[0] - fy[-1]))
    n = max(int(round(total / TRACK_STEP)), 3)
    s = np.arange(n) * total / n
    ax, ay, arc = np.append(fx, fx[0]), np.append(fy, fy[0]), np.append(arc, total)
    return Track(x=np.interp(s, arc, ax), y=np.interp(s, arc, ay), step=total / n)


def _trim_seam(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Entfernt Punkte am Ende, die schon wieder hinter dem ersten Punkt liegen.

    Die Rundenzeiten treffen die Ziellinie nur auf einige Meter genau. Ohne den
    Schnitt liefe die Linie dort kurz rückwärts.
    """
    tx, ty = x[1] - x[0], y[1] - y[0]
    norm = np.hypot(tx, ty)
    ahead = ((x - x[0]) * tx + (y - y[0]) * ty) / norm > -1.0
    near = np.hypot(x - x[0], y - y[0]) < 150
    end = len(x)
    while end > len(x) // 2 and near[end - 1] and ahead[end - 1]:
        end -= 1
    return x[:end], y[:end]


def _cubic(t: np.ndarray, v: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Kubische Hermite-Interpolation mit Dreipunkt-Tangenten."""
    h = np.diff(t)
    slope = np.diff(v) / h
    m = np.empty_like(v)
    m[1:-1] = (h[1:] * slope[:-1] + h[:-1] * slope[1:]) / (h[:-1] + h[1:])
    m[0], m[-1] = slope[0], slope[-1]
    i = np.clip(np.searchsorted(t, q, side="right") - 1, 0, len(h) - 1)
    u = (q - t[i]) / h[i]
    return (
        (2 * u**3 - 3 * u**2 + 1) * v[i]
        + (u**3 - 2 * u**2 + u) * h[i] * m[i]
        + (-2 * u**3 + 3 * u**2) * v[i + 1]
        + (u**3 - u**2) * h[i] * m[i + 1]
    )


def _circular_median(values: np.ndarray, period: float) -> float:
    centred = np.mod(values - values[0] + period / 2, period) - period / 2
    return float(np.mod(values[0] + np.median(centred), period))


# -- Projektion und Fahrtverlauf ---------------------------------------------------------


def project(
    track: Track, pos: Positions, car: CarData, anchor_time: float, anchor: float | None
) -> tuple[np.ndarray, np.ndarray]:
    """Projiziert Positionen auf die Linie und liefert (Fortschritt, Querabstand).

    Der nächste Punkt der Linie allein wäre mehrdeutig, etwa an der Überführung in
    Suzuka oder an eng nebeneinander liegenden Geraden. Deshalb sagt der Speed
    voraus, wo das Auto ungefähr sein muss, und nur dort wird gesucht.

    ``anchor`` ist der bekannte Fortschritt zur Zeit ``anchor_time``. Ohne ihn
    startet die Suche am nächstgelegenen Punkt der ganzen Strecke.
    """
    n = len(track.x)
    driven = _driven(car, pos.t, since=pos.t[0])
    nx, ny = track.normal(np.arange(n) * track.step)
    first = int(np.argmin(np.abs(pos.t - anchor_time)))
    progress = np.empty(len(pos.t))
    offset = np.empty(len(pos.t))

    def locate(i: int, expected: float, reach: float) -> None:
        half = int(reach / track.step)
        idx = int(round(expected / track.step)) + np.arange(-half, half + 1)
        wrapped = idx % n
        dx, dy = pos.x[i] - track.x[wrapped], pos.y[i] - track.y[wrapped]
        away = idx * track.step - expected
        best = int(np.argmin(dx**2 + dy**2 + (0.15 * away) ** 2))
        j = wrapped[best]
        # Rest entlang der Linie, damit das Ergebnis nicht auf Rasterpunkte springt.
        along = dx[best] * ny[j] - dy[best] * nx[j]
        progress[i] = idx[best] * track.step + np.clip(along, -track.step, track.step)
        offset[i] = dx[best] * nx[j] + dy[best] * ny[j]

    if anchor is None:
        nearest = int(np.argmin((track.x - pos.x[first]) ** 2 + (track.y - pos.y[first]) ** 2))
        locate(first, nearest * track.step, 20)
    else:
        locate(first, anchor, 400)
    for i in range(first + 1, len(pos.t)):
        locate(i, progress[i - 1] + driven[i] - driven[i - 1], 120)
    for i in range(first - 1, -1, -1):
        locate(i, progress[i + 1] + driven[i] - driven[i + 1], 120)
    return progress, offset


def _driven(car: CarData, t: np.ndarray, since: float) -> np.ndarray:
    """Aus dem Speed aufsummierte Meter seit ``since`` zu den Zeiten ``t``."""
    fine = np.arange(min(since, t[0]), t[-1] + 0.05, 0.05)
    v = np.interp(fine, car.t, car.speed) / 3.6
    metres = np.concatenate([[0.0], np.cumsum((v[1:] + v[:-1]) / 2 * 0.05)])
    return np.interp(t, fine, metres) - np.interp(since, fine, metres)


@dataclass(frozen=True)
class Drive:
    """Fahrt eines Autos über ein Zeitfenster, in dem man beliebig nachschlagen kann."""

    track: Track
    t: np.ndarray
    progress: np.ndarray  # streng steigend
    aside: tuple[np.ndarray, np.ndarray]  # Versatz neben die Linie (Boxengasse), x und y
    g_long: np.ndarray  # g, positiv beim Beschleunigen
    g_lat: np.ndarray  # g, positiv in Linkskurven
    g_down: np.ndarray  # g senkrecht zur Fahrbahn, auf ebener Strecke 1
    bank: np.ndarray  # Querneigung der Fahrbahn in Grad, positiv liegt links tiefer
    car: CarData

    def progress_at(self, t):
        return np.interp(t, self.t, self.progress)

    def time_at(self, progress):
        return np.interp(progress, self.progress, self.t)

    def loads(self, t: np.ndarray) -> np.ndarray:
        """Radlasten in kN aus dem Fahrzeugmodell."""
        speed = np.interp(t, self.car.t, self.car.speed) / 3.6
        forces = (np.interp(t, self.t, g) for g in (self.g_long, self.g_lat))
        return vehicle.wheel_loads(
            speed, *forces, self.flap(t), np.interp(t, self.t, self.g_down)
        )

    def flap(self, t: np.ndarray) -> np.ndarray | float:
        return 0.0 if self.car.drs is None else np.interp(t, self.car.t, self.car.drs)

    def xy(self, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        x, y = self.track.at(self.progress_at(t))
        return x + np.interp(t, self.t, self.aside[0]), y + np.interp(t, self.t, self.aside[1])


def _aside(track, pos, raw, offset, progress) -> tuple[np.ndarray, np.ndarray]:
    """Versatz zwischen Streckenlinie und tatsächlich gefahrenem Weg.

    Die Quelle kennt nur zwei Linien, Strecke und Boxengasse, und springt beim
    Abbiegen von einer auf die andere. Der Sprung wird über gut eine Sekunde verteilt.
    """
    way = np.maximum.accumulate(raw) + np.arange(len(raw)) * 1e-6
    off_track = np.interp(progress, way, np.abs(offset)) > OFF_TRACK
    x, y = track.at(progress)

    def smooth(own: np.ndarray, line: np.ndarray) -> np.ndarray:
        shift = np.where(off_track, np.interp(progress, way, own) - line, 0.0)
        return _gauss(shift, sigma=10)  # 0,5 s

    return smooth(pos.x, x), smooth(pos.y, y)


def _measured(track, pos, car, laps, lap):
    """Gemessener Fortschritt, noch nicht auf die offiziellen Zeiten geeicht."""
    raw, offset = project(
        track, pos, car, anchor_time=laps[lap].start, anchor=(lap - 1) * track.length
    )
    # Kurzfristig dem Speed glauben, langfristig den Positionen.
    t = np.arange(pos.t[0], pos.t[-1], 0.05)
    residual = _running_median(raw - _driven(car, pos.t, since=pos.t[0]), 5)
    progress = _driven(car, t, since=pos.t[0]) + _local_linear(pos.t, residual, t, sigma=1.2)
    return raw, offset, t, progress


def synchronised(track: Track, pos: Positions, car: CarData, laps: dict, lap: int) -> TimedLap:
    """Stellt die Startzeit einer einzelnen Runde nach den Positionen.

    Im Rennen mitteln viele Runden den Fehler der Startzeit weg. Im Qualifying steht jede
    für sich und läge sonst bis zu 0,2 s neben den Messwerten. Die Bremspunkte wären dann
    um einige Meter verschoben.
    """
    timed = laps[lap]
    _, _, t, progress = _measured(track, pos, car, laps, lap)
    progress = np.maximum.accumulate(progress) - (lap - 1) * track.length
    marks = [(timed.start, 0.0), (timed.end, track.length)]
    if track.sectors and timed.splits:
        marks += zip(timed.splits, track.sectors)
    late = [float(np.interp(s, progress, t)) - at for at, s in marks]
    return replace(timed, start=timed.start + float(np.median(late)))


def build_drive(
    track: Track, pos: Positions, car: CarData, laps: dict[int, TimedLap], lap: int
) -> Drive:
    """Verbindet Positionen, Speed und offizielle Zeiten zu einer glatten Fahrt."""
    length = track.length
    raw, offset, t, progress = _measured(track, pos, car, laps, lap)

    # Auf die offiziellen Zeiten eichen. Der Start von Runde 1 taugt nicht dafür:
    # Da stehen die Autos in der Startaufstellung, nicht auf der Linie.
    anchors = []
    for number, timed in laps.items():
        base = (number - 1) * length
        if number > 1:
            anchors.append((timed.start, base))
        anchors.append((timed.end, base + length))
        if track.sectors and timed.splits:
            anchors += [(t, base + s) for t, s in zip(timed.splits, track.sectors)]
    anchors = sorted({a for a in anchors if t[0] <= a[0] <= t[-1]})
    # Folgerunden beginnen dort, wo die vorige endet: doppelte Marken entfernen.
    anchors = [a for i, a in enumerate(anchors) if i == 0 or a[0] - anchors[i - 1][0] > 1e-3]
    if anchors:
        at = np.array([a[0] for a in anchors])
        error = np.array([a[1] for a in anchors]) - np.interp(at, t, progress)
        progress = progress + np.interp(t, at, error)

    # Ein stehendes Auto darf durch Messrauschen nicht rückwärts rollen.
    progress = np.maximum.accumulate(progress) + np.arange(len(t)) * 1e-6
    aside = _aside(track, pos, raw, offset, progress)
    return Drive(track, t, progress, aside, *_g_forces(track, t, progress, aside, car), car)


def _g_forces(track, t, progress, aside, car) -> tuple[np.ndarray, ...]:
    """Längs aus der Änderung des Speeds, quer aus Speed und Krümmung der Fahrlinie.

    Quer und senkrecht beziehen sich auf die Fahrbahn. Deren Querneigung kommt zuletzt.
    """
    speed = _gauss(np.interp(t, car.t, car.speed) / 3.6, sigma=4)  # 0,2 s
    lateral = speed**2 * track.curvature_at(progress) / GRAVITY
    # Neben der Strecke gilt ihre Krümmung nicht; beim Boxentempo ist der Wert klein.
    beside = np.hypot(*aside) > OFF_TRACK
    lateral[beside] = 0.0
    bank = _gauss(np.where(beside, 0.0, track.bank_at(progress)), sigma=2)
    return np.gradient(speed, t) / GRAVITY, *felt_forces(_gauss(lateral, sigma=2), bank), bank


def _gauss(v: np.ndarray, sigma: float) -> np.ndarray:
    """Gauß-Glättung einer gleichmäßig abgetasteten Reihe, ``sigma`` in Stützstellen."""
    n = int(np.ceil(3 * sigma))
    kernel = np.exp(-0.5 * (np.arange(-n, n + 1) / sigma) ** 2)
    return np.convolve(np.pad(v, n, mode="edge"), kernel / kernel.sum(), mode="valid")


def _running_median(v: np.ndarray, width: int) -> np.ndarray:
    padded = np.pad(v, width // 2, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(padded, width), axis=1)


def _local_linear(t, v, q, sigma):
    """Lokal lineares, gauß-gewichtetes Mittel von ``v(t)`` an den Stellen ``q``."""
    out = np.empty(len(q))
    for i in range(0, len(q), 512):
        d = t[None, :] - q[i : i + 512, None]
        w = np.exp(-0.5 * (d / sigma) ** 2) + 1e-12
        s0, s1, s2 = w.sum(1), (w * d).sum(1), (w * d * d).sum(1)
        b0, b1 = (w * v).sum(1), (w * d * v).sum(1)
        det = s0 * s2 - s1 * s1
        out[i : i + 512] = np.where(
            det > 1e-9, (s2 * b0 - s1 * b1) / np.maximum(det, 1e-9), b0 / s0
        )
    return out


# -- Replay ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    """Ein Fahrer und die Runde, die von ihm gezeigt wird."""

    driver: Driver
    laps: dict[int, TimedLap]
    number: int

    @property
    def timed(self) -> TimedLap:
        return self.laps[self.number]


def build_replay(
    source: DataSource,
    session_id: str,
    track: Track,
    a: Pick,
    b: Pick,
    lead: float = 0.0,
    alone: bool = False,
) -> dict:
    """Stellt alles zusammen, was der Browser zum Abspielen braucht (JSON-fähig).

    ``lead`` lässt die Rennsituation so viele Sekunden vor der Ziellinie beginnen.
    Sonst fehlt bei einem Manöver kurz nach Rundenbeginn der Anlauf.
    ``alone``: Jeder fährt für sich wie im Qualifying, eine Rennsituation gibt es nicht.
    """
    picks = [a, b]
    longest = max(p.timed.duration for p in picks)
    same_lap = a.number == b.number and a.driver != b.driver and not alone
    race_start = min(p.timed.start for p in picks)
    race_end = max(p.timed.end for p in picks)
    gap = abs(a.timed.start - b.timed.start)
    race_possible = same_lap and race_end - race_start <= MAX_LAP
    if a.number == 1:
        lead = 0.0  # davor stehen alle in der Startaufstellung

    drives = []
    for k, p in enumerate(picks):
        overrun = min(longest - p.timed.duration, MAX_OVERRUN)
        start, end = p.timed.start - PAD, p.timed.end + overrun + PAD
        if race_possible:
            # Für den Abstand muss bekannt sein, wann der Vordere an der Stelle war,
            # an der der Hintere zu Beginn ist. Das liegt vor dem gezeigten Fenster.
            start, end = race_start - lead - gap - PAD, race_end + PAD
        pos = source.positions(session_id, p.driver.number, start, end)
        car = source.car_data(session_id, p.driver.number, start, end)
        if pos.t[0] > p.timed.start + 1 or pos.t[-1] < p.timed.end - 1:
            raise SourceError(
                f"Die Positionsdaten von {p.driver.name} in Runde {p.number} sind "
                "unvollständig. Wähle eine andere Runde."
            )
        if alone:
            timed = synchronised(track, pos, car, p.laps, p.number)
            p = picks[k] = replace(p, laps={p.number: timed})
        drives.append(build_drive(track, pos, car, p.laps, p.number))

    distance, lap_times = _times_by_distance(track, drives, picks)
    return {
        "track": {
            "x": _r(track.x, 2),
            "y": _r(track.y, 2),
            "z": _r(track.z, 2),
            "line": _r(track.line_at(np.arange(len(track.x)) * track.step), 2),
            "bank": None if track.bank is None else _r(track.bank, 2),
            "terrain": track.terrain,
            "step": track.step,
            "length": round(track.length, 1),
            "sectors": [round(s, 1) for s in track.sectors] if track.sectors else None,
        },
        "cars": [{**_describe(p), **_peaks(d, p)} for p, d in zip(picks, drives)],
        "vehicle": vehicle.describe(),
        "ghost": _scene(drives, [p.timed.start for p in picks], longest, picks),
        "race": _scene(drives, [race_start] * 2, race_end - race_start, picks, lead)
        if race_possible
        else None,
        "charts": _charts(track, drives, picks, distance, lap_times),
        "segments": _segments(track, lap_times, distance),
    }


def _describe(p: Pick) -> dict:
    lap = p.timed.lap
    return {
        "number": p.driver.number,
        "code": p.driver.code,
        "name": p.driver.name,
        "team": p.driver.team,
        "lap": p.number,
        "lapTime": round(p.timed.duration, 3),
        "sectors": list(lap.sectors),
        "compound": lap.compound,
        "tyreAge": lap.tyre_age,
    }


def _peaks(drive: Drive, p: Pick) -> dict:
    """Höchstwerte der Runde, die mindestens 0,3 s anlagen. Das blendet Ausreißer aus."""
    lap = (drive.t >= p.timed.start) & (drive.t <= p.timed.end)

    def held(v: np.ndarray) -> float:
        windows = np.lib.stride_tricks.sliding_window_view(v, 7)
        return round(max(float(windows.min(axis=1).max()), 0.0), 1)

    return {
        "peakG": {
            "brake": held(-drive.g_long[lap]),
            "accelerate": held(drive.g_long[lap]),
            "corner": held(np.abs(drive.g_lat[lap])),
        },
        "peakLean": held(np.abs(vehicle.lean(drive.loads(drive.t[lap])))),
    }


def _scene(drives: Sequence[Drive], origins, duration: float, picks, lead: float = 0.0) -> dict:
    """Beide Autos auf einer gemeinsamen Uhr; ``origins`` ist jeweils deren Nullpunkt."""
    clock = np.append(np.arange(-lead, duration, FRAME_STEP), duration)
    cars = []
    lap_progress = []
    for drive, origin, p in zip(drives, origins, picks):
        # Über das Ende der Daten hinaus bleibt das Auto stehen.
        t = np.clip(clock + origin, drive.t[0], drive.t[-1])
        x, y = drive.xy(t)
        progress = drive.progress_at(t) - (p.number - 1) * drive.track.length
        lap_progress.append(progress)
        # Gang und Bremse sind Stufen: letzten Messwert halten statt interpolieren.
        held = np.clip(np.searchsorted(drive.car.t, t, side="right") - 1, 0, None)
        speed = np.interp(t, drive.car.t, drive.car.speed)
        drs = drive.car.drs
        loads = drive.loads(t)
        cars.append(
            {
                "x": _r(x, 2),
                "y": _r(y, 2),
                "progress": _r(progress, 2),
                "speed": _r(speed, 0),
                "throttle": _r(np.interp(t, drive.car.t, drive.car.throttle), 0),
                "brake": _r(drive.car.brake[held], 0),
                "gear": _r(drive.car.gear[held], 0),
                "drs": None if drs is None else _r(drs[held], 0),
                "gLong": _r(np.interp(t, drive.t, drive.g_long), 2),
                "gLat": _r(np.interp(t, drive.t, drive.g_lat), 2),
                "downforce": _r(vehicle.downforce(speed / 3.6, drive.flap(t)).sum(axis=0), 1),
                "loads": [_r(row, 2) for row in loads],
                "lean": _r(vehicle.lean(loads), 2),
                "bank": _r(np.interp(t, drive.t, drive.bank), 1) if drive.bank.any() else None,
            }
        )
    return {
        "step": FRAME_STEP,
        "start": -lead,
        "duration": round(float(duration), 3),
        "cars": cars,
        "gap": _r(_gap(drives, origins, picks, clock, lap_progress), 3),
    }


def _gap(drives, origins, picks, clock, progress) -> np.ndarray:
    """Zeitabstand in Sekunden, positiv wenn Auto A vorn liegt.

    Gemessen wird an der Stelle des hinteren Autos: Wie lange ist es her, dass das
    vordere dort war?
    """

    def since_passed(leader: int, at: np.ndarray) -> np.ndarray:
        drive, pick = drives[leader], picks[leader]
        passed = drive.time_at(at + (pick.number - 1) * drive.track.length)
        if pick.number == 1:  # die Einführungsrunde zählt nicht
            passed = np.maximum(passed, pick.timed.start)
        return clock - (passed - origins[leader])

    a_leads = progress[0] >= progress[1]
    return np.where(a_leads, since_passed(0, progress[1]), -since_passed(1, progress[0]))


def _times_by_distance(track: Track, drives, picks) -> tuple[np.ndarray, np.ndarray]:
    """Zeit seit Rundenbeginn an gleichmäßig verteilten Stellen, je Auto eine Zeile."""
    n = int(round(track.length / CHART_STEP))
    distance = np.linspace(0, track.length, n + 1)
    times = np.array(
        [
            d.time_at(distance + (p.number - 1) * track.length) - p.timed.start
            for d, p in zip(drives, picks)
        ]
    )
    return distance, np.maximum(times, 0.0)  # Runde 1 beginnt hinter der Linie


def _charts(track, drives, picks, distance, lap_times) -> dict:
    channels = {"speed": [], "throttle": [], "brake": []}
    for drive, p, times in zip(drives, picks, lap_times):
        t = times + p.timed.start
        held = np.clip(np.searchsorted(drive.car.t, t, side="right") - 1, 0, None)
        channels["speed"].append(_r(np.interp(t, drive.car.t, drive.car.speed), 0))
        channels["throttle"].append(_r(np.interp(t, drive.car.t, drive.car.throttle), 0))
        channels["brake"].append(_r(drive.car.brake[held], 0))
    return {
        "distance": _r(distance, 1),
        # Zeitgewinn von Auto A gegenüber Auto B seit Rundenbeginn.
        "gain": _r(lap_times[1] - lap_times[0], 3),
        **channels,
    }


def _segments(track: Track, lap_times: np.ndarray, distance: np.ndarray) -> list[dict]:
    """Wer war in welchem Abschnitt schneller?"""
    edges = np.linspace(0, track.length, max(int(round(track.length / SEGMENT_LENGTH)), 4) + 1)
    at = np.array([np.interp(edges, distance, row) for row in lap_times])
    spent = np.diff(at, axis=1)
    result = []
    for i, (ta, tb) in enumerate(spent.T):
        diff = float(tb - ta)
        faster = None if abs(diff) < EVEN_THRESHOLD else (0 if diff > 0 else 1)
        result.append(
            {
                "from": round(float(edges[i]), 1),
                "to": round(float(edges[i + 1]), 1),
                "times": [round(float(ta), 3), round(float(tb), 3)],
                "faster": faster,
            }
        )
    return result


def _r(values: np.ndarray, digits: int) -> list:
    rounded = np.round(np.asarray(values, dtype=float), digits)
    return rounded.astype(int).tolist() if digits == 0 else rounded.tolist()
