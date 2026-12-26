"""The committed games data and the Games section of the team page."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import streamlit_folium
from streamlit.testing.v1 import AppTest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import app  # noqa: E402  (import after sys.path setup)


@pytest.mark.parametrize("abbr", sorted(app.abbr_to_id))
def test_games_add_up_to_the_team_record(abbr):
    team = app.id_to_row[int(app.abbr_to_id[abbr])]
    games = app.games_for_team(int(team["team_id"]))
    assert (games["result"] == "W").sum() == team["wins"]
    assert (games["result"] == "L").sum() == team["losses"]


def test_both_sides_of_every_game_agree():
    for team_id in app.id_to_row:
        games = app.games_for_team(team_id)
        assert (games["opponent_id"] != team_id).all()
        assert ((games["pts"] > games["pts_opp"]) == (games["result"] == "W")).all()
    sites = app.games.groupby("game_id")["site"].agg(lambda s: tuple(sorted(s)))
    assert set(sites) <= {("Away", "Home"), ("Neutral", "Neutral")}


def test_points_match_the_shots_made():
    g = app.games
    assert (g["pts"] == 2 * g["fgm"] + g["fg3m"] + g["ftm"]).all()


def test_overtime_labels():
    assert [app.overtime_label(n) for n in (0, 1, 2)] == ["", "OT", "2OT"]


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(streamlit_folium, "st_folium", lambda *a, **k: None)
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=30).run()
    assert not at.exception
    return at


def box(at, label):
    return next(b for b in at.selectbox if b.label == label)


def table(at, column):
    return next(d.value for d in at.dataframe if column in d.value.columns)


def test_filters_narrow_the_results(at):
    everything = table(at, "Margin")
    box(at, "Home or away").set_value("Home")
    box(at, "Result").set_value("Wins").run()
    assert not at.exception
    shown = table(at, "Margin")
    assert 0 < len(shown) < len(everything)
    assert set(shown["Site"]) == {"Home"} and set(shown["Result"]) == {"W"}
    # the picked game must be one of the games still listed
    assert len(box(at, "Game details").options) == len(shown)


def test_picking_a_game_shows_its_box_score(at):
    row = app.games_for_team(int(at.session_state["selected_team_id"])).iloc[3]
    box(at, "Game details").set_value(int(row["game_id"])).run()
    assert not at.exception
    points = table(at, "Stat").iloc[0].tolist()
    assert points == ["Points", str(row["pts"]), str(row["pts_opp"])]


def test_filters_with_no_games_say_so(at):
    games = app.games_for_team(int(at.session_state["selected_team_id"]))
    swept = next(o for o, g in games.groupby("opponent") if set(g["result"]) == {"W"})
    box(at, "Opponent").set_value(swept)
    box(at, "Result").set_value("Losses").run()
    assert not at.exception
    assert any("No games match" in i.value for i in at.info)


def test_switching_team_shows_that_teams_games(at):
    box(at, "Result").set_value("Wins").run()
    at.sidebar.selectbox[0].set_value(int(app.abbr_to_id["DEN"])).run()
    assert not at.exception
    assert box(at, "Result").value == "All"
    assert len(table(at, "Margin")) == app.id_to_row[int(app.abbr_to_id["DEN"])]["gp"]
