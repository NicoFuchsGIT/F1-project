from datetime import datetime, timedelta, timezone

import httpx
import pytest

from f1_replay.sources import openf1
from f1_replay.sources.base import SourceError
from f1_replay.sources.openf1 import BASE_URL, OpenF1Source

SESSION = {
    "session_key": 7,
    "meeting_key": 70,
    "circuit_short_name": "Monza",
    "session_name": "Race",
    "year": 2024,
    "date_start": "2024-09-01T13:00:00+00:00",
    "date_end": "2024-09-01T15:00:00+00:00",
    "is_cancelled": False,
}


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(openf1.time, "sleep", lambda _: None)

    def build(routes):
        requests = []

        def handler(request):
            endpoint = request.url.path.rsplit("/", 1)[-1]
            requests.append(request)
            answer = routes[endpoint]
            if callable(answer):
                answer = answer(request)
            return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

        client = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
        source = OpenF1Source(cache_dir=tmp_path, client=client, min_interval=0)
        source.requests = requests
        return source

    return build


def location(second, x, y):
    return {"date": f"2024-09-01T13:00:{second:06.3f}+00:00", "x": x, "y": y, "z": 800}


def test_only_finished_races_are_listed(make):
    soon = datetime.now(timezone.utc) + timedelta(days=1)
    later = {**SESSION, "session_key": 8, "date_start": soon.isoformat(), "date_end": soon.isoformat()}
    cancelled = {**SESSION, "session_key": 9, "is_cancelled": True}
    meetings = [{"meeting_key": 70, "meeting_name": "Italian Grand Prix"}]
    source = make({"sessions": [later, cancelled, SESSION], "meetings": meetings})
    assert [(r.id, r.name) for r in source.sessions(2024)] == [("7", "Italian Grand Prix")]


def test_weekend_has_race_sprint_and_qualifying_but_no_practice(make):
    names = ["Practice 1", "Sprint Qualifying", "Sprint", "Qualifying", "Race"]
    rows = [
        {**SESSION, "session_key": i, "session_name": name, "date_start": f"2024-09-01T1{i}:00:00Z"}
        for i, name in enumerate(names)
    ]
    source = make({"sessions": rows, "meetings": []})
    found = source.sessions(2024)
    assert [s.kind for s in found] == ["sprint-qualifying", "sprint", "qualifying", "race"]
    assert [s.qualifying for s in found] == [True, False, True, False]
    assert {s.weekend for s in found} == {"70"}


def test_practice_cannot_be_opened(make):
    practice = {**SESSION, "session_name": "Practice 1"}
    with pytest.raises(SourceError, match="kein Rennen"):
        make({"sessions": [practice], "meetings": []}).session("7")


def test_results_only_exist_for_qualifying(make):
    quali = {"driver_number": 1, "position": 1, "duration": [90.1, 89.5, None]}
    race = {"driver_number": 2, "position": 1, "duration": 5400.5}
    (result,) = make({"sessions": [SESSION], "session_result": [quali, race]}).results("7")
    assert (result.driver, result.position, result.times) == (1, 1, (90.1, 89.5, None))


def test_positions_are_metres_sorted_and_without_dropouts(make):
    rows = [location(i, 10 * i + 10, 20) for i in range(12)]
    rows += [rows[3], location(30, 0, 0), {**location(31, 1, 1), "x": None}]
    source = make({"sessions": [SESSION], "location": rows[::-1]})
    pos = source.positions("7", 16, 1725195600, 1725195660)
    assert pos.x.tolist() == [i + 1.0 for i in range(12)]
    assert pos.z.tolist() == [80.0] * 12
    assert (pos.t[1:] > pos.t[:-1]).all()


def test_time_window_is_sent_in_openf1_syntax(make):
    source = make({"sessions": [SESSION], "location": [location(i, i + 1, 1) for i in range(12)]})
    source.positions("7", 16, 1725195600.5, 1725195660)
    query = source.requests[-1].url.query.decode()
    assert "date%3E=2024-09-01T13:00:00.500" in query
    assert "date%3C=2024-09-01T13:01:00.000" in query


def test_stuck_readings_are_dropped_but_standstill_is_kept(make):
    def reading(second, speed, rpm):
        date = f"2024-09-01T13:00:{second:06.3f}+00:00"
        return {"date": date, "speed": speed, "rpm": rpm, "throttle": 0, "brake": 100, "n_gear": 4}

    braking = [reading(i * 0.25, 300 - 10 * i, 11000 - i) for i in range(12)]
    stuck = [reading(3.0 + i * 0.25, 190, 10989) for i in range(3)]
    stopped = [reading(4.0 + i * 0.25, 0, 5000) for i in range(3)]
    source = make({"sessions": [SESSION], "car_data": braking + stuck + stopped})
    speed = source.car_data("7", 16, 1725195600, 1725195660).speed.tolist()
    assert speed == [300 - 10 * i for i in range(12)] + [0, 0, 0]


@pytest.mark.parametrize(
    ("raw", "expected"), [((0, 8, 12, 14), [0, 0, 1, 1]), ((None,) * 4, None)]
)
def test_drs_is_open_closed_or_unknown(make, raw, expected):
    rows = [
        {"date": f"2024-09-01T13:00:{i:06.3f}+00:00", "speed": 200 + i, "rpm": 11000 + i,
         "throttle": 100, "brake": 0, "n_gear": 7, "drs": raw[i % 4]}
        for i in range(12)
    ]
    drs = make({"sessions": [SESSION], "car_data": rows}).car_data("7", 16, 1725195600, 1725195660).drs
    assert drs is None if expected is None else drs.tolist() == expected * 3


def test_no_samples_gives_a_readable_error(make):
    source = make({"sessions": [SESSION], "location": httpx.Response(404, json={"detail": "none"})})
    with pytest.raises(SourceError, match="andere Runde"):
        source.positions("7", 16, 0, 1)


def test_laps_know_their_tyres(make):
    lap = {
        "driver_number": 16, "lap_number": 17, "date_start": "2024-09-01T13:30:00+00:00",
        "lap_duration": 84.2, "duration_sector_1": 27.0, "duration_sector_2": 28.0,
        "duration_sector_3": 29.2, "is_pit_out_lap": False,
    }
    stint = {"driver_number": 16, "lap_start": 16, "lap_end": 53, "compound": "HARD", "tyre_age_at_start": 3}
    source = make({"sessions": [SESSION], "laps": [lap, {**lap, "date_start": None}], "stints": [stint]})
    (result,) = source.laps("7")
    assert (result.compound, result.tyre_age) == ("HARD", 5)


def test_old_races_come_from_the_cache(make, tmp_path):
    source = make({"sessions": [SESSION], "drivers": [_driver()]})
    source.drivers("7")
    count = len(source.requests)
    assert source.drivers("7")[0].name == "Charles Leclerc"
    assert len(source.requests) == count

    for file in tmp_path.glob("drivers-*"):
        file.write_bytes(b"kaputt")
    assert source.drivers("7")[0].code == "LEC"
    assert len(source.requests) == count + 1


def test_throttling_is_retried(make):
    answers = iter([httpx.Response(429), httpx.Response(429), httpx.Response(200, json=[_driver()])])
    source = make({"sessions": [SESSION], "drivers": lambda _: next(answers)})
    assert source.drivers("7")[0].code == "LEC"


@pytest.mark.parametrize(("status", "text"), [(401, "live"), (429, "drosselt"), (500, "Fehler 500")])
def test_failures_are_explained(make, status, text):
    source = make({"sessions": [SESSION], "drivers": lambda _: httpx.Response(status)})
    with pytest.raises(SourceError, match=text):
        source.drivers("7")


def test_no_connection_is_explained(make):
    def fail(request):
        raise httpx.ConnectError("offline", request=request)

    with pytest.raises(SourceError, match="Internetverbindung"):
        make({"sessions": fail}).sessions(2024)


@pytest.mark.parametrize("text", ["2024-09-01T13:00:00.5+00:00", "2024-09-01T13:00:00.500000Z"])
def test_timestamps(text):
    assert openf1._timestamp(text) == 1725195600.5


def _driver():
    return {
        "driver_number": 16, "name_acronym": "LEC", "full_name": "Charles LECLERC",
        "broadcast_name": "C LECLERC", "team_name": "Ferrari", "team_colour": "E8002D",
    }


def test_messages_carry_the_time_of_the_incident(make):
    def message(date, text):
        return {"date": date, "lap_number": 3, "message": text}

    rows = [
        message("2024-09-01T13:09:06+00:00", "CAR 3 NOTED (15:04:12)"),
        message("2024-09-01T13:10:00+00:00", "CAR 3 NOTED (15:04::12)"),
        message("2024-09-01T13:08:00+00:00", "CAR 3 NOTED"),
        message("2024-09-01T22:01:00+00:00", "CAR 3 NOTED (23:59:00)"),
    ]
    source = make({"sessions": [{**SESSION, "gmt_offset": "02:00:00"}], "race_control": rows})
    messages = source.messages("7")
    assert [m.incident and m.t - m.incident for m in messages] == [None, 294, 348, 120]


def test_corners_come_from_the_circuit_map_or_stay_empty(make):
    square = {
        "x": [0, 1000, 1000, 0],
        "y": [0, 0, 1000, 1000],
        "corners": [{"number": 1, "trackPosition": {"x": 990, "y": 10}}],
    }
    session = {**SESSION, "year": 2024}
    url = "https://api.multiviewer.app/api/v1/circuits/39/2024"
    meetings = [{"meeting_key": 70, "circuit_info_url": url}]
    source = make({"sessions": [session], "meetings": meetings, "2024": square})
    for _ in range(2):
        corner = source.corners("7")[1]
    assert (corner.x, corner.y, corner.share) == (99, 1, 0.25)
    assert sum(r.url.host == "api.multiviewer.app" for r in source.requests) == 1, "danach aus dem Cache"


@pytest.mark.parametrize("answer", [httpx.Response(404), httpx.Response(500), {"corners": None}])
def test_missing_circuit_map_is_no_error(make, answer):
    meetings = [{"meeting_key": 70, "circuit_info_url": "https://api.multiviewer.app/x/2024"}]
    source = make({"sessions": [{**SESSION, "year": 2024}], "meetings": meetings, "2024": answer})
    assert source.corners("7") == {}
