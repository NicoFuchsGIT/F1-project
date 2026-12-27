"""Gelände rund um die Strecke für die 3D-Ansicht.

Bekannt ist nur die Höhe der Strecke selbst. Dazwischen und daneben wird sie sanft
fortgesetzt. Hügel neben der Strecke kennt die Quelle nicht.
"""

from __future__ import annotations

import numpy as np

CELL = 10.0  # Meter zwischen zwei Gitterpunkten
MARGIN = 300.0  # Meter Gelände um die Strecke herum
DROP = 0.5  # Meter, die das Gelände unter der Fahrbahn liegt, damit nichts durchstößt
# Gitterpunkte, deren Dreiecke bis unter die 12 m breite Fahrbahn mit Böschung reichen
NEAR = 24.0
SPACING = 8.0  # Meter zwischen den Streckenpunkten, die das Gelände bestimmen


def build_terrain(x: np.ndarray, y: np.ndarray, z: np.ndarray, step: float) -> dict:
    """Höhengitter als JSON-fähiges Dict, zeilenweise von Süden nach Norden."""
    every = max(int(round(SPACING / step)), 1)
    x, y, z = x[::every], y[::every], z[::every]
    west, south = float(x.min()) - MARGIN, float(y.min()) - MARGIN
    cols = int(np.ceil((x.max() + MARGIN - west) / CELL)) + 1
    rows = int(np.ceil((y.max() + MARGIN - south) / CELL)) + 1
    # Einfache Genauigkeit genügt hier und halbiert die Rechenzeit.
    x, y, z = (np.asarray(v, dtype=np.float32) for v in (x - west, y - south, z))
    gx = np.tile(np.arange(cols, dtype=np.float32) * CELL, rows)
    gy = np.repeat(np.arange(rows, dtype=np.float32) * CELL, cols)
    parts = [_heights(gx[i : i + 4096], gy[i : i + 4096], x, y, z) for i in range(0, len(gx), 4096)]
    return {
        "x": round(west, 1),
        "y": round(south, 1),
        "cell": CELL,
        "cols": cols,
        "rows": rows,
        "heights": np.round(np.concatenate(parts).astype(float), 1).tolist(),
    }


def _heights(gx, gy, x, y, z) -> np.ndarray:
    squared = (gx[:, None] - x) ** 2 + (gy[:, None] - y) ** 2
    weight = 1 / (squared + 4) ** 2
    height = weight @ z / weight.sum(axis=1)
    # Laufen hier zwei Teile der Strecke vorbei, etwa an der Brücke in Suzuka, zählt
    # der untere: je Teil der nächstgelegene Punkt, davon der tiefste.
    close = squared.min(axis=1) < NEAR**2
    d = squared[close]
    nearest = (d <= np.roll(d, 1, axis=1)) & (d <= np.roll(d, -1, axis=1)) & (d < NEAR**2)
    height[close] = np.minimum(height[close], np.where(nearest, z, np.inf).min(axis=1))
    return height - DROP
