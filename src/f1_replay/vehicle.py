"""Einfaches Fahrzeugmodell für die 3D-Ansicht.

Nichts davon ist gemessen: Federwege, Radlasten und Abtrieb eines F1-Autos kennt nur
das Team. Das Modell rechnet aus Speed und g-Kräften, wie ein typisches Auto reagieren
würde. Alle Kennwerte sind angenommen und für jedes Auto gleich.

Gerechnet wird statisch. Ein F1-Auto federt mit mehreren Hertz und folgt den auf 0,2 s
geglätteten Kräften praktisch ohne Verzug.
"""

from __future__ import annotations

import numpy as np

GRAVITY = 9.81
MASS = 0.88  # Tonnen, mit Fahrer und halb vollem Tank
CENTRE_HEIGHT = 0.28  # Meter, Höhe des Schwerpunkts
WHEELBASE = 3.6  # Meter
TRACK_WIDTH = 1.63  # Meter zwischen den Radmitten
FRONT_WEIGHT = 0.455  # Anteil der Gewichtskraft auf der Vorderachse
FRONT_AERO = 0.45  # Anteil des Abtriebs auf der Vorderachse
FRONT_ROLL = 0.5  # Anteil der Vorderachse am Abstützen in Kurven
LIFT_AREA = 5.0  # m², Abtriebsbeiwert mal Fläche
DRS_LOSS = 0.2  # Anteil des gesamten Abtriebs, der bei offenem DRS hinten fehlt
AIR_DENSITY = 1.2  # kg/m³
STIFFNESS = 0.25  # kN pro Millimeter Federweg an jedem Rad

WHEELS = ("vorn links", "vorn rechts", "hinten links", "hinten rechts")


def downforce(speed: np.ndarray, drs: np.ndarray | float = 0.0) -> np.ndarray:
    """Abtrieb in kN auf Vorder- und Hinterachse bei ``speed`` in m/s.

    ``drs`` ist 0 bei geschlossenem und 1 bei offenem Heckflügel.
    """
    total = 0.5 * AIR_DENSITY * LIFT_AREA * np.asarray(speed, dtype=float) ** 2 / 1000
    return np.array([total * FRONT_AERO, total * (1 - FRONT_AERO - DRS_LOSS * np.asarray(drs))])


def wheel_loads(
    speed: np.ndarray,
    g_long: np.ndarray,
    g_lat: np.ndarray,
    drs: np.ndarray | float = 0.0,
    g_down: np.ndarray | float = 1.0,
) -> np.ndarray:
    """Last auf jedem Rad in kN, Zeilen in der Reihenfolge von ``WHEELS``.

    ``g_long`` ist beim Beschleunigen positiv, ``g_lat`` in Linkskurven. ``g_down`` drückt
    das Auto senkrecht auf die Fahrbahn, in überhöhten Kurven mit mehr als 1 g.
    """
    weight = MASS * GRAVITY
    standing = weight * np.asarray(g_down)
    pressed_front, pressed_rear = downforce(speed, drs)
    # Beim Bremsen wandert Last nach vorn, in Linkskurven nach rechts.
    to_rear = weight * np.asarray(g_long) * CENTRE_HEIGHT / WHEELBASE
    to_right = weight * np.asarray(g_lat) * CENTRE_HEIGHT / TRACK_WIDTH
    front = np.maximum(standing * FRONT_WEIGHT + pressed_front - to_rear, 0)
    rear = np.maximum(standing * (1 - FRONT_WEIGHT) + pressed_rear + to_rear, 0)
    rows = []
    for axle, share in ((front, FRONT_ROLL), (rear, 1 - FRONT_ROLL)):
        # Mehr als die ganze Last kann das kurveninnere Rad nicht abgeben.
        shift = np.clip(to_right * share, -axle / 2, axle / 2)
        rows += [axle / 2 - shift, axle / 2 + shift]
    return np.array(rows)


def lean(loads: np.ndarray) -> np.ndarray:
    """Neigung der Karosserie gegenüber der Fahrbahn in Grad, nach rechts positiv."""
    front_left, front_right, rear_left, rear_right = loads / STIFFNESS / 1000  # Meter Federweg
    deeper = (front_right + rear_right - front_left - rear_left) / 2
    return np.degrees(np.arctan(deeper / TRACK_WIDTH))


def describe() -> dict:
    """Kennwerte, die der Browser braucht, um aus Radlasten Federwege zu machen."""
    rest = wheel_loads(np.zeros(1), np.zeros(1), np.zeros(1))[:, 0]
    return {"restLoads": [round(float(v), 3) for v in rest], "stiffness": STIFFNESS}
