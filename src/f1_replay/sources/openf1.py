"""OpenF1 (https://openf1.org) als Datenquelle: ohne Login, Daten ab 2023."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
import numpy as np

from f1_replay.sources.base import (
    CarData,
    Corner,
    Driver,
    Lap,
    Message,
    Positions,
    Result,
    Session,
    SourceError,
    Swap,
)

DRS_OPEN = (10, 12, 14)  # 8 heißt nur: darf gleich öffnen
BASE_URL = "https://api.openf1.org/v1/"
FIRST_SEASON = 2023
KINDS = {
    "Race": "race",
    "Sprint": "sprint",
    "Qualifying": "qualifying",
    "Sprint Qualifying": "sprint-qualifying",
}
MIN_INTERVAL = 0.4  # OpenF1 erlaubt ohne Konto nur wenige Anfragen pro Sekunde
MAX_ATTEMPTS = 4
HOUR = 3600.0
DAY = 24 * HOUR
CLOCK = re.compile(r"\((\d\d):(\d\d)::?(\d\d)\)\s*$")  # Ortszeit am Ende einer Meldung
SETTLED_AFTER = 48 * HOUR  # danach ändern sich Renndaten praktisch nicht mehr


def default_cache_dir() -> Path:
    if custom := os.environ.get("F1_REPLAY_CACHE"):
        return Path(custom)
    return Path.home() / ".cache" / "f1-replay"


class OpenF1Source:
    def __init__(
        self,
        cache_dir: Path | None = None,
        client: httpx.Client | None = None,
        min_interval: float = MIN_INTERVAL,
    ):
        self._cache_dir = cache_dir or default_cache_dir()
        self._client = client or httpx.Client(base_url=BASE_URL, timeout=60)
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._last_request = 0.0

    # -- öffentliche Schnittstelle -------------------------------------------------

    def seasons(self) -> list[int]:
        return list(range(datetime.now(timezone.utc).year, FIRST_SEASON - 1, -1))

    def sessions(self, year: int) -> list[Session]:
        rows = self._get("sessions", {"year": year}, _season_ttl(year))
        names = self._weekend_names(year)
        now = time.time()
        return [
            _to_session(row, names)
            for row in sorted(rows, key=lambda row: row["date_start"])
            if row["session_name"] in KINDS
            and not row.get("is_cancelled")
            and _timestamp(row["date_end"]) < now
        ]

    def session(self, session_id: str) -> Session:
        row = self._session(session_id)
        if row["session_name"] not in KINDS:
            raise SourceError("Diese Session ist kein Rennen, Sprint oder Qualifying.")
        return _to_session(row, self._weekend_names(row["year"]))

    def drivers(self, session_id: str) -> list[Driver]:
        rows = self._get("drivers", {"session_key": session_id}, self._ttl(session_id))
        return [
            Driver(
                number=r["driver_number"],
                code=r["name_acronym"] or str(r["driver_number"]),
                name=_tidy_name(r["full_name"] or r["broadcast_name"] or ""),
                team=r["team_name"] or "",
                team_color=f"#{r['team_colour']}" if r.get("team_colour") else "#888888",
            )
            for r in rows
        ]

    def laps(self, session_id: str) -> list[Lap]:
        ttl = self._ttl(session_id)
        rows = self._get("laps", {"session_key": session_id}, ttl)
        stints = self._get("stints", {"session_key": session_id}, ttl)
        laps = []
        for r in rows:
            if not r["date_start"]:
                continue
            compound, age = _tyre(stints, r["driver_number"], r["lap_number"])
            laps.append(
                Lap(
                    driver=r["driver_number"],
                    number=r["lap_number"],
                    start=_timestamp(r["date_start"]),
                    duration=r["lap_duration"],
                    sectors=tuple(r[f"duration_sector_{i}"] for i in (1, 2, 3)),
                    pit_out=bool(r["is_pit_out_lap"]),
                    compound=compound,
                    tyre_age=age,
                )
            )
        return sorted(laps, key=lambda lap: (lap.driver, lap.number))

    def positions(self, session_id: str, driver: int, start: float, end: float) -> Positions:
        t, cols = self._samples("location", session_id, driver, start, end, ("x", "y"), ("z",))
        # OpenF1 liefert Zehntelmeter.
        x, y, z = (cols[axis] / 10 for axis in "xyz")
        return Positions(t=t, x=x, y=y, z=None if np.isnan(z).any() else z)

    def car_data(self, session_id: str, driver: int, start: float, end: float) -> CarData:
        fields = ("speed", "throttle", "brake", "n_gear", "rpm")
        t, cols = self._samples("car_data", session_id, driver, start, end, fields, ("drs",))
        drs = cols.pop("drs")
        fresh = _fresh(t, cols)
        t, drs = t[fresh], drs[fresh]
        cols = {name: values[fresh] for name, values in cols.items()}
        return CarData(
            t=t,
            speed=cols["speed"],
            throttle=np.clip(cols["throttle"], 0, 100),
            brake=np.clip(cols["brake"], 0, 100),
            gear=cols["n_gear"],
            # Ab 2026 gibt es kein DRS mehr, das Feld ist dann leer.
            drs=None if np.isnan(drs).all() else np.isin(drs, DRS_OPEN).astype(float),
        )

    def swaps(self, session_id: str) -> list[Swap]:
        rows = self._get("overtakes", {"session_key": session_id}, self._ttl(session_id))
        swaps = [
            Swap(
                t=_timestamp(r["date"]),
                driver=r["overtaking_driver_number"],
                other=r["overtaken_driver_number"],
                position=r["position"],
            )
            for r in rows
        ]
        return sorted(swaps, key=lambda swap: swap.t)

    def messages(self, session_id: str) -> list[Message]:
        ttl = self._ttl(session_id)
        rows = self._get("race_control", {"session_key": session_id}, ttl)
        offset = _utc_offset(self._session(session_id)["gmt_offset"])
        messages = []
        for r in rows:
            t, incident = _timestamp(r["date"]), None
            if clock := CLOCK.search(r["message"]):
                hours, minutes, secs = map(int, clock.groups())
                # Der Vorfall liegt vor der Meldung, notfalls vor Mitternacht.
                incident = t - (t + offset - hours * 3600 - minutes * 60 - secs) % DAY
            messages.append(
                Message(
                    t, r["lap_number"], r["message"].strip(), incident, r.get("qualifying_phase")
                )
            )
        return sorted(messages, key=lambda message: message.t)

    def results(self, session_id: str) -> list[Result]:
        rows = self._get("session_result", {"session_key": session_id}, self._ttl(session_id))
        return [
            Result(r["driver_number"], r["position"], tuple(r["duration"]))
            for r in rows
            if isinstance(r["duration"], list)  # im Rennen steht hier die Gesamtzeit
        ]

    def corners(self, session_id: str) -> dict[int, Corner]:
        """Die Kurven kommen von MultiViewer, OpenF1 verweist nur dorthin."""
        session = self._session(session_id)
        meetings = self._get("meetings", {"year": session["year"]}, _season_ttl(session["year"]))
        url = next(
            (
                m.get("circuit_info_url")
                for m in meetings
                if m["meeting_key"] == session["meeting_key"]
            ),
            None,
        )
        if not url:
            return {}
        path = self._cache_dir / f"circuit-{hashlib.sha256(url.encode()).hexdigest()[:20]}.json.gz"
        if (rows := _read_cache(path, None)) is None:
            try:
                rows = [self._fetch(url)]
                _corners(rows[0])
            except (SourceError, KeyError, TypeError, ValueError):
                return {}  # Neue Strecken fehlen dort. Es geht auch ohne.
            _write_cache(path, rows)
        return _corners(rows[0])

    # -- Abruf ----------------------------------------------------------------------

    def _samples(self, endpoint, session_id, driver, start, end, fields, optional=()):
        """Zeitreihen der Felder; fehlende Werte in ``optional`` werden zu NaN."""
        params = {
            "session_key": session_id,
            "driver_number": driver,
            "date>=": _iso(start),
            "date<=": _iso(end),
        }
        rows = self._get(endpoint, params, self._ttl(session_id))
        # Nullpositionen heißen: Der Sender hatte (noch) kein Signal.
        rows = [
            r
            for r in rows
            if all(r[f] is not None for f in fields)
            and not (endpoint == "location" and r["x"] == 0 and r["y"] == 0)
        ]
        if len(rows) < 10:
            raise SourceError(
                "Für diese Runde hat OpenF1 keine Positions- oder Telemetriedaten. "
                "Wähle eine andere Runde."
            )
        t = np.array([_timestamp(r["date"]) for r in rows])
        t, keep = np.unique(t, return_index=True)
        return t, {
            f: np.array([rows[i].get(f) for i in keep], dtype=float) for f in (*fields, *optional)
        }

    def _ttl(self, session_id: str) -> float | None:
        """Frische Sessions werden noch nachgetragen, ältere bleiben für immer im Cache."""
        settled = time.time() - _timestamp(self._session(session_id)["date_end"]) > SETTLED_AFTER
        return None if settled else HOUR

    def _session(self, session_id: str) -> dict:
        session = self._get("sessions", {"session_key": session_id}, None)
        if not session:
            raise SourceError("Diese Session kennt OpenF1 nicht.")
        return session[0]

    def _weekend_names(self, year: int) -> dict[int, str]:
        meetings = self._get("meetings", {"year": year}, _season_ttl(year))
        return {m["meeting_key"]: m["meeting_name"] for m in meetings}

    def _get(self, endpoint: str, params: dict, ttl: float | None) -> list[dict]:
        """Holt Zeilen, wenn möglich aus dem Cache. ``ttl=None`` heißt unbegrenzt."""
        # Bei "date>=" gehört das Gleichheitszeichen zum Operator.
        query = "&".join(
            f"{quote(k, safe='=')}{'' if k.endswith('=') else '='}{quote(str(v), safe=':')}"
            for k, v in params.items()
        )
        path = self._cache_dir / (
            f"{endpoint}-{hashlib.sha256(query.encode()).hexdigest()[:20]}.json.gz"
        )
        if (cached := _read_cache(path, ttl)) is not None:
            return cached
        rows = self._fetch(f"{endpoint}?{query}")
        if rows:
            _write_cache(path, rows)
        return rows

    def _fetch(self, url: str) -> list[dict]:
        for attempt in range(MAX_ATTEMPTS):
            with self._lock:
                wait = self._last_request + self._min_interval - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._last_request = time.monotonic()
            try:
                response = self._client.get(url)
            except httpx.HTTPError as exc:
                raise SourceError(
                    "OpenF1 ist nicht erreichbar. Prüfe deine Internetverbindung."
                ) from exc
            if response.status_code != 429:
                break
            time.sleep(_retry_after(response, default=2.0 * 2**attempt))
        if response.status_code == 404:  # OpenF1 meldet so "keine Treffer"
            return []
        if response.status_code == 429:
            raise SourceError("OpenF1 drosselt gerade die Anfragen. Warte eine Minute.")
        if response.status_code in (401, 403):
            raise SourceError(
                "OpenF1 sperrt den freien Zugriff, solange eine F1-Session live läuft. "
                "Versuche es danach noch einmal."
            )
        if response.is_error:
            raise SourceError(f"OpenF1 antwortet mit Fehler {response.status_code}.")
        return response.json()


def _season_ttl(year: int) -> float | None:
    return HOUR if year >= datetime.now(timezone.utc).year else None


def _to_session(row: dict, weekend_names: dict[int, str]) -> Session:
    return Session(
        id=str(row["session_key"]),
        year=row["year"],
        name=weekend_names.get(row["meeting_key"], row["circuit_short_name"]),
        circuit=row["circuit_short_name"],
        date=row["date_start"],
        kind=KINDS[row["session_name"]],
        weekend=str(row["meeting_key"]),
    )


def _retry_after(response: httpx.Response, default: float) -> float:
    try:
        return min(float(response.headers["retry-after"]), 30.0)
    except (KeyError, ValueError):
        return default


def _read_cache(path: Path, ttl: float | None) -> list[dict] | None:
    try:
        if ttl is not None and time.time() - path.stat().st_mtime > ttl:
            return None
        return json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, EOFError, ValueError):
        return None  # fehlt oder ist beschädigt: neu laden


def _write_cache(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Erst fertig schreiben, dann umbenennen: So liegt nie eine halbe Datei im Cache.
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(gzip.compress(json.dumps(rows).encode(), compresslevel=5))
    tmp.replace(path)


def _fresh(t: np.ndarray, cols: dict[str, np.ndarray]) -> np.ndarray:
    """Erkennt hängende Messwerte: Bei Funklücken wiederholt der Sender den letzten.

    In Fahrt ändert sich die Drehzahl ständig, eine exakte Wiederholung aller Werte
    ist also keine Messung. Steht das Auto oder bleibt es länger dabei, zählt sie.
    """
    keep = np.ones(len(t), dtype=bool)
    last = 0
    for i in range(1, len(t)):
        same = all(values[i] == values[last] for values in cols.values())
        if same and cols["speed"][i] > 0 and t[i] - t[last] < 1.0:
            keep[i] = False
        else:
            last = i
    return keep


def _tyre(stints: list[dict], driver: int, lap: int) -> tuple[str | None, int | None]:
    for s in stints:
        if s["driver_number"] != driver or s["lap_start"] is None or s["lap_end"] is None:
            continue
        if s["lap_start"] <= lap <= s["lap_end"]:
            age = s["tyre_age_at_start"]
            return s["compound"], None if age is None else age + lap - s["lap_start"] + 1
    return None, None


def _corners(circuit: dict) -> dict[int, Corner]:
    """Rechnet den Streckenplan in Meter und Anteile einer Runde um."""
    x, y = (np.array(circuit[axis], dtype=float) / 10 for axis in "xy")
    pieces = np.hypot(np.diff(x, append=x[0]), np.diff(y, append=y[0]))
    driven = np.cumsum(pieces) - pieces
    corners = {}
    for corner in circuit["corners"]:
        cx, cy = (corner["trackPosition"][axis] / 10 for axis in "xy")
        nearest = int(np.argmin(np.hypot(x - cx, y - cy)))
        # Bei "9a" und "9b" zählt die erste.
        share = float(driven[nearest] / pieces.sum())
        corners.setdefault(int(corner["number"]), Corner(cx, cy, share))
    return corners


def _utc_offset(text: str) -> int:
    """"-05:00:00" -> -18000"""
    hours, minutes, *_ = (int(part) for part in text.lstrip("+-").split(":"))
    return (-1 if text.startswith("-") else 1) * (hours * 3600 + minutes * 60)


def _timestamp(iso: str) -> float:
    # Python 3.10 versteht weder "Z" noch Sekundenbruchteile beliebiger Länge.
    iso = iso.replace("Z", "+00:00")
    if "." in iso:
        head, rest = iso.split(".", 1)
        digits = rest[: len(rest) - len(rest.lstrip("0123456789"))]
        iso = f"{head}.{digits[:6].ljust(6, '0')}{rest[len(digits):]}"
    return datetime.fromisoformat(iso).timestamp()


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


def _tidy_name(name: str) -> str:
    """"Max VERSTAPPEN" -> "Max Verstappen"."""
    return " ".join(w.capitalize() if len(w) > 1 and w.isupper() else w for w in name.split())
