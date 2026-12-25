"""Refreshed data files must be picked up by an app that is already running."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app  # noqa: E402  (import after sys.path setup)


def test_changed_csv_is_reloaded(tmp_path):
    """Regression: the new season's label was shown over last season's stats."""
    path = tmp_path / "teams.csv"
    path.write_text("record\n46-36\n")
    assert app.load_csv(path)["record"].tolist() == ["46-36"]
    path.write_text("record\n8-1\n")
    assert app.load_csv(path)["record"].tolist() == ["8-1"]


def test_changed_json_is_reloaded(tmp_path):
    path = tmp_path / "data.json"
    path.write_text('{"a": 1}')
    assert app.load_json(path) == {"a": 1}
    path.write_text('{"a": 22}')
    assert app.load_json(path) == {"a": 22}
