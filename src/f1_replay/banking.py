"""Überhöhte Kurven: Dort ist die Fahrbahn zur Kurveninnenseite geneigt.

In den Daten steht davon nichts. Die Winkel stammen aus Veröffentlichungen der Strecken
und der Fachpresse. Kurven ohne belegten Winkel fehlen und gelten als flach. Wo die
Neigung beginnt und endet, ist aus dem Verlauf der Strecke angenommen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from f1_replay.replay import Track

HALF_WIDTH = 6.0  # Meter von der Mitte bis zum Rand der Fahrbahn, wie in course.js


@dataclass(frozen=True)
class Bank:
    turn: int
    angle: float  # Grad
    # Anteile einer Runde: Beginn und Ende der Neigung samt Übergang
    start: float
    end: float
    ramp: float  # Meter, über die sie zu- und wieder abnimmt


BANKS = {
    "Zandvoort": (Bank(3, 19, 0.1665, 0.2135, 45), Bank(14, 18, 0.8330, 0.9160, 70)),
    "Madring": (Bank(12, 13.5, 0.4530, 0.5545, 70),),
    "Jeddah": (Bank(13, 12, 0.3700, 0.4290, 50),),
    "Yas Marina Circuit": (Bank(9, 5, 0.6770, 0.7400, 50),),
}


def bank_angles(circuit: str, track: Track) -> np.ndarray | None:
    """Querneigung in Grad an jedem Punkt der Strecke, ``None`` ohne überhöhte Kurve.

    Positiv heißt: Die linke Seite liegt tiefer, wie in einer überhöhten Linkskurve.
    """
    if not (banks := BANKS.get(circuit)):
        return None
    s = np.arange(len(track.x)) * track.step
    angles = np.zeros(len(s))
    for bank in banks:
        start, end = bank.start * track.length, bank.end * track.length
        inside = np.clip(np.minimum(s - start, end - s) / bank.ramp, 0, 1)
        side = np.sign((track.curvature_at(s) * inside).sum())
        angles += side * bank.angle * inside**2 * (3 - 2 * inside)
    return angles


def low_edge(z: np.ndarray, angles: np.ndarray, step: float) -> np.ndarray:
    """Höhe des tieferen Fahrbahnrands, wenn ``z`` die der Mitte ist.

    Gerechnet wird mit der tiefsten Stelle im Umkreis von 14 m, damit das grobe
    Geländegitter auch am Beginn der Neigung unter der Fahrbahn bleibt.
    """
    drop = HALF_WIDTH * np.tan(np.radians(np.abs(angles)))
    reach = int(np.ceil(14 / step))
    return z - np.max([np.roll(drop, k) for k in range(-reach, reach + 1)], axis=0)


def felt_forces(g_lat: np.ndarray, angles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rechnet die Querbeschleunigung in g auf die geneigte Fahrbahn um.

    Ergebnis ist die Kraft, die die Reifen seitlich aufbringen und der Fahrer spürt, und
    die senkrecht zur Fahrbahn. Eben und geradeaus sind das 0 g und 1 g.
    """
    slope = np.radians(angles)
    return (
        g_lat * np.cos(slope) - np.sin(slope),
        np.cos(slope) + g_lat * np.sin(slope),
    )
