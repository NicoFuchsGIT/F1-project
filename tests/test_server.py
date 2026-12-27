import mimetypes

import pytest
from fastapi.testclient import TestClient

from f1_replay.server import create_app
from f1_replay.sources.base import SourceError


@pytest.fixture(scope="module")
def client(race):
    return TestClient(create_app(race))


def test_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "F1 Replay" in response.text


def test_drivers_in_finishing_order_with_their_laps(client):
    drivers = client.get("/api/races/1/drivers").json()
    assert [d["code"] for d in drivers] == ["AAA", "BBB"], "ohne Runden kein Eintrag"
    pit = {lap["number"]: (lap["pitIn"], lap["pitOut"]) for lap in drivers[1]["laps"]}
    assert (pit[4], pit[5], pit[6]) == ((False, False), (True, False), (False, True))


def test_replay(client):
    body = client.get("/api/replay?race=1&a=1&lap_a=4&b=2&lap_b=4").json()
    assert [c["code"] for c in body["cars"]] == ["AAA", "BBB"]
    assert body["race"] is not None


@pytest.mark.parametrize(
    ("query", "status", "text"),
    [
        ("a=1&lap_a=4&b=1&lap_b=4", 422, "zwei verschiedene"),
        ("a=1&lap_a=99&b=2&lap_b=4", 404, "Anna Alt hat keine vollständige Runde 99"),
        ("a=1&lap_a=4&b=3&lap_b=4", 404, "Startnummer 3"),
    ],
)
def test_impossible_choices_are_explained(client, query, status, text):
    response = client.get(f"/api/replay?race=1&{query}")
    assert response.status_code == status
    assert text in response.json()["detail"]


def test_source_failure_reaches_the_user(race):
    class Broken(type(race)):
        def __init__(self):
            pass

        def races(self, year):
            raise SourceError("OpenF1 ist nicht erreichbar.")

    response = TestClient(create_app(Broken())).get("/api/races?year=2024")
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
