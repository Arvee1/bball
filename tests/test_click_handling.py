"""End-to-end click tests: the real app driven through ``AppTest``.

``FakeMap`` stands in for ``st_folium`` and keeps state the way the
streamlit-folium 0.29.0 frontend does, because the stale fields are what makes
click handling hard:

* every click updates ``last_object_clicked`` and bumps the click counter;
* only a state click updates ``last_active_drawing``; a pin click leaves the
  previously clicked state there;
* the last payload is returned again on every rerun, whatever caused it.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest
import streamlit_folium
from streamlit.testing.v1 import AppTest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import app as app_module  # noqa: E402  (import after sys.path setup)

with (REPO / "data" / "nba_teams.csv").open() as fh:
    TEAM_ID = {r["abbreviation"]: int(r["team_id"]) for r in csv.DictReader(fh)}

PINS = app_module.teams.set_index("abbreviation")


class FakeMap:
    def __init__(self) -> None:
        self.payload = {
            "last_object_clicked": None,
            "last_object_clicked_count": 0,
            "last_active_drawing": None,
        }
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return dict(self.payload)

    def _click(self, lat, lng):
        self.payload["last_object_clicked"] = {"lat": float(lat), "lng": float(lng)}
        self.payload["last_object_clicked_count"] += 1

    def click_pin(self, abbr: str):
        self._click(PINS.at[abbr, "map_latitude"], PINS.at[abbr, "map_longitude"])

    def click_state(self, name: str):
        self._click(31.5, -100.2)
        self.payload["last_active_drawing"] = {"properties": {"name": name}}


class Driver:
    def __init__(self, monkeypatch) -> None:
        self.map = FakeMap()
        monkeypatch.setattr(streamlit_folium, "st_folium", self.map)
        self.at = AppTest.from_file(str(REPO / "app.py"), default_timeout=30)
        self.run()

    def run(self):
        self.at.run()
        assert not self.at.exception, self.at.exception

    def pin(self, abbr):
        self.map.click_pin(abbr)
        self.run()

    def state(self, name):
        self.map.click_state(name)
        self.run()

    def sidebar_box(self, label):
        return next(b for b in self.at.sidebar.selectbox if b.label.startswith(label))

    def pick(self, label, value):
        self.sidebar_box(label).set_value(value)
        self.run()

    def assert_team(self, abbr):
        assert self.at.session_state["selected_team_id"] == TEAM_ID[abbr]
        assert self.at.header[0].value.endswith(f"({abbr})")
        assert self.sidebar_box("Team").value == TEAM_ID[abbr]


@pytest.fixture
def ui(monkeypatch):
    return Driver(monkeypatch)


def test_first_load_shows_the_default_team(ui):
    ui.assert_team("ATL")


def test_pin_and_state_clicks_select_teams(ui):
    ui.pin("LAC")
    ui.assert_team("LAC")
    ui.state("New York")
    ui.assert_team("NYK")


def test_pin_click_after_a_state_click_sticks(ui):
    """Regression: the leftover state used to override every later pin click."""
    ui.state("Texas")
    ui.assert_team("DAL")
    for abbr in ("HOU", "SAS", "HOU"):
        ui.pin(abbr)
        ui.assert_team(abbr)


def test_same_pin_works_again_after_a_state_click(ui):
    ui.pin("LAL")
    ui.state("Texas")
    ui.pin("LAL")
    ui.assert_team("LAL")


def test_same_state_works_again_after_a_pin_click(ui):
    ui.state("Texas")
    ui.pin("HOU")
    ui.state("Texas")
    ui.assert_team("DAL")


@pytest.mark.parametrize("click, arg", [("pin", "LAL"), ("state", "California")])
def test_sidebar_choice_sticks_after_a_map_click(ui, click, arg):
    """Regression: the re-sent payload used to undo the sidebar choice."""
    getattr(ui, click)(arg)
    ui.assert_team("LAL")
    ui.pick("Team", TEAM_ID["BOS"])
    ui.assert_team("BOS")
    ui.run()
    ui.assert_team("BOS")
    # and the very same map target can be clicked again afterwards
    getattr(ui, click)(arg)
    ui.assert_team("LAL")


def test_state_without_a_team_changes_nothing(ui):
    ui.pin("LAL")
    ui.state("Wyoming")
    ui.assert_team("LAL")


def test_resent_payload_does_not_trigger_another_rerun(ui):
    ui.pin("NYK")
    before = ui.map.calls
    ui.run()
    assert ui.map.calls - before == 1


def test_click_works_after_the_map_is_remounted(ui):
    ui.pin("LAL")
    ui.map.payload = FakeMap().payload  # a remount resets the counter to zero
    ui.run()
    ui.assert_team("LAL")
    ui.pin("NYK")
    ui.assert_team("NYK")


def test_division_choices_follow_the_conference(ui):
    ui.pick("Conference", "West")
    assert ui.sidebar_box("Division").options == ["All", "Northwest", "Pacific", "Southwest"]
    assert any(s.value == "Results (15 of 30 teams)" for s in ui.at.subheader)


def test_search_without_matches_says_so(ui):
    ui.at.sidebar.text_input[0].set_value("zzz")
    ui.run()
    assert any("No teams match" in i.value for i in ui.at.info)
