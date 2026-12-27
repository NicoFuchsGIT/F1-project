import json
import mimetypes
import re
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient

from f1_replay.server import create_app
from f1_replay.sources.base import Result, Session, SourceError


@pytest.fixture(scope="module")
def client(race):
    return TestClient(create_app(race))


def test_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "F1 Replay" in response.text


def test_browser_checks_for_updated_scripts(client):
    first = client.get("/app.js")
    assert first.headers["cache-control"] == "no-cache"
    again = client.get("/app.js", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304, "unveränderte Dateien nicht neu übertragen"


def test_every_script_import_is_served(client):
    # three.js liegt im Projekt. Fehlt eine Datei, bliebe die 3D-Ansicht leer.
    names = json.loads(re.search(r'importmap">(.*?)</script>', client.get("/").text)[1])["imports"]
    pending, seen = ["/app.js"], set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        response = client.get(path)
        assert response.status_code == 200, path
        code = re.sub(r"/\*.*?\*/", "", response.text, flags=re.DOTALL)
        for name in re.findall(r"""(?:from\s+|import\()["']([^"']+)["']""", code):
            pending.append(urljoin(path if name not in names else "/", names.get(name, name)))
    assert "/vendor/three/three.core.js" in seen


def test_drivers_in_finishing_order_with_their_laps(client):
    drivers = client.get("/api/sessions/1/drivers").json()
    assert [d["code"] for d in drivers] == ["AAA", "BBB"], "ohne Runden kein Eintrag"
    pit = {lap["number"]: (lap["pitIn"], lap["pitOut"]) for lap in drivers[1]["laps"]}
    assert (pit[4], pit[5], pit[6]) == ((False, False), (True, False), (False, True))


def test_replay(client):
    body = client.get("/api/replay?session=1&a=1&lap_a=4&b=2&lap_b=4").json()
    assert [c["code"] for c in body["cars"]] == ["AAA", "BBB"]
    assert body["race"] is not None


@pytest.fixture(scope="module")
def qualifying(race):
    """Dieselben Fahrten, aber als Qualifying gewertet."""

    class Qualifying(type(race)):
        def __init__(self):
            self.__dict__.update(race.__dict__)

        def session(self, session_id):
            return Session("1", 2024, "Testrennen", "Acht", "", kind="qualifying")

        def messages(self, session_id):
            return []

        def results(self, session_id):
            best = {d: min(x.duration for x in self._laps if x.driver == d) for d in (1, 2)}
            return [Result(2, 1, (best[2], None, None)), Result(1, 2, (best[1], None, None))]

    return TestClient(create_app(Qualifying()))


def test_qualifying_is_listed_by_result(qualifying):
    drivers = qualifying.get("/api/sessions/1/drivers").json()
    assert [(d["code"], d["position"]) for d in drivers] == [("BBB", 1), ("AAA", 2)]
    best = drivers[0]["best"][0]
    assert best["time"] == min(lap["time"] for lap in drivers[0]["laps"])
    assert best["lap"] in [lap["number"] for lap in drivers[0]["laps"]]
    assert drivers[0]["best"][1:] == [None, None]


def test_qualifying_has_no_race_mode(qualifying):
    body = qualifying.get("/api/replay?session=1&a=1&lap_a=4&b=2&lap_b=4").json()
    assert body["race"] is None
    assert [car["phase"] for car in body["cars"]] == [1, 1]
    difference = body["cars"][1]["lapTime"] - body["cars"][0]["lapTime"]
    assert body["ghost"]["gap"][-1] == pytest.approx(difference, abs=0.002)


def test_cars_wear_their_team_colours(client):
    drivers = client.get("/api/sessions/1/drivers").json()
    body = client.get("/api/replay?session=1&a=1&lap_a=4&b=2&lap_b=4").json()
    assert [car["livery"]["main"] for car in body["cars"]] == ["#ff0000", "#0000ff"]
    assert [d["livery"] for d in drivers] == [car["livery"] for car in body["cars"]]


def test_moments_can_be_opened_as_replay(client):
    (moment,) = client.get("/api/sessions/1/moments").json()
    assert (moment["kind"], moment["codes"], moment["outcome"]) == ("incident", ["AAA", "BBB"], "notiert")
    (a, b), lap = moment["cars"], moment["lap"]
    body = client.get(f"/api/replay?session=1&a={a}&lap_a={lap}&b={b}&lap_b={lap}&lead=8").json()
    assert body["race"]["start"] == -8
    assert 0 < moment["at"] < body["race"]["duration"]


@pytest.mark.parametrize(
    ("query", "status", "text"),
    [
        ("a=1&lap_a=4&b=1&lap_b=4", 422, "zwei verschiedene"),
        ("a=1&lap_a=99&b=2&lap_b=4", 404, "Anna Alt hat keine vollständige Runde 99"),
        ("a=1&lap_a=4&b=3&lap_b=4", 404, "Startnummer 3"),
    ],
)
def test_impossible_choices_are_explained(client, query, status, text):
    response = client.get(f"/api/replay?session=1&{query}")
    assert response.status_code == status
    assert text in response.json()["detail"]


def test_source_failure_reaches_the_user(race):
    class Broken(type(race)):
        def __init__(self):
            pass

        def sessions(self, year):
            raise SourceError("OpenF1 ist nicht erreichbar.")

    response = TestClient(create_app(Broken())).get("/api/sessions?year=2024")
    assert (response.status_code, response.json()["detail"]) == (502, "OpenF1 ist nicht erreichbar.")


def test_scripts_load_despite_wrong_windows_registry(race):
    # Unter Windows liest Python Dateitypen aus der Registry. Steht dort text/plain
    # für .js, verweigert der Browser das Skript und die Seite bleibt leer.
    before = mimetypes.guess_type("app.js")[0]
    mimetypes.add_type("text/plain", ".js")
    try:
        response = TestClient(create_app(race)).get("/app.js")
    finally:
        mimetypes.add_type(before, ".js")
    assert response.headers["content-type"].startswith("text/javascript")
