import re
from itertools import combinations

import pytest

from f1_replay.liveries import SEASONS, TEAMS, livery

GRID_2026 = [
    "Alpine", "Aston Martin", "Audi", "Cadillac", "Ferrari", "Haas F1 Team", "McLaren",
    "Mercedes", "Racing Bulls", "Red Bull Racing", "Williams",
]


def test_every_livery_is_complete():
    for paint in [*TEAMS.values(), *SEASONS.values()]:
        assert all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in (paint.main, paint.second, paint.trim))
        assert paint.cover in ("main", "second")


def test_no_two_teams_of_a_season_look_the_same():
    cars = {team: livery(team, 2026, "#000000") for team in GRID_2026}
    for a, b in combinations(cars.values(), 2):
        assert (a.main, a.second) != (b.main, b.second)


def test_seasons_can_differ():
    assert livery("Mercedes", 2023, "").second != livery("Mercedes", 2026, "").second


@pytest.mark.parametrize(("official", "second"), [("#ffe000", "#1c1e20"), ("#202060", "#f4f5f5")])
def test_unknown_team_keeps_its_official_colour(official, second):
    paint = livery("Neues Team", 2030, official)
    assert (paint.main, paint.second) == (official, second)
