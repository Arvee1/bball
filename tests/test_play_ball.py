"""The Play Ball game: its sidebar button, its team data and its rules engine."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import streamlit_folium
from streamlit.testing.v1 import AppTest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import app  # noqa: E402  (import after sys.path setup)
from game import CLASSIC_TEAMS, current_teams, game_html  # noqa: E402


def button(at, text):
    return next(b for b in at.sidebar.button if text in b.label)


def test_button_opens_the_game_and_returns_to_the_same_team(monkeypatch):
    monkeypatch.setattr(streamlit_folium, "st_folium", lambda *a, **k: None)
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=30).run()
    den = int(app.abbr_to_id["DEN"])
    at.sidebar.selectbox[0].set_value(den).run()
    button(at, "Play ball").click().run()
    assert not at.exception
    assert [t.value for t in at.title if t.value == "Play ball!"]
    assert not at.dataframe  # the stats page is out of the way
    button(at, "Back").click().run()
    assert not at.exception
    assert at.session_state["selected_team_id"] == den
    assert at.dataframe


def test_every_team_fields_five_rated_players():
    teams = CLASSIC_TEAMS + current_teams(app.teams, app.players)
    assert len({t["id"] for t in teams}) == len(teams) == 32
    for team in teams:
        assert len({p["name"] for p in team["players"]}) == 5
        for p in team["players"]:
            assert all(v == v and v >= 0 for k, v in p.items() if k != "name"), p


def test_page_is_complete():
    html = game_html(app.teams, app.players)
    assert not re.search("__(TEAMS|ENGINE|SCREEN)__", html)
    data = re.search(r'<script id="teams" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert [t["id"] for t in json.loads(data)][:2] == ["LAL87", "BOS87"]


SIMULATE = """
const { Game } = require(process.argv[1]);
const teams = JSON.parse(process.argv[2]);
let seed = 42; const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const results = [];
for (let n = 0; n < 10; n++) {
  const g = new Game(teams, { auto: true, random, quarterLength: 120 });
  for (let i = 0; g.phase !== "over" && i < 200000; i++) {
    g.step(1 / 60, {}); g.events = [];
    if (g.phase === "break") g.nextQuarter();
  }
  const points = [0, 1].map((t) => g.side(t).reduce((sum, p) => sum + p.stats.pts, 0));
  results.push({ phase: g.phase, score: g.score, points });
}
console.log(JSON.stringify(results));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_simulated_games_finish_with_sensible_scores():
    run = subprocess.run(
        ["node", "-e", SIMULATE, str(REPO / "game" / "engine.js"), json.dumps(CLASSIC_TEAMS)],
        capture_output=True, text=True, timeout=60, check=True,
    )
    for game in json.loads(run.stdout):
        assert game["phase"] == "over"
        assert game["score"] == game["points"]
        assert game["score"][0] != game["score"][1]
        assert all(10 < s < 90 for s in game["score"])
