"""The Play Ball mini-game: a retro 5-on-5 that runs entirely in the browser.

``engine.js`` holds the rules and computer players, ``screen.js`` the drawing and
controls, and ``index.html`` the page. ``game_html`` joins them with the teams.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent


def _player(name, fg, fg3, reb, ast, stl, blk) -> dict:
    return {"name": name, "fg": fg, "fg3": fg3, "reb": reb, "ast": ast, "stl": stl, "blk": blk}


# Approximate 1986-87 season averages, entered by hand; not part of the snapshot.
CLASSIC_TEAMS = [
    {
        "id": "LAL87", "group": "Classics", "name": "1987 Los Angeles Lakers", "abbr": "LAL '87",
        "color": "#fdb927", "trim": "#552583",
        "players": [
            _player("Magic Johnson", 0.522, 0.205, 6.3, 12.2, 1.7, 0.5),
            _player("Byron Scott", 0.489, 0.436, 3.5, 3.4, 1.5, 0.2),
            _player("James Worthy", 0.539, 0.15, 5.7, 2.8, 1.3, 1.0),
            _player("A.C. Green", 0.538, 0.15, 7.8, 1.1, 0.9, 1.0),
            _player("Kareem Abdul-Jabbar", 0.564, 0.15, 6.7, 2.6, 0.6, 1.2),
        ],
    },
    {
        "id": "BOS87", "group": "Classics", "name": "1987 Boston Celtics", "abbr": "BOS '87",
        "color": "#007a33", "trim": "#ffffff",
        "players": [
            _player("Dennis Johnson", 0.444, 0.15, 3.3, 7.5, 1.1, 0.5),
            _player("Danny Ainge", 0.486, 0.443, 3.4, 5.6, 1.4, 0.2),
            _player("Larry Bird", 0.525, 0.400, 9.2, 7.6, 1.8, 0.9),
            _player("Kevin McHale", 0.604, 0.15, 9.9, 2.6, 0.5, 2.2),
            _player("Robert Parish", 0.556, 0.15, 10.6, 2.2, 0.8, 1.8),
        ],
    },
]


def current_teams(teams: pd.DataFrame, players: pd.DataFrame) -> list[dict]:
    """Each team's five busiest regulars, ordered from ball handler to big man."""
    out = []
    for _, team in teams.sort_values("full_name").iterrows():
        roster = players[players["team_id"] == team["team_id"]]
        regulars = roster[roster["gp"] >= roster["gp"].max() * 0.4]
        if len(regulars) < 5:
            regulars = roster
        five = regulars.nlargest(5, "min")
        five = five.assign(size=five["reb"] + 2 * five["blk"] - five["ast"]).sort_values("size")
        out.append({
            "id": team["abbreviation"], "group": "This season", "name": team["full_name"],
            "abbr": team["abbreviation"], "color": team["primary_color"], "trim": "#ffffff",
            "players": [
                _player(p["player_name"], *(float(p[c]) for c in ("fg_pct", "fg3_pct", "reb", "ast", "stl", "blk")))
                for _, p in five.iterrows()
            ],
        })
    return out


def game_html(teams: pd.DataFrame, players: pd.DataFrame) -> str:
    # "<" is escaped so no name can close the script tag it is embedded in.
    data = json.dumps(CLASSIC_TEAMS + current_teams(teams, players)).replace("<", "\\u003c")
    html = (HERE / "index.html").read_text(encoding="utf-8")
    html = html.replace("__ENGINE__", (HERE / "engine.js").read_text(encoding="utf-8"))
    html = html.replace("__SCREEN__", (HERE / "screen.js").read_text(encoding="utf-8"))
    return html.replace("__TEAMS__", data)
