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

from f1_replay.moments import find_moments
from f1_replay.replay import Pick, TimedLap, build_replay, build_track, selectable, timed_laps
from f1_replay.sources.base import DataSource, SourceError

STATIC_DIR = Path(__file__).parent / "static"


def create_app(source: DataSource) -> FastAPI:
    app = FastAPI(title="F1 Replay", docs_url=None, redoc_url=None)
    # Unter Windows kann die Registry .js als text/plain führen. Module lädt der
    # Browser dann nicht.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")

    @lru_cache(maxsize=16)
    def track_of(race_id: str):
        return build_track(source, race_id, source.laps(race_id))

    def laps_of(race_id: str) -> dict[int, dict[int, TimedLap]]:
        by_driver: dict[int, list] = {}
        for lap in source.laps(race_id):
            by_driver.setdefault(lap.driver, []).append(lap)
        return {driver: timed_laps(laps) for driver, laps in by_driver.items()}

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

    @app.get("/api/races")
    def races(year: int) -> list[dict]:
        return [asdict(race) for race in source.races(year)]

    @app.get("/api/races/{race_id}/drivers")
    def drivers(race_id: int) -> list[dict]:
        laps = laps_of(str(race_id))
        result = []
        for driver in source.drivers(str(race_id)):
            own = laps.get(driver.number)
            if not own:
                continue  # nicht gestartet
            result.append(
                {
                    **asdict(driver),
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

    @app.get("/api/races/{race_id}/moments")
    def moments(race_id: int) -> list[dict]:
        race = str(race_id)
        return find_moments(
            source.swaps(race),
            source.messages(race),
            laps_of(race),
            source.corners(race),
            {driver.number: driver.code for driver in source.drivers(race)},
        )

    @app.get("/api/replay")
    def replay(
        race: int, a: int, lap_a: int, b: int, lap_b: int, lead: Annotated[int, Query(ge=0, le=15)] = 0
    ) -> dict:
        if (a, lap_a) == (b, lap_b):
            raise HTTPException(422, "Wähle zwei verschiedene Fahrer oder zwei verschiedene Runden.")
        race_id = str(race)
        drivers_by_number = {d.number: d for d in source.drivers(race_id)}
        laps = laps_of(race_id)
        picks = []
        for number, lap in ((a, lap_a), (b, lap_b)):
            if number not in drivers_by_number or number not in laps:
                raise HTTPException(404, f"Startnummer {number} ist dieses Rennen nicht gefahren.")
            driver = drivers_by_number[number]
            if lap not in laps[number] or not selectable(laps[number][lap]):
                raise HTTPException(404, f"{driver.name} hat keine vollständige Runde {lap}.")
            picks.append(Pick(driver, laps[number], lap))
        return build_replay(source, race_id, track_of(race_id), *picks, lead=lead)

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
