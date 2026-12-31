"""The committed schedule and the Games of the day section above the map."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest
import streamlit_folium
from streamlit.testing.v1 import AppTest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import app  # noqa: E402  (import after sys.path setup)

LAST_PLAYED = dt.date.fromisoformat(app.games["game_date"].max())


def test_schedule_agrees_with_the_results():
    played = app.games.merge(app.schedule, on="game_id", suffixes=("", "_sched"), validate="many_to_one")
    assert len(played) == len(app.games)
    assert (played["game_date"] == played["game_date_sched"]).all()
    home, away = played[played["site"] == "Home"], played[played["site"] == "Away"]
    assert (home["team_id"] == home["home_id"]).all()
    assert (away["team_id"] == away["away_id"]).all()


def test_neighbour_day_skips_days_without_games():
    first, last = app.GAME_DAYS[0], app.GAME_DAYS[-1]
    assert app.neighbour_day(first, -1) is None and app.neighbour_day(last, 1) is None
    gap = next(d for d in (first + dt.timedelta(n) for n in range(200)) if d not in app.GAME_DAYS)
    assert app.neighbour_day(gap, -1) < gap < app.neighbour_day(gap, 1)


@pytest.mark.parametrize("zone, expected", [
    (None, "7:30 pm ET"),
    ("America/New_York", "7:30 pm ET"),
    ("Australia/Brisbane", "7:30 pm ET (Sat 10:30 am your time)"),
    ("Not/AZone", "7:30 pm ET"),
])
def test_tipoff_is_shown_in_the_viewers_time(zone, expected):
    assert app.tipoff_label("2027-01-02T00:30:00Z", zone) == expected


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(streamlit_folium, "st_folium", lambda *a, **k: None)
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=30).run()
    assert not at.exception
    return at


def show(at, day):
    at.date_input[0].set_value(day).run()
    assert not at.exception


def box_buttons(at):
    return [b for b in at.button if b.label == "Box score"]


def button(at, label):
    return next(b for b in at.button if b.label == label)


def test_opens_on_today_above_the_map(at):
    assert at.date_input[0].value == app.nba_today()
    headings = [s.value for s in at.subheader]
    assert headings.index("Games of the day") < headings.index("Team map")


def test_a_previous_day_lists_its_results(at):
    show(at, LAST_PLAYED)
    slate = app.games_on(LAST_PLAYED)
    assert len(box_buttons(at)) == slate["home_pts"].notna().sum() > 0
    cards = " ".join(m.value for m in at.markdown)
    for _, g in slate.dropna(subset="home_pts").iterrows():
        assert f">{int(g['home_pts'])}<" in cards and f">{int(g['away_pts'])}<" in cards


def test_arrows_and_today_change_the_day(at):
    show(at, LAST_PLAYED)
    button(at, "← Previous").click().run()
    assert at.date_input[0].value == app.neighbour_day(LAST_PLAYED, -1)
    button(at, "Next →").click().run()
    assert at.date_input[0].value == LAST_PLAYED
    show(at, app.GAME_DAYS[0])
    button(at, "Today").click().run()
    assert at.date_input[0].value == app.nba_today()
    assert not at.exception


def test_box_score_opens_that_game(at):
    show(at, LAST_PLAYED)
    game = app.games_on(LAST_PLAYED).dropna(subset="home_pts").iloc[-1]
    next(b for b in box_buttons(at) if b.key == f"day_game_{game['game_id']}").click().run()
    assert not at.exception
    points = [d.value.iloc[0].tolist() for d in at.dataframe if "Stat" in d.value.columns]
    assert ["Points", str(int(game["home_pts"])), str(int(game["away_pts"]))] in points


def test_a_day_without_results_shows_the_matchups(at):
    show(at, app.GAME_DAYS[-1])
    slate = app.games_on(app.GAME_DAYS[-1])
    if slate["home_pts"].notna().any():
        pytest.skip("the season is over")
    assert not box_buttons(at)
    assert any("daily data update" in c.value for c in at.caption)


def test_a_day_without_games_says_so(at):
    first = app.GAME_DAYS[0]
    show(at, next(d for d in (first + dt.timedelta(n) for n in range(200)) if d not in app.GAME_DAYS))
    assert any("No games on this day" in i.value for i in at.info)
