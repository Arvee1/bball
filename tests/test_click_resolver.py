"""Direct tests of ``app.resolve_click_target`` and the state tooltips.

``test_click_handling.py`` drives the same code end-to-end through ``AppTest``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app  # noqa: E402  (import after sys.path setup)


def pin_position(abbr: str) -> dict:
    row = app.teams.set_index("abbreviation").loc[abbr]
    return {"lat": float(row["map_latitude"]), "lng": float(row["map_longitude"])}


def payload(position, state=None) -> dict:
    drawing = {"properties": {"name": state}} if state else None
    return {"last_object_clicked": position, "last_active_drawing": drawing}


SOMEWHERE = {"lat": 31.5, "lng": -100.2}


@pytest.mark.parametrize("abbr", sorted(app.abbr_to_id))
def test_every_pin_resolves_to_its_own_team(abbr):
    # Texas is a leftover from an earlier state click; the pin must still win.
    assert app.resolve_click_target(payload(pin_position(abbr), "Texas")) == app.abbr_to_id[abbr]


@pytest.mark.parametrize(
    "state, abbr",
    [("California", "LAL"), ("New York", "NYK"), ("Texas", "DAL"), ("Oregon", "POR")],
)
def test_state_resolves_to_its_primary_team(state, abbr):
    assert app.resolve_click_target(payload(SOMEWHERE, state)) == app.abbr_to_id[abbr]


@pytest.mark.parametrize("state", ["Alaska", "Wyoming", "Hawaii"])
def test_state_without_a_team_resolves_to_nothing(state):
    assert app.resolve_click_target(payload(SOMEWHERE, state)) is None


@pytest.mark.parametrize("empty", [None, {}, payload(None), payload(None, "Texas"), payload(SOMEWHERE)])
def test_payload_without_a_click_resolves_to_nothing(empty):
    assert app.resolve_click_target(empty) is None


def test_pin_radii_stay_small_enough_for_leaflet_to_report_the_pin_centre():
    assert max(app.PIN_RADIUS, app.PIN_RADIUS_SELECTED) <= 10


def test_state_tooltips():
    assert app.state_tooltip("Wyoming") == "Wyoming — no NBA team"
    assert app.state_tooltip("Oregon") == "Oregon — Portland Trail Blazers"
    texas = app.state_tooltip("Texas")
    assert texas.startswith("Texas — Dallas Mavericks")
    assert "Rockets" in texas and "Spurs" in texas
