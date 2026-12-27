"""Farben der Autos, angelehnt an die echten Lackierungen, ohne Logos und Sponsoren.

Die Hauptfarbe steht auch in Diagrammen und Schildern für das Team. Sie ist deshalb so
gewählt, dass sich die Teams einer Saison möglichst klar unterscheiden, und weicht dafür
manchmal vom echten Auto ab: Red Bull ist dunkler als Williams, Haas heller als Cadillac.
"""

from __future__ import annotations

from dataclasses import dataclass

BLACK = "#1c1e20"
WHITE = "#f4f5f5"


@dataclass(frozen=True)
class Livery:
    main: str  # Seitenkästen, Cockpit, Flügelenden
    second: str  # Nase, Heckflügel, Finne
    trim: str  # Halo, Spiegel, Frontflügel außen
    cover: str = "second"  # welche der beiden Farben die Motorabdeckung trägt


TEAMS = {
    "Alfa Romeo": Livery("#981733", BLACK, WHITE),
    "AlphaTauri": Livery("#5e8faa", WHITE, "#1d2f45"),
    "Alpine": Livery("#0f8ee0", "#ff87bc", "#ff87bc", cover="main"),
    "Aston Martin": Livery("#006f62", "#cedc00", "#cedc00", cover="main"),
    "Audi": Livery("#f50537", "#b4b9bc", BLACK),
    "Cadillac": Livery("#3a3e42", WHITE, WHITE),
    "Ferrari": Livery("#e8002d", WHITE, BLACK),
    "Haas F1 Team": Livery("#d3d7da", "#e6002b", BLACK),
    "Kick Sauber": Livery("#3ddb3d", BLACK, BLACK),
    "McLaren": Livery("#ff8000", BLACK, BLACK),
    "Mercedes": Livery("#00d2be", "#c3c9cd", BLACK),
    "RB": Livery("#6692ff", WHITE, "#e8002d"),
    "Racing Bulls": Livery("#6c98ff", WHITE, WHITE),
    "Red Bull Racing": Livery("#27468f", "#e0183c", "#ffc906", cover="main"),
    "Williams": Livery("#1868db", "#64c4ff", "#64c4ff"),
}
# Wo eine Saison deutlich anders aussah
SEASONS = {
    ("Mercedes", 2023): Livery("#00d2be", BLACK, "#c3c9cd"),
    ("Ferrari", 2023): Livery("#e8002d", BLACK, "#ffd400"),
    ("Williams", 2026): Livery("#1868db", WHITE, "#64c4ff"),
}


def livery(team: str, year: int, official: str) -> Livery:
    """Für ein unbekanntes Team gilt die offizielle Farbe mit Schwarz oder Weiß dazu."""
    known = SEASONS.get((team, year)) or TEAMS.get(team)
    if known:
        return known
    red, green, blue = (int(official[i : i + 2], 16) for i in (1, 3, 5))
    bright = 0.3 * red + 0.59 * green + 0.11 * blue > 110
    second = BLACK if bright else WHITE
    return Livery(official, second, second)
