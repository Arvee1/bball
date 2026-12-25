"""Click-handling regression tests for the NBA stats map.

These drive the app's *real* click handler through ``AppTest`` and feed it the
payloads ``streamlit-folium`` 0.29.0 actually produces. The point of the fix is
that a state polygon click only ever shows up in ``last_active_drawing`` — a
folium ``GeoJson`` tooltip is not propagated by ``onLayerClick`` — so a test
that only simulates a tooltip for a polygon click (as an earlier review did)
does not exercise the fixed path.

The two real shapes:
  * team pin  -> ``last_object_clicked_tooltip`` set, ``last_active_drawing``
                 is ``None`` or the pin's own (nameless) ``Point`` feature.
  * state poly-> ``last_active_drawing`` set with ``properties.name``; the
                 tooltip is ``None`` or still the previous pin's (stale) label.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
import streamlit_folium
from streamlit.testing.v1 import AppTest

REPO = Path(__file__).resolve().parents[1]
APP = str(REPO / "app.py")
DATA = REPO / "data"


def _load_teams() -> dict[str, dict]:
    with (DATA / "nba_teams.csv").open() as fh:
        return {r["abbreviation"]: r for r in csv.DictReader(fh)}


TEAMS = _load_teams()
BY_ABBR = {r["abbreviation"]: int(r["team_id"]) for r in TEAMS.values()}
LAL = BY_ABBR["LAL"]
NYK = BY_ABBR["NYK"]
DAL = BY_ABBR["DAL"]
LAC = BY_ABBR["LAC"]
# The app's default selection is the first row of the committed CSV.
DEFAULT_TEAM = int(next(iter(TEAMS.values()))["team_id"])


def pin_tooltip(abbr: str) -> str:
    """Reproduce MARKER_TOOLTIP exactly (the payload a pin click returns)."""
    r = TEAMS[abbr]
    return f"{r['abbreviation']} · {r['full_name']} — {r['arena']}, {r['city']}, {r['state']}"


def pin_payload(abbr: str, *, stale_drawing=None) -> dict:
    """A pin click. ``stale_drawing`` mimics a leftover polygon from before."""
    return {
        "last_object_clicked_tooltip": pin_tooltip(abbr),
        "last_active_drawing": stale_drawing,
        "last_clicked": {"lat": 0.0, "lng": 0.0},
    }


def state_payload(state: str, *, stale_tooltip=None) -> dict:
    """A state polygon click.

    ``stale_tooltip`` models the real trace: clicking a polygon after a pin
    leaves the previous pin tooltip in place.
    """
    return {
        "last_object_clicked_tooltip": stale_tooltip,
        "last_active_drawing": {"properties": {"name": state}},
        "last_clicked": {"lat": 0.0, "lng": 0.0},
    }


class _FakeFolium:
    """Stands in for ``st_folium`` and returns whatever payload we set."""

    def __init__(self) -> None:
        self.payload = None
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return self.payload


@pytest.fixture
def app(monkeypatch):
    """AppTest with ``st_folium`` swapped for a payload-controlled stub."""
    fake = _FakeFolium()
    monkeypatch.setattr(streamlit_folium, "st_folium", fake, raising=True)
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, f"initial run raised: {at.exception}"
    return at, fake


def selected(at: AppTest) -> int:
    return int(at.session_state["selected_team_id"])


def headers(at: AppTest) -> list[str]:
    return [h.value for h in at.header]


# ---------------------------------------------------------------------------
# smoke: the app renders and shows a team page on first load
# ---------------------------------------------------------------------------

def test_app_renders_default_team(app):
    at, _ = app
    # the team header looks like "Atlanta Hawks (ATL)"
    assert any("(" in h and ")" in h for h in headers(at))


# ---------------------------------------------------------------------------
# (a) pin click -> its own team
# ---------------------------------------------------------------------------

def test_pin_click_selects_team(app):
    at, fake = app
    fake.payload = pin_payload("LAL")
    at.run()
    assert not at.exception
    assert selected(at) == LAL
    assert any("Los Angeles Lakers (LAL)" in h for h in headers(at))


def test_pin_click_other_team(app):
    at, fake = app
    fake.payload = pin_payload("LAC")
    at.run()
    assert selected(at) == LAC


# ---------------------------------------------------------------------------
# (b)/(c) polygon click -> the state's primary team, via the drawing
# ---------------------------------------------------------------------------

def test_polygon_click_california_selects_lakers(app):
    at, fake = app
    fake.payload = state_payload("California")
    at.run()
    assert not at.exception
    assert selected(at) == LAL


def test_polygon_click_new_york_selects_knicks(app):
    at, fake = app
    fake.payload = state_payload("New York")
    at.run()
    assert selected(at) == NYK
    assert any("New York Knicks (NYK)" in h for h in headers(at))


def test_polygon_click_texas_selects_mavericks(app):
    at, fake = app
    fake.payload = state_payload("Texas")
    at.run()
    assert selected(at) == DAL


# ---------------------------------------------------------------------------
# (b-real) the exact broken trace: polygon click with a *stale* pin tooltip
# ---------------------------------------------------------------------------

def test_polygon_click_with_stale_pin_tooltip_still_selects_state_team(app):
    at, fake = app
    # pin LAL first -> tooltip becomes "LAL ..."
    fake.payload = pin_payload("LAL")
    at.run()
    assert selected(at) == LAL

    # click the Texas polygon; st_folium leaves the LAL tooltip in place, so the
    # only fresh signal is the drawing. This is the path that used to be dead.
    fake.payload = state_payload("Texas", stale_tooltip=pin_tooltip("LAL"))
    at.run()
    assert not at.exception
    assert selected(at) == DAL
    assert any("Dallas Mavericks (DAL)" in h for h in headers(at))


def test_polygon_click_with_stale_other_pin_tooltip(app):
    at, fake = app
    fake.payload = pin_payload("LAC")
    at.run()
    assert selected(at) == LAC
    fake.payload = state_payload("New York", stale_tooltip=pin_tooltip("LAC"))
    at.run()
    assert selected(at) == NYK


# ---------------------------------------------------------------------------
# (d) a state with no NBA team is a no-op
# ---------------------------------------------------------------------------

def test_polygon_click_no_team_state_is_noop(app):
    at, fake = app
    fake.payload = pin_payload("LAL")
    at.run()
    before = selected(at)
    # Alaska / Wyoming host no NBA team.
    fake.payload = state_payload("Alaska")
    at.run()
    assert not at.exception
    assert selected(at) == before


def test_polygon_click_wyoming_is_noop(app):
    at, fake = app
    fake.payload = pin_payload("NYK")
    at.run()
    before = selected(at)
    fake.payload = state_payload("Wyoming")
    at.run()
    assert selected(at) == before


# ---------------------------------------------------------------------------
# (e) re-clicking the same target does not re-trigger
# ---------------------------------------------------------------------------

def _run_click(at, fake, payload) -> int:
    """Run one click and return how many times the script body executed.

    A click the handler acts on raises ``st.rerun()``, so the script runs at
    least twice; a click the handler ignores runs once.
    """
    fake.payload = payload
    before = fake.calls
    at.run()
    assert not at.exception
    return fake.calls - before


def test_repeat_pin_click_does_not_retrigger(app):
    at, fake = app
    payload = pin_payload("NYK")
    first = _run_click(at, fake, payload)
    assert selected(at) == NYK
    assert first >= 2, "the initial pin click should have acted and re-run"

    sig_after_first = at.session_state["_last_click_sig"]
    second = _run_click(at, fake, payload)
    assert selected(at) == NYK
    assert second == 1, "a repeat of the same pin click raised a re-run"
    assert at.session_state["_last_click_sig"] == sig_after_first


def test_repeat_polygon_click_does_not_retrigger(app):
    at, fake = app
    payload = state_payload("New York")
    first = _run_click(at, fake, payload)
    assert selected(at) == NYK
    assert first >= 2, "the initial polygon click should have acted and re-run"

    sig_after_first = at.session_state["_last_click_sig"]
    second = _run_click(at, fake, payload)
    assert selected(at) == NYK
    assert second == 1, "a repeat of the same polygon click raised a re-run"
    assert at.session_state["_last_click_sig"] == sig_after_first


# ---------------------------------------------------------------------------
# a *different* click after a repeat still works (guard is not over-eager)
# ---------------------------------------------------------------------------

def test_different_click_after_repeat_still_selects(app):
    at, fake = app
    fake.payload = pin_payload("LAL")
    at.run()
    assert selected(at) == LAL

    fake.payload = pin_payload("NYK")
    at.run()
    assert selected(at) == NYK

    # and back to the earlier pin
    fake.payload = pin_payload("LAL")
    at.run()
    assert selected(at) == LAL
