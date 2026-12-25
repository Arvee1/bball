"""Direct tests of the app's click-resolution handler.

``app.resolve_click_target`` is the app's real click handler (the script's click
block is a thin wrapper around it), so exercising it directly is testing the
handler — not asserting on source text. These lock down the payload semantics
and the de-duplication contract; ``test_click_handling.py`` drives the same code
end-to-end through ``AppTest``.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import app  # noqa: E402  (import after sys.path setup)

DATA = REPO / "data"


def _load_teams() -> dict[str, dict]:
    with (DATA / "nba_teams.csv").open() as fh:
        return {r["abbreviation"]: r for r in csv.DictReader(fh)}


TEAMS = _load_teams()
LAL = int(TEAMS["LAL"]["team_id"])
NYK = int(TEAMS["NYK"]["team_id"])
DAL = int(TEAMS["DAL"]["team_id"])


def pt(abbr: str) -> str:
    r = TEAMS[abbr]
    return f"{r['abbreviation']} · {r['full_name']} — {r['arena']}, {r['city']}, {r['state']}"


def pin(abbr: str, drawing=None) -> dict:
    return {"last_object_clicked_tooltip": pt(abbr), "last_active_drawing": drawing}


def poly(state: str, tooltip=None) -> dict:
    return {
        "last_object_clicked_tooltip": tooltip,
        "last_active_drawing": {"properties": {"name": state}},
    }


# (a) a pin click names its own team via the tooltip -------------------------

def test_pin_click_resolves_to_its_team():
    assert app.resolve_click_target(pin("LAL")) == (LAL, f"tip:{pt('LAL')}")


def test_pin_click_ignores_a_leftover_nameless_drawing():
    # a pin's own GeoJSON is a Point with no properties.name
    payload = pin("LAL", drawing={"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [0, 0]}})
    assert app.resolve_click_target(payload)[0] == LAL


# (b)/(c) a polygon click names its state via the drawing --------------------

def test_polygon_click_california():
    assert app.resolve_click_target(poly("California")) == (LAL, "state:California")


def test_polygon_click_new_york():
    assert app.resolve_click_target(poly("New York")) == (NYK, "state:New York")


def test_polygon_click_texas():
    assert app.resolve_click_target(poly("Texas")) == (DAL, "state:Texas")


# the exact broken trace: a polygon click whose tooltip is still the last pin's

def test_polygon_click_with_stale_pin_tooltip_uses_the_drawing():
    payload = poly("Texas", tooltip=pt("LAL"))
    assert app.resolve_click_target(payload, prev_tooltip=pt("LAL"), prev_state=None) == (
        DAL,
        "state:Texas",
    )


def test_pin_click_with_stale_polygon_drawing_uses_the_tooltip():
    payload = pin("LAL", drawing={"properties": {"name": "Texas"}})
    assert app.resolve_click_target(payload, prev_tooltip=pt("LAC"), prev_state="Texas")[0] == LAL


# (d) a state with no NBA team resolves to nothing ---------------------------

@pytest.mark.parametrize("state", ["Alaska", "Wyoming", "Hawaii"])
def test_no_team_state_is_a_noop(state):
    assert app.resolve_click_target(poly(state)) == (None, None)


def test_empty_payload_is_a_noop():
    assert app.resolve_click_target(None) == (None, None)
    assert app.resolve_click_target({}) == (None, None)


# (e) re-clicking the same target does not re-trigger ------------------------

def test_repeat_pin_click_yields_the_same_signature():
    p = pin("LAL")
    target, sig = app.resolve_click_target(p)
    assert (target, sig) == (LAL, f"tip:{pt('LAL')}")
    # second delivery of the identical payload, seen against the remembered
    # values from the first, must resolve to the *same* signature so the
    # caller's guard skips it.
    target2, sig2 = app.resolve_click_target(p, prev_tooltip=pt("LAL"), prev_state=None)
    assert sig2 == sig


def test_repeat_polygon_click_resolves_to_nothing():
    p = poly("California")
    assert app.resolve_click_target(p) == (LAL, "state:California")
    # the state is not "fresh" the second time, and there is no tooltip to fall
    # back on, so the handler returns nothing and the caller does nothing.
    assert app.resolve_click_target(p, prev_tooltip=None, prev_state="California") == (None, None)
