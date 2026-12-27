"""Schnittstelle zwischen App und Datenquelle.

Alles oberhalb dieser Datei kennt nur diese Typen. Eine weitere Quelle (z. B.
FastF1) muss lediglich ``DataSource`` erfüllen und Meter, km/h und
Unix-Sekunden liefern.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np


class SourceError(Exception):
    """Die Datenquelle konnte nicht liefern. Der Text ist für Nutzer gedacht."""


@dataclass(frozen=True)
class Session:
    """Ein Rennen, Sprint oder Qualifying."""

    id: str
    year: int
    name: str  # des Wochenendes, etwa "Italian Grand Prix"
    circuit: str
    date: str  # ISO-Datum des Starts
    kind: str = "race"  # "race", "sprint", "qualifying" oder "sprint-qualifying"
    weekend: str = ""  # verbindet die Sessions eines Wochenendes

    @property
    def qualifying(self) -> bool:
        return self.kind.endswith("qualifying")


@dataclass(frozen=True)
class Driver:
    number: int
    code: str
    name: str
    team: str
    team_color: str  # "#rrggbb"


@dataclass(frozen=True)
class Lap:
    driver: int
    number: int
    start: float  # Unix-Sekunden, nur auf etwa 0,2 s genau
    duration: float | None  # offizielle Rundenzeit in Sekunden
    sectors: tuple[float | None, float | None, float | None]
    pit_out: bool = False
    compound: str | None = None
    tyre_age: int | None = None


@dataclass(frozen=True)
class Positions:
    t: np.ndarray  # Unix-Sekunden, streng steigend
    x: np.ndarray  # Meter
    y: np.ndarray  # Meter
    z: np.ndarray | None = None  # Höhe in Metern; None, wenn unbekannt


@dataclass(frozen=True)
class CarData:
    t: np.ndarray  # Unix-Sekunden, streng steigend
    speed: np.ndarray  # km/h
    throttle: np.ndarray  # 0..100 %
    brake: np.ndarray  # 0..100 %
    gear: np.ndarray
    drs: np.ndarray | None = None  # 1 bei offenem Heckflügel; None, wenn unbekannt


@dataclass(frozen=True)
class Swap:
    """Platztausch laut Zeitnahme, auch durch Boxenstopps."""

    t: float  # Unix-Sekunden, nur auf einige Sekunden genau
    driver: int  # wer den Platz gewinnt
    other: int  # wer ihn verliert
    position: int  # der gewonnene Platz


@dataclass(frozen=True)
class Message:
    """Meldung der Rennleitung im englischen Wortlaut."""

    t: float  # Unix-Sekunden
    lap: int | None  # Runde, in der sie kam
    text: str
    incident: float | None = None  # Unix-Sekunden, falls sie die Uhrzeit des Vorfalls nennt
    phase: int | None = None  # 1 bis 3 für Q1 bis Q3


@dataclass(frozen=True)
class Result:
    """Offizielles Ergebnis eines Fahrers im Qualifying."""

    driver: int
    position: int | None  # None ohne Wertung
    times: tuple[float | None, ...]  # Bestzeit je Abschnitt


@dataclass(frozen=True)
class Corner:
    x: float  # Meter, wie bei ``Positions``
    y: float
    share: float  # Anteil der Runde bis zur Kurve, 0..1


class DataSource(Protocol):
    def seasons(self) -> list[int]: ...

    def sessions(self, year: int) -> list[Session]:
        """Alle beendeten Rennen, Sprints und Qualifyings der Saison."""
        ...

    def session(self, session_id: str) -> Session: ...

    def drivers(self, session_id: str) -> list[Driver]: ...

    def laps(self, session_id: str) -> list[Lap]: ...

    def positions(self, session_id: str, driver: int, start: float, end: float) -> Positions: ...

    def car_data(self, session_id: str, driver: int, start: float, end: float) -> CarData: ...

    def swaps(self, session_id: str) -> list[Swap]: ...

    def messages(self, session_id: str) -> list[Message]: ...

    def results(self, session_id: str) -> list[Result]:
        """Nur für Qualifyings; leer, wenn unbekannt."""
        ...

    def corners(self, session_id: str) -> dict[int, Corner]:
        """Kurven nach ihrer Nummer; leer, wenn unbekannt."""
        ...
