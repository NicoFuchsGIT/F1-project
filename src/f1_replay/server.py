"""HTTP-Schnittstelle und Auslieferung der Oberfläche."""

from __future__ import annotations

import mimetypes
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from f1_replay.liveries import livery
from f1_replay.moments import find_moments
from f1_replay.qualifying import Standing, classify
from f1_replay.replay import Pick, TimedLap, build_replay, build_track, selectable, timed_laps
from f1_replay.sources.base import DataSource, Driver, Session, SourceError

STATIC_DIR = Path(__file__).parent / "static"


def describe(driver: Driver, session: Session) -> dict:
    return {
        "number": driver.number,
        "code": driver.code,
        "name": driver.name,
        "team": driver.team,
        "livery": asdict(livery(driver.team, session.year, driver.team_color)),
    }


def create_app(source: DataSource) -> FastAPI:
    app = FastAPI(title="F1 Replay", docs_url=None, redoc_url=None)
    # Unter Windows kann die Registry .js als text/plain führen. Module lädt der
    # Browser dann nicht.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")

    @lru_cache(maxsize=16)
    def track_of(session_id: str):
        return build_track(source, session_id, source.laps(session_id))

    def laps_of(session_id: str) -> dict[int, dict[int, TimedLap]]:
        by_driver: dict[int, list] = {}
        for lap in source.laps(session_id):
            by_driver.setdefault(lap.driver, []).append(lap)
        return {driver: timed_laps(laps) for driver, laps in by_driver.items()}

    def standings_of(session_id: str) -> dict[int, Standing]:
        return classify(
            laps_of(session_id), source.messages(session_id), source.results(session_id)
        )

    @app.middleware("http")
    async def always_ask(request: Request, call_next):
        # Sonst mischt der Browser nach einem Update alte und neue Skripte.
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(SourceError)
    def source_error(_: Request, exc: SourceError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=502)

    @app.get("/api/seasons")
    def seasons() -> list[int]:
        return source.seasons()

    @app.get("/api/sessions")
    def sessions(year: int) -> list[dict]:
        return [asdict(session) for session in source.sessions(year)]

    @app.get("/api/sessions/{session_id}/drivers")
    def drivers(session_id: int) -> list[dict]:
        session = source.session(str(session_id))
        if session.qualifying:
            return qualifiers(session)
        laps = laps_of(session.id)
        result = []
        for driver in source.drivers(session.id):
            own = laps.get(driver.number)
            if not own:
                continue  # nicht gestartet
            result.append(
                {
                    **describe(driver, session),
                    "laps": [
                        {
                            "number": n,
                            "time": round(timed.duration, 3),
                            "compound": timed.lap.compound,
                            "pitOut": timed.lap.pit_out,
                            "pitIn": n + 1 in own and own[n + 1].lap.pit_out,
                        }
                        for n, timed in own.items()
                        if selectable(timed)
                    ],
                }
            )
        # Zielreihenfolge auf der Strecke: mehr Runden zuerst, dann wer früher da war.
        return sorted(
            result, key=lambda d: (-max(laps[d["number"]]), list(laps[d["number"]].values())[-1].end)
        )

    def qualifiers(session: Session) -> list[dict]:
        """Wie ``drivers``, aber in der Reihenfolge des Ergebnisses und nur schnelle Runden."""
        laps = laps_of(session.id)
        known = {driver.number: driver for driver in source.drivers(session.id)}
        return [
            {
                **describe(known[number], session),
                "position": standing.position,
                "best": [best and asdict(best) for best in standing.best],
                "laps": [
                    {
                        "number": n,
                        "time": round(laps[number][n].duration, 3),
                        "compound": laps[number][n].lap.compound,
                        **asdict(attempt),
                    }
                    for n, attempt in standing.attempts.items()
                ],
            }
            for number, standing in standings_of(session.id).items()
            if number in known and standing.attempts
        ]

    @app.get("/api/sessions/{session_id}/moments")
    def moments(session_id: int) -> list[dict]:
        race = str(session_id)
        return find_moments(
            source.swaps(race),
            source.messages(race),
            laps_of(race),
            source.corners(race),
            {driver.number: driver.code for driver in source.drivers(race)},
        )

    @app.get("/api/replay")
    def replay(
        session: int,
        a: int,
        lap_a: int,
        b: int,
        lap_b: int,
        lead: Annotated[int, Query(ge=0, le=15)] = 0,
    ) -> dict:
        if (a, lap_a) == (b, lap_b):
            raise HTTPException(422, "Wähle zwei verschiedene Fahrer oder zwei verschiedene Runden.")
        info = source.session(str(session))
        session_id = info.id
        drivers_by_number = {d.number: d for d in source.drivers(session_id)}
        laps = laps_of(session_id)
        picks = []
        for number, lap in ((a, lap_a), (b, lap_b)):
            if number not in drivers_by_number or number not in laps:
                raise HTTPException(404, f"Startnummer {number} ist hier nicht gefahren.")
            driver = drivers_by_number[number]
            if lap not in laps[number] or not selectable(laps[number][lap]):
                raise HTTPException(404, f"{driver.name} hat keine vollständige Runde {lap}.")
            picks.append(Pick(driver, laps[number], lap))
        result = build_replay(
            source, session_id, track_of(session_id), *picks, lead=lead, alone=info.qualifying
        )
        standings = standings_of(session_id) if info.qualifying else {}
        for car, pick in zip(result["cars"], picks):
            car["livery"] = describe(pick.driver, info)["livery"]
            attempt = standings and standings[pick.driver.number].attempts.get(pick.number)
            car["phase"] = attempt.phase if attempt else None
            car["deleted"] = bool(attempt and attempt.deleted)
        return result

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
